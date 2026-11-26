"""LRC formatting, cleaning, and timestamp helpers compatible with Better Lyrics (Unison)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Sequence

# Common Whisper hallucination phrases on instrumental intros/outros.
_HALLUCINATION_PATTERNS = [
    re.compile(r"^(thank(s| you)( very much)? for watching\.?!?)$", re.IGNORECASE),
    re.compile(r"^(please )?(like and )?subscribe(\s+to\s+.*)?\.?!?$", re.IGNORECASE),
    re.compile(r"^(subtitles?|captions?|transcribed)\s+by\b.*$", re.IGNORECASE),
    re.compile(r"^(www\.|https?://)\S+$", re.IGNORECASE),
    re.compile(r"^amara\.org$", re.IGNORECASE),
    re.compile(r"^[\s♪♫♬♩🎵🎶•\.\,\-\!\?\(\)\[\]\*]+$"),
    re.compile(r"^\[(music|instrumental|applause|laughter|silence)\]$", re.IGNORECASE),
    re.compile(r"^\((music|instrumental|applause|laughter|silence)\)$", re.IGNORECASE),
]

_TAG_TS_RE = re.compile(r"([\[<])(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?([\]>])")


@dataclass
class WordTiming:
    text: str
    start: float
    end: float


@dataclass
class LyricLine:
    start: float
    end: float
    text: str
    words: list[WordTiming] = field(default_factory=list)


def format_timestamp(seconds: float) -> str:
    """Format seconds as LRC mm:ss.xx (centiseconds)."""
    clamped = max(0.0, float(seconds))
    total_cs = int(round(clamped * 100))
    minutes, rem_cs = divmod(total_cs, 6000)
    secs, cs = divmod(rem_cs, 100)
    return f"{minutes:02d}:{secs:02d}.{cs:02d}"


def format_duration_tag(seconds: float | None) -> str | None:
    if not seconds or seconds <= 0:
        return None
    total_s = int(round(seconds))
    minutes, secs = divmod(total_s, 60)
    return f"{minutes:02d}:{secs:02d}"


def _is_hallucination(text: str) -> bool:
    cleaned = text.strip()
    if not cleaned:
        return True
    for pat in _HALLUCINATION_PATTERNS:
        if pat.match(cleaned):
            return True
    return False


def clean_whisper_segments(
    raw_segments: Sequence[dict],
    max_consecutive_repeats: int = 3,
    no_speech_threshold: float = 0.85,
) -> list[LyricLine]:
    """Convert raw Whisper segments into cleaned, monotonic LyricLine items."""
    lines: list[LyricLine] = []
    last_norm = ""
    repeat_count = 0

    for seg in raw_segments:
        text = str(seg.get("text", "")).strip()
        if _is_hallucination(text):
            continue

        # Drop high-confidence non-speech noise segments when metadata is present.
        no_speech = seg.get("no_speech_prob")
        if isinstance(no_speech, (int, float)) and no_speech > no_speech_threshold:
            continue

        start = max(0.0, float(seg.get("start", 0.0)))
        end = max(start, float(seg.get("end", start)))

        # Collapse runaway Whisper repetition loops (keep natural chorus repeats up to limit).
        norm = re.sub(r"\s+", " ", text.lower()).strip(".,!? ")
        if norm and norm == last_norm:
            repeat_count += 1
            if repeat_count >= max_consecutive_repeats:
                continue
        else:
            last_norm = norm
            repeat_count = 0

        words: list[WordTiming] = []
        raw_words = seg.get("words") or []
        for w in raw_words:
            wtext = str(w.get("word", "")).strip()
            if not wtext:
                continue
            wstart = max(start, float(w.get("start", start)))
            wend = max(wstart, float(w.get("end", wstart)))
            words.append(WordTiming(text=wtext, start=wstart, end=wend))

        # Ensure monotonic start times across lines.
        if lines and start < lines[-1].start:
            start = lines[-1].start
            end = max(end, start)

        lines.append(LyricLine(start=start, end=end, text=text, words=words))

    return lines


def segments_to_lrc(
    lines: Iterable[LyricLine],
    *,
    title: str | None = None,
    artist: str | None = None,
    album: str | None = None,
    duration: float | None = None,
    word_sync: bool = False,
    include_meta: bool = True,
    offset: float = 0.0,
) -> str:
    """Render LyricLine items as standard or word-synced Enhanced LRC for Better Lyrics."""
    out: list[str] = []

    if include_meta:
        if title:
            out.append(f"[ti:{title}]")
        if artist:
            out.append(f"[ar:{artist}]")
        if album:
            out.append(f"[al:{album}]")
        dur_str = format_duration_tag(duration)
        if dur_str:
            out.append(f"[length:{dur_str}]")
        if out:
            out.append("")

    for line in lines:
        line_start = max(0.0, line.start + offset)
        line_tag = f"[{format_timestamp(line_start)}]"

        if word_sync and line.words:
            # Better Lyrics Unison parses Enhanced LRC: [mm:ss.xx] <mm:ss.xx>word <mm:ss.xx>word <end>
            parts: list[str] = []
            for idx, w in enumerate(line.words):
                w_start = max(0.0, w.start + offset)
                sep = "" if idx == 0 else " "
                parts.append(f"{sep}<{format_timestamp(w_start)}>{w.text}")
            line_end = max(line_start, (line.words[-1].end if line.words else line.end) + offset)
            parts.append(f" <{format_timestamp(line_end)}>")
            out.append(f"{line_tag} {''.join(parts)}")
        else:
            out.append(f"{line_tag} {line.text}")

    return "\n".join(out).strip() + "\n"


def shift_lrc_timestamps(lrc_text: str, offset_seconds: float) -> str:
    """Shift every [mm:ss.xx] and <mm:ss.xx> timestamp in an LRC string by offset_seconds."""
    if abs(offset_seconds) < 1e-6:
        return lrc_text

    def _replace(match: re.Match[str]) -> str:
        open_br, mins, secs, frac, close_br = match.groups()
        # Only shift pairs of matching brackets [...] or <...>
        if (open_br == "[" and close_br != "]") or (open_br == "<" and close_br != ">"):
            return match.group(0)
        frac_val = 0.0
        if frac:
            frac_val = int(frac) / (10 ** len(frac))
        total = int(mins) * 60 + int(secs) + frac_val + offset_seconds
        return f"{open_br}{format_timestamp(total)}{close_br}"

    return _TAG_TS_RE.sub(_replace, lrc_text)

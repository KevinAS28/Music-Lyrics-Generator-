"""Audio download (yt-dlp) and transcription (mlx-whisper / Gemini API) pipeline."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import shutil
import tempfile
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from .lrc import LyricLine, clean_whisper_segments, segments_to_lrc, shift_lrc_timestamps

LogFn = Callable[[str], None]

MODEL_ALIASES: dict[str, str] = {
    "turbo": "mlx-community/whisper-large-v3-turbo",
    "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
    "medium": "mlx-community/whisper-medium-mlx",
    "small": "mlx-community/whisper-small-mlx",
    "base": "mlx-community/whisper-base-mlx",
    "tiny": "mlx-community/whisper-tiny-mlx",
}

_YT_ID_RE = re.compile(
    r"(?:(?:music\.)?youtube\.com/(?:watch\?.*?v=|shorts/|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})"
)
_RAW_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _find_js_runtimes() -> dict[str, dict[str, str]]:
    """Detect installed JS runtimes (deno/node/bun) so yt-dlp can solve YouTube web challenges."""
    extra_dirs = ["/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local/bin")]
    search_path = os.pathsep.join([os.environ.get("PATH", ""), *extra_dirs])
    runtimes: dict[str, dict[str, str]] = {}
    for name in ("deno", "node", "bun"):
        found = shutil.which(name, path=search_path)
        if found:
            runtimes[name] = {"path": found}
    return runtimes


@dataclass
class TrackInfo:
    title: str
    artist: str
    album: str = ""
    duration: float = 0.0
    video_id: str = ""
    source_url: str = ""
    thumbnail: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class GenerationResult:
    lrc: str
    track: TrackInfo
    audio_path: Path
    detected_language: str
    lines: list[LyricLine]
    backend: str
    model: str


def ensure_ffmpeg_on_path() -> str:
    """Locate ffmpeg (system or bundled via imageio-ffmpeg) and ensure it is on PATH."""
    existing = shutil.which("ffmpeg")
    if existing:
        return existing

    import imageio_ffmpeg

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    # Ensure a binary literally named "ffmpeg" is discoverable on PATH for mlx_whisper & yt-dlp.
    shim_dir = Path(tempfile.gettempdir()) / "better-lyrics-gen-bin"
    shim_dir.mkdir(parents=True, exist_ok=True)
    shim_path = shim_dir / "ffmpeg"
    if not shim_path.exists() or os.path.realpath(shim_path) != os.path.realpath(ffmpeg_exe):
        try:
            if shim_path.exists() or shim_path.is_symlink():
                shim_path.unlink()
            shim_path.symlink_to(ffmpeg_exe)
        except OSError:
            return ffmpeg_exe

    cur_path = os.environ.get("PATH", "")
    if str(shim_dir) not in cur_path.split(os.pathsep):
        os.environ["PATH"] = f"{shim_dir}{os.pathsep}{cur_path}"
    return str(shim_path)


def parse_video_id(source: str) -> str | None:
    s = source.strip()
    if _RAW_ID_RE.match(s):
        return s
    m = _YT_ID_RE.search(s)
    return m.group(1) if m else None


def normalize_youtube_url(source: str) -> str:
    s = source.strip()
    if _RAW_ID_RE.match(s):
        return f"https://music.youtube.com/watch?v={s}"
    return s


def _clean_artist(raw: str | None) -> str:
    if not raw:
        return ""
    return re.sub(r"\s*-\s*Topic$", "", raw.strip(), flags=re.IGNORECASE)


def download_audio(
    source: str,
    work_dir: Path,
    *,
    cookies_from_browser: str | None = None,
    cookies_file: str | None = None,
    on_log: LogFn | None = None,
) -> tuple[Path, TrackInfo]:
    """Download audio from a YouTube/YouTube Music URL (or wrap an existing local audio file)."""
    log = on_log or (lambda _msg: None)
    candidate = Path(source).expanduser()
    if candidate.is_file():
        log(f"Using local audio file: {candidate.name}")
        stem = candidate.stem
        artist, title = "", stem
        if " - " in stem:
            artist, title = [p.strip() for p in stem.split(" - ", 1)]
        return candidate, TrackInfo(title=title, artist=artist, source_url=str(candidate))

    ffmpeg_path = ensure_ffmpeg_on_path()
    url = normalize_youtube_url(source)
    vid = parse_video_id(source) or ""
    work_dir.mkdir(parents=True, exist_ok=True)

    log(f"Fetching audio & metadata via yt-dlp: {url}")
    import yt_dlp

    out_template = str(work_dir / "%(id)s.%(ext)s")
    js_runtimes = _find_js_runtimes()

    def _build_opts(use_cookies: bool) -> dict:
        opts: dict = {
            "format": "bestaudio[ext=m4a]/bestaudio/best",
            "outtmpl": out_template,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "nocolor": True,
            "ffmpeg_location": str(Path(ffmpeg_path).parent),
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "m4a",
                    "preferredquality": "192",
                }
            ],
        }
        if js_runtimes:
            opts["js_runtimes"] = js_runtimes
        if use_cookies:
            if cookies_from_browser and cookies_from_browser.strip():
                parts = [p.strip() for p in cookies_from_browser.split(":", 1) if p.strip()]
                opts["cookiesfrombrowser"] = tuple(parts)
            elif cookies_file and cookies_file.strip():
                opts["cookiefile"] = str(Path(cookies_file).expanduser())
        return opts

    has_cookies = bool(
        (cookies_from_browser and cookies_from_browser.strip())
        or (cookies_file and cookies_file.strip())
    )
    if has_cookies:
        log(f"Using cookies: {cookies_from_browser or cookies_file}")
    if js_runtimes:
        log(f"JS runtime enabled for yt-dlp: {', '.join(js_runtimes.keys())}")

    try:
        with yt_dlp.YoutubeDL(_build_opts(use_cookies=has_cookies)) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as first_err:
        err_msg = _strip_ansi(str(first_err))
        if has_cookies and "Requested format is not available" in err_msg:
            log("Cookie-authenticated formats unavailable; retrying without cookies...")
            try:
                with yt_dlp.YoutubeDL(_build_opts(use_cookies=False)) as ydl:
                    info = ydl.extract_info(url, download=True)
            except Exception as retry_err:
                raise RuntimeError(_strip_ansi(str(retry_err))) from retry_err
        else:
            raise RuntimeError(err_msg) from first_err

    video_id = info.get("id") or vid
    audio_path = work_dir / f"{video_id}.m4a"
    if not audio_path.exists():
        matches = sorted(work_dir.glob(f"{video_id}.*"))
        if not matches:
            raise FileNotFoundError(f"yt-dlp finished but no audio file was found in {work_dir}")
        audio_path = matches[0]

    title = info.get("track") or info.get("title") or video_id
    artist = _clean_artist(info.get("artist") or info.get("creator") or info.get("uploader"))
    album = info.get("album") or ""
    duration = float(info.get("duration") or 0.0)
    thumbnail = info.get("thumbnail") or ""

    track = TrackInfo(
        title=title,
        artist=artist,
        album=album,
        duration=duration,
        video_id=video_id,
        source_url=f"https://music.youtube.com/watch?v={video_id}" if video_id else url,
        thumbnail=thumbnail,
    )
    log(f"Downloaded: {track.artist or 'Unknown'} - {track.title} ({int(track.duration)}s)")
    return audio_path, track


def resolve_mlx_model(model: str) -> str:
    return MODEL_ALIASES.get(model.strip().lower(), model.strip())


def transcribe_mlx(
    audio_path: Path,
    *,
    model: str = "turbo",
    language: str | None = None,
    word_sync: bool = False,
    on_log: LogFn | None = None,
) -> tuple[list[LyricLine], str]:
    """Run local Apple Silicon transcription with mlx-whisper."""
    log = on_log or (lambda _msg: None)
    ensure_ffmpeg_on_path()
    repo = resolve_mlx_model(model)

    log(f"Loading & running mlx-whisper ({repo}) on Apple Silicon GPU...")
    if not language:
        log("Language: auto-detect (first run downloads model weights once & caches them)")
    else:
        log(f"Language hint: {language}")

    import mlx_whisper

    kwargs: dict = {
        "path_or_hf_repo": repo,
        "word_timestamps": word_sync,
        "condition_on_previous_text": False,
        "verbose": False,
    }
    if language and language.lower() != "auto":
        kwargs["language"] = language.strip()

    result = mlx_whisper.transcribe(str(audio_path), **kwargs)
    detected_lang = str(result.get("language") or language or "unknown")
    raw_segments = result.get("segments") or []
    lines = clean_whisper_segments(raw_segments)
    log(f"Transcribed {len(lines)} lyric lines (detected language: {detected_lang})")
    return lines, detected_lang


def transcribe_gemini(
    audio_path: Path,
    *,
    api_key: str,
    model: str = "gemini-2.5-flash",
    language: str | None = None,
    word_sync: bool = False,
    on_log: LogFn | None = None,
) -> tuple[str, str]:
    """Transcribe audio directly into synced LRC via the Gemini REST API."""
    log = on_log or (lambda _msg: None)
    if not api_key:
        raise ValueError("Gemini API key is required (pass --api-key or set GEMINI_API_KEY).")

    mime_type = mimetypes.guess_type(str(audio_path))[0] or "audio/mp4"
    audio_bytes = audio_path.read_bytes()
    size_mb = len(audio_bytes) / (1024 * 1024)
    log(f"Sending {size_mb:.1f} MB audio ({mime_type}) to Gemini ({model})...")

    lang_hint = (
        f"The song is in {language}. Transcribe in the original script/language."
        if language and language.lower() != "auto"
        else "Transcribe in the original language and script sung in the audio."
    )
    sync_hint = (
        "Use Enhanced LRC format with word-level timestamps on every line, e.g. "
        "`[00:12.34] <00:12.34>First <00:12.75>word <00:13.20>`."
        if word_sync
        else "Use standard LRC format with accurate `[mm:ss.xx] lyric line` timestamps."
    )
    prompt = (
        "Listen carefully to this song and produce accurate time-synced lyrics in LRC format.\n"
        f"{lang_hint}\n"
        f"{sync_hint}\n"
        "Rules:\n"
        "- Output ONLY valid LRC lines (no markdown code fences, no explanations, no commentary).\n"
        "- Do NOT invent lyrics during instrumental sections; skip pure instrumental parts.\n"
        "- Keep timestamps tightly synchronized to when each vocal line starts."
    )

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": base64.b64encode(audio_bytes).decode("ascii"),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {"temperature": 0.1},
    }

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Gemini API error ({exc.code}): {err_detail[:400]}") from exc

    candidates = body.get("candidates") or []
    parts = (candidates[0].get("content", {}).get("parts") or []) if candidates else []
    text = "".join(p.get("text", "") for p in parts).strip()
    # Strip accidental markdown fences if the model wrapped the output.
    text = re.sub(r"^```(?:lrc)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text).strip()
    log("Gemini transcription complete.")
    return text + "\n", language or "auto"


def generate_lyrics(
    source: str,
    *,
    work_dir: Path | None = None,
    backend: str = "mlx",
    model: str = "turbo",
    language: str | None = None,
    word_sync: bool = False,
    include_meta: bool = True,
    offset: float = 0.0,
    api_key: str | None = None,
    cookies_from_browser: str | None = None,
    cookies_file: str | None = None,
    on_log: LogFn | None = None,
) -> GenerationResult:
    """End-to-end pipeline: download audio -> transcribe -> format LRC."""
    log = on_log or (lambda _msg: None)
    actual_work_dir = work_dir or Path(tempfile.mkdtemp(prefix="blyrics-gen-"))
    audio_path, track = download_audio(
        source,
        actual_work_dir,
        cookies_from_browser=cookies_from_browser,
        cookies_file=cookies_file,
        on_log=log,
    )

    backend_norm = backend.strip().lower()
    if backend_norm == "gemini":
        gem_model = model if model.startswith("gemini-") else "gemini-2.5-flash"
        key = api_key or os.environ.get("GEMINI_API_KEY", "")
        raw_lrc, detected_lang = transcribe_gemini(
            audio_path,
            api_key=key,
            model=gem_model,
            language=language,
            word_sync=word_sync,
            on_log=log,
        )
        header_lines: list[str] = []
        if include_meta and not re.search(r"^\[ti:", raw_lrc, flags=re.MULTILINE):
            if track.title:
                header_lines.append(f"[ti:{track.title}]")
            if track.artist:
                header_lines.append(f"[ar:{track.artist}]")
            if track.album:
                header_lines.append(f"[al:{track.album}]")
            if track.duration > 0:
                mins, secs = divmod(int(round(track.duration)), 60)
                header_lines.append(f"[length:{mins:02d}:{secs:02d}]")
        lrc = ("\n".join(header_lines) + "\n\n" + raw_lrc) if header_lines else raw_lrc
        if abs(offset) > 1e-6:
            lrc = shift_lrc_timestamps(lrc, offset)
        return GenerationResult(
            lrc=lrc,
            track=track,
            audio_path=audio_path,
            detected_language=detected_lang,
            lines=[],
            backend="gemini",
            model=gem_model,
        )

    lines, detected_lang = transcribe_mlx(
        audio_path,
        model=model,
        language=language,
        word_sync=word_sync,
        on_log=log,
    )
    lrc = segments_to_lrc(
        lines,
        title=track.title,
        artist=track.artist,
        album=track.album,
        duration=track.duration,
        word_sync=word_sync,
        include_meta=include_meta,
        offset=offset,
    )
    return GenerationResult(
        lrc=lrc,
        track=track,
        audio_path=audio_path,
        detected_language=detected_lang,
        lines=lines,
        backend="mlx",
        model=resolve_mlx_model(model),
    )

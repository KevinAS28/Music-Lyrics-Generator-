"""Unit tests for LRC formatting, timestamp shifting, URL parsing, and web endpoints."""

from fastapi.testclient import TestClient

from lyrics_gen.core import normalize_youtube_url, parse_video_id
from lyrics_gen.lrc import (
    LyricLine,
    WordTiming,
    clean_whisper_segments,
    format_timestamp,
    segments_to_lrc,
    shift_lrc_timestamps,
)
from lyrics_gen.server import app


def test_format_timestamp() -> None:
    assert format_timestamp(0) == "00:00.00"
    assert format_timestamp(-5.2) == "00:00.00"
    assert format_timestamp(12.346) == "00:12.35"
    assert format_timestamp(12.344) == "00:12.34"
    assert format_timestamp(125.05) == "02:05.05"


def test_clean_whisper_segments_filters_hallucinations_and_repeats() -> None:
    raw = [
        {"start": 0.0, "end": 2.0, "text": "Thank you for watching!"},
        {"start": 2.5, "end": 4.0, "text": "[Music]"},
        {"start": 5.0, "end": 7.0, "text": "Hello world", "no_speech_prob": 0.1},
        {"start": 7.5, "end": 8.5, "text": "Noise", "no_speech_prob": 0.95},
        {"start": 9.0, "end": 10.0, "text": "la la"},
        {"start": 10.0, "end": 11.0, "text": "la la"},
        {"start": 11.0, "end": 12.0, "text": "la la"},
        {"start": 12.0, "end": 13.0, "text": "la la"},
        {"start": 13.0, "end": 14.0, "text": "la la"},
    ]
    cleaned = clean_whisper_segments(raw, max_consecutive_repeats=2)
    texts = [line.text for line in cleaned]
    assert texts == ["Hello world", "la la", "la la"]


def test_segments_to_lrc_line_and_word_sync() -> None:
    lines = [
        LyricLine(
            start=12.34,
            end=13.55,
            text="First word here",
            words=[
                WordTiming("First", 12.34, 12.70),
                WordTiming("word", 12.70, 13.10),
                WordTiming("here", 13.10, 13.55),
            ],
        )
    ]

    line_lrc = segments_to_lrc(lines, title="Test", artist="Artist", duration=124, word_sync=False)
    assert "[ti:Test]" in line_lrc
    assert "[ar:Artist]" in line_lrc
    assert "[length:02:04]" in line_lrc
    assert "[00:12.34] First word here" in line_lrc

    word_lrc = segments_to_lrc(lines, word_sync=True, include_meta=False)
    assert word_lrc.strip() == "[00:12.34] <00:12.34>First <00:12.70>word <00:13.10>here <00:13.55>"


def test_shift_lrc_timestamps() -> None:
    src = "[00:01.00] <00:01.00>Hi <00:01.50>there <00:02.00>\n[00:10.00] Next line\n"
    shifted_fwd = shift_lrc_timestamps(src, 0.5)
    assert "[00:01.50] <00:01.50>Hi <00:02.00>there <00:02.50>" in shifted_fwd
    assert "[00:10.50] Next line" in shifted_fwd

    shifted_back = shift_lrc_timestamps(src, -2.0)
    assert "[00:00.00] <00:00.00>Hi <00:00.00>there <00:00.00>" in shifted_back
    assert "[00:08.00] Next line" in shifted_back


def test_parse_video_id_and_url() -> None:
    assert parse_video_id("https://music.youtube.com/watch?v=YU4LhCjlBfc&list=PL123") == "YU4LhCjlBfc"
    assert parse_video_id("https://youtu.be/KDVWAng-1Dg") == "KDVWAng-1Dg"
    assert parse_video_id("AcYMc71VMPs") == "AcYMc71VMPs"
    assert normalize_youtube_url("AcYMc71VMPs") == "https://music.youtube.com/watch?v=AcYMc71VMPs"


def test_web_routes() -> None:
    client = TestClient(app)
    r = client.get("/")
    assert r.status_code == 200
    assert "Better Lyrics Generator" in r.text

    r2 = client.post("/api/shift", json={"lrc": "[00:05.00] Hello", "offset": 1.25})
    assert r2.status_code == 200
    assert r2.json()["lrc"] == "[00:06.25] Hello"

    r3 = client.get("/api/health")
    assert r3.status_code == 200
    body = r3.json()
    assert body["ok"] is True
    assert isinstance(body["cached_models"], list)

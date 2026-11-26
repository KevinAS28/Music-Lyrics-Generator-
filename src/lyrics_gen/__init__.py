"""Generate synced LRC lyrics from YouTube Music tracks or local audio."""

from .core import GenerationResult, TrackInfo, generate_lyrics
from .lrc import LyricLine, WordTiming, format_timestamp, segments_to_lrc, shift_lrc_timestamps

__all__ = [
    "GenerationResult",
    "LyricLine",
    "TrackInfo",
    "WordTiming",
    "format_timestamp",
    "generate_lyrics",
    "segments_to_lrc",
    "shift_lrc_timestamps",
]

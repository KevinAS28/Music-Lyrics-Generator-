"""CLI entrypoint for better-lyrics-gen."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import webbrowser
from pathlib import Path

from .core import MODEL_ALIASES, generate_lyrics


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name).strip(" .")
    return cleaned or "lyrics"


def _copy_to_clipboard(text: str) -> bool:
    try:
        subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)
        return True
    except Exception:
        return False


def _run_serve(args: argparse.Namespace) -> int:
    import uvicorn

    url = f"http://{args.host}:{args.port}"
    print(f"Starting Better Lyrics Generator UI at {url}")
    if not args.no_open:
        webbrowser.open(url)
    uvicorn.run("lyrics_gen.server:app", host=args.host, port=args.port, log_level="warning")
    return 0


def _run_generate(args: argparse.Namespace) -> int:
    def _log(msg: str) -> None:
        print(f"[lyrics-gen] {msg}", file=sys.stderr, flush=True)

    result = generate_lyrics(
        args.source,
        backend=args.backend,
        model=args.model,
        language=args.language,
        word_sync=args.word_sync,
        include_meta=not args.no_meta,
        offset=args.offset,
        api_key=args.api_key,
        cookies_from_browser=args.cookies_from_browser,
        cookies_file=args.cookies,
        on_log=_log,
    )

    out_path: Path
    if args.output:
        out_path = Path(args.output).expanduser()
    else:
        out_dir = Path.cwd() / "output"
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = (
            f"{result.track.artist} - {result.track.title}"
            if result.track.artist
            else result.track.title
        )
        out_path = out_dir / f"{_safe_filename(stem)}.lrc"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(result.lrc, encoding="utf-8")

    print("\n" + result.lrc)
    _log(f"Saved LRC -> {out_path}")
    if result.track.video_id:
        _log(
            f"Unison metadata | Song: {result.track.title} | Artist: {result.track.artist} "
            f"| Duration: {int(round(result.track.duration))}s | Video ID: {result.track.video_id}"
        )
    if args.copy:
        if _copy_to_clipboard(result.lrc):
            _log("Copied LRC to clipboard (ready to paste into Better Lyrics -> Unison).")
        else:
            _log("Could not copy to clipboard (pbcopy unavailable).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lyrics-gen",
        description="Generate synced LRC lyrics from YouTube Music URLs or audio files for Better Lyrics (Unison).",
    )
    subparsers = parser.add_subparsers(dest="command")

    # `lyrics-gen serve`
    p_serve = subparsers.add_parser("serve", help="Start the local web UI with live audio/LRC preview")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    p_serve.add_argument("--no-open", action="store_true", help="Do not auto-open the browser")

    # `lyrics-gen generate <source>`
    p_gen = subparsers.add_parser("generate", help="Generate LRC lyrics from a URL, video ID, or local audio file")
    _add_generate_args(p_gen)

    return parser


def _add_generate_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("source", help="YouTube Music URL, 11-char video ID, or path to local audio file")
    p.add_argument(
        "-b",
        "--backend",
        choices=["mlx", "gemini"],
        default="mlx",
        help="Transcription backend: local Apple Silicon GPU (mlx) or Gemini API (gemini)",
    )
    p.add_argument(
        "-m",
        "--model",
        default="turbo",
        help=f"Model alias ({', '.join(MODEL_ALIASES.keys())}), HuggingFace repo, or Gemini model name (default: turbo)",
    )
    p.add_argument("-l", "--language", default=None, help="Language code (e.g. en, ru, id, ja) or omit for auto-detect")
    p.add_argument("-w", "--word-sync", action="store_true", help="Output Enhanced LRC with word-level timestamps")
    p.add_argument("--no-meta", action="store_true", help="Omit [ti:], [ar:], [al:], [length:] header tags")
    p.add_argument("--offset", type=float, default=0.0, help="Shift all timestamps by N seconds (e.g. -0.25)")
    p.add_argument("--api-key", default=None, help="Gemini API key (or set GEMINI_API_KEY)")
    p.add_argument(
        "--cookies-from-browser",
        default=None,
        help='Pass browser cookies to yt-dlp if YouTube asks to sign in (e.g. "chrome:Profile 1", "chrome", "firefox")',
    )
    p.add_argument("--cookies", default=None, help="Path to a Netscape-format cookies.txt file for yt-dlp")
    p.add_argument("-o", "--output", default=None, help="Output .lrc file path")
    p.add_argument("-c", "--copy", action="store_true", help="Copy LRC output to macOS clipboard")


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Convenience: allow `lyrics-gen "https://music.youtube.com/..."` without typing `generate`
    if raw_argv and raw_argv[0] not in {"serve", "generate", "-h", "--help"}:
        raw_argv = ["generate", *raw_argv]

    parser = build_parser()
    args = parser.parse_args(raw_argv)

    if args.command == "serve":
        return _run_serve(args)
    if args.command == "generate":
        return _run_generate(args)

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

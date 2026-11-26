# Music Lyrics Generator

Generate time-synced `.lrc` lyrics (line-synced or word-synced Enhanced LRC) from any **YouTube Music URL**, **YouTube video ID**, or **local audio file** — built for seamless 1-click use with **Better Lyrics (Unison)** on YouTube Music.

Runs locally on **Apple Silicon GPU (`mlx-whisper`)** with zero API cost, or optionally via the **Gemini API**.

---

## Features

* **Local Apple Silicon GPU transcription (`mlx-whisper`)**: Fast on-device transcription (`whisper-large-v3-turbo`, `whisper-large-v3`, `medium`, `small`) with automatic Whisper hallucination & repetition cleanup.
* **Optional Cloud Backend (`Gemini API`)**: Transcribe directly via `gemini-2.5-flash` / `gemini-2.5-pro` with zero local model downloads.
* **Line-Synced & Word-Synced (Enhanced LRC)**: Outputs Better Lyrics / Unison-compatible `[mm:ss.xx]` line-synced LRC and `<mm:ss.xx>word` Enhanced LRC (including trailing end timestamps).
* **Local Web UI + Live Sync Preview**: Built-in audio player that highlights lyrics in real time as the track plays, click-to-seek lines, `±0.1s` / `±0.5s` timestamp nudge buttons, inline LRC editor, and one-click copy cards for Unison metadata (**Song, Artist, Album, Duration, Video ID, LRC**).
* **Companion Chrome Extension**: Adds a **✨ Gen Lyrics** button directly in YouTube Music's player bar, a **✨ Generate Synced Lyrics** button on Better Lyrics's *"No lyrics found"* view, and a toolbar popup with live service status.
* **Always-On macOS Background Service (`LaunchAgent`)**: Auto-starts silently at login on `http://127.0.0.1:8765` (~0% CPU when idle).
* **Self-Contained Audio Pipeline**: Uses `yt-dlp[default]` (with `yt-dlp-ejs` + auto-detected `node`/`deno`/`bun` JS runtime), bundled `ffmpeg` (`imageio-ffmpeg`), and optional browser cookies support.

---

## Project Structure

```text
.
├── extension/              # Chrome Manifest V3 Companion Extension
│   ├── manifest.json
│   ├── content.js          # Injects "✨ Gen Lyrics" on music.youtube.com
│   ├── content.css
│   ├── popup.html / .js    # Toolbar popup (live status + current track)
│   └── icons/
├── scripts/
│   ├── install-service.sh  # Install & start macOS LaunchAgent
│   └── uninstall-service.sh
├── src/lyrics_gen/
│   ├── core.py             # yt-dlp download + mlx-whisper / Gemini transcription
│   ├── lrc.py              # LRC / Enhanced LRC formatter, cleaner, offset shifter
│   ├── server.py           # FastAPI backend (/api/health, /api/generate, /api/upload, /api/shift)
│   ├── cli.py              # `lyrics-gen` CLI entrypoint
│   └── static/index.html   # Local web UI with live audio/lyrics preview
├── tests/
│   └── test_lrc.py
└── pyproject.toml
```

---

## Requirements

* **macOS on Apple Silicon (`arm64`)** for `mlx-whisper` GPU acceleration *(Gemini API backend works anywhere)*.
* **Python 3.11+** and [`uv`](https://docs.astral.sh/uv/)
* **Node.js** (or Deno/Bun) on PATH for `yt-dlp`'s YouTube JS challenge solver (`brew install node`).
* `ffmpeg` is bundled automatically via `imageio-ffmpeg` (no separate install required).

---

## Installation

```bash
git clone https://github.com/KevinAS28/Music-Lyrics-Generator-.git
cd Music-Lyrics-Generator-
uv sync
```

---

## Usage

### 1. Auto-Start Background Service + Companion Chrome Extension (Recommended)

Install the macOS `LaunchAgent` once so the local generator is always ready at `http://127.0.0.1:8765`:

```bash
./scripts/install-service.sh
```

*(To stop and remove it later, run `./scripts/uninstall-service.sh`. Logs are written to `~/Library/Logs/better-lyrics-gen.log`.)*

Load the Companion Extension once in Chrome:
1. Go to `chrome://extensions/` and enable **Developer mode** (top right).
2. Click **Load unpacked** and select the `extension/` folder in this repo.
3. Open [YouTube Music](https://music.youtube.com) — click **✨ Gen Lyrics** in the player bar (or on Better Lyrics's *"No lyrics found"* view, or via the toolbar icon) to automatically launch and transcribe the playing track.

### 2. Local Web UI (Manual Run)

```bash
uv run lyrics-gen serve
```

Opens `http://127.0.0.1:8765`. You can also pass query params directly:
`http://127.0.0.1:8765/?url=https://music.youtube.com/watch?v=VIDEO_ID&autostart=1`

### 3. CLI

```bash
# Line-synced LRC -> saved to output/ and copied to clipboard
uv run lyrics-gen "https://music.youtube.com/watch?v=VIDEO_ID" --copy

# Word-synced Enhanced LRC (for karaoke word highlighting in Better Lyrics)
uv run lyrics-gen "https://music.youtube.com/watch?v=VIDEO_ID" --word-sync --copy

# Explicit language hint & model choice (turbo | large-v3 | medium | small | base | tiny)
uv run lyrics-gen "https://music.youtube.com/watch?v=VIDEO_ID" -l en -m large-v3 --copy

# Local audio file (.mp3, .m4a, .wav, .flac, etc.)
uv run lyrics-gen ~/Downloads/track.mp3 --copy

# Shift all timestamps by an offset (in seconds)
uv run lyrics-gen "https://music.youtube.com/watch?v=VIDEO_ID" --offset -0.25 --copy

# Optional Gemini API backend (no local Whisper weights downloaded)
GEMINI_API_KEY="your-key" uv run lyrics-gen "https://music.youtube.com/watch?v=VIDEO_ID" --backend gemini --copy
```

> **If YouTube prompts to sign in (`Sign in to confirm you're not a bot`):**
> Pass `--cookies-from-browser "chrome:Profile 1"` (or select your Chrome profile in the Web UI's **YouTube Cookies** dropdown).

---

## Submitting Generated Lyrics to Better Lyrics (Unison)

1. Preview the generated lyrics with the built-in audio player and use the `-0.5s / -0.1s / +0.1s / +0.5s` buttons or inline editor to fine-tune timing/typos.
2. Click **Copy LRC for Unison** (and click any metadata chip to copy **Song**, **Artist**, **Duration**, or **Video ID**).
3. In Chrome on YouTube Music, open **Better Lyrics → Sources → Unison** (or click **Submit lyrics with Unison**) and paste.

---

## Development & Tests

```bash
uv run python - <<'EOF'
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("test_lrc", Path("tests/test_lrc.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
for name in sorted(dir(mod)):
    if name.startswith("test_"):
        getattr(mod, name)()
        print(f"PASS {name}")
EOF
```

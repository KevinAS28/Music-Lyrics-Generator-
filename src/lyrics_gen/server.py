"""FastAPI local web server for generating, previewing, and tweaking synced LRC lyrics."""

from __future__ import annotations

import shutil
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from .core import MODEL_ALIASES, generate_lyrics
from .lrc import shift_lrc_timestamps

STATIC_DIR = Path(__file__).parent / "static"
JOBS_ROOT = Path(tempfile.gettempdir()) / "better-lyrics-gen-jobs"
JOBS_ROOT.mkdir(parents=True, exist_ok=True)
HF_CACHE_DIR = Path.home() / ".cache" / "huggingface" / "hub"


@dataclass
class JobState:
    job_id: str
    status: str = "queued"  # queued | running | done | error
    logs: list[str] = field(default_factory=list)
    lrc: str = ""
    track: dict = field(default_factory=dict)
    detected_language: str = ""
    audio_path: str = ""
    error: str = ""
    backend: str = "mlx"
    model: str = "turbo"


_JOBS: dict[str, JobState] = {}
_JOBS_LOCK = threading.Lock()


class GenerateRequest(BaseModel):
    url: str
    backend: str = "mlx"
    model: str = "turbo"
    language: str | None = None
    word_sync: bool = False
    include_meta: bool = True
    offset: float = 0.0
    api_key: str | None = None
    cookies_from_browser: str | None = None


class ShiftRequest(BaseModel):
    lrc: str
    offset: float


app = FastAPI(title="Better Lyrics Generator")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://music.youtube.com", "http://127.0.0.1:8765", "http://localhost:8765"],
    allow_origin_regex=r"^chrome-extension://.*$",
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


def _detect_cached_models() -> list[str]:
    """Return model aliases whose HuggingFace weights are already fully cached locally."""
    cached: list[str] = []
    seen_repos: set[str] = set()
    for alias, repo in MODEL_ALIASES.items():
        if repo in seen_repos:
            continue
        seen_repos.add(repo)
        model_dir = HF_CACHE_DIR / f"models--{repo.replace('/', '--')}"
        snapshots = model_dir / "snapshots"
        if snapshots.is_dir():
            # Consider cached if a snapshot has a non-empty weights file (.safetensors or .npz).
            has_weights = any(
                p.is_file() and p.stat().st_size > 1_000_000
                for p in snapshots.rglob("*")
                if p.suffix in {".safetensors", ".npz", ".bin"}
            )
            if has_weights:
                cached.append(alias)
    return cached


@app.get("/api/health")
def health() -> dict:
    cached = _detect_cached_models()
    default_model = cached[0] if cached else "turbo"
    return {
        "ok": True,
        "cached_models": cached,
        "default_model": default_model,
    }


def _run_job(
    job_id: str,
    source: str,
    work_dir: Path,
    *,
    backend: str,
    model: str,
    language: str | None,
    word_sync: bool,
    include_meta: bool,
    offset: float,
    api_key: str | None,
    cookies_from_browser: str | None = None,
) -> None:
    def _append_log(msg: str) -> None:
        with _JOBS_LOCK:
            job = _JOBS.get(job_id)
            if job:
                job.logs.append(msg)

    with _JOBS_LOCK:
        _JOBS[job_id].status = "running"

    try:
        res = generate_lyrics(
            source,
            work_dir=work_dir,
            backend=backend,
            model=model,
            language=language or None,
            word_sync=word_sync,
            include_meta=include_meta,
            offset=offset,
            api_key=api_key,
            cookies_from_browser=cookies_from_browser,
            on_log=_append_log,
        )
        with _JOBS_LOCK:
            job = _JOBS[job_id]
            job.status = "done"
            job.lrc = res.lrc
            job.track = res.track.to_dict()
            job.detected_language = res.detected_language
            job.audio_path = str(res.audio_path)
            job.backend = res.backend
            job.model = res.model
    except Exception as exc:
        with _JOBS_LOCK:
            job = _JOBS[job_id]
            job.status = "error"
            job.error = str(exc)
            job.logs.append(f"Error: {exc}")


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))


@app.post("/api/generate")
def start_generate(req: GenerateRequest) -> dict:
    if not req.url.strip():
        raise HTTPException(status_code=400, detail="Please enter a YouTube Music URL or video ID.")

    job_id = uuid.uuid4().hex[:12]
    work_dir = JOBS_ROOT / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    with _JOBS_LOCK:
        _JOBS[job_id] = JobState(job_id=job_id, backend=req.backend, model=req.model)

    t = threading.Thread(
        target=_run_job,
        args=(job_id, req.url.strip(), work_dir),
        kwargs={
            "backend": req.backend,
            "model": req.model,
            "language": req.language,
            "word_sync": req.word_sync,
            "include_meta": req.include_meta,
            "offset": req.offset,
            "api_key": req.api_key,
            "cookies_from_browser": req.cookies_from_browser,
        },
        daemon=True,
    )
    t.start()
    return {"job_id": job_id}


@app.post("/api/upload")
async def start_upload(
    file: UploadFile = File(...),
    backend: str = Form("mlx"),
    model: str = Form("turbo"),
    language: str = Form(""),
    word_sync: bool = Form(False),
    include_meta: bool = Form(True),
    offset: float = Form(0.0),
    api_key: str = Form(""),
) -> dict:
    job_id = uuid.uuid4().hex[:12]
    work_dir = JOBS_ROOT / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "audio.mp3").name
    dest = work_dir / safe_name
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    with _JOBS_LOCK:
        _JOBS[job_id] = JobState(job_id=job_id, backend=backend, model=model)

    t = threading.Thread(
        target=_run_job,
        args=(job_id, str(dest), work_dir),
        kwargs={
            "backend": backend,
            "model": model,
            "language": language or None,
            "word_sync": word_sync,
            "include_meta": include_meta,
            "offset": offset,
            "api_key": api_key or None,
        },
        daemon=True,
    )
    t.start()
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return {
            "job_id": job.job_id,
            "status": job.status,
            "logs": list(job.logs),
            "lrc": job.lrc,
            "track": job.track,
            "detected_language": job.detected_language,
            "has_audio": bool(job.audio_path and Path(job.audio_path).is_file()),
            "error": job.error,
            "backend": job.backend,
            "model": job.model,
        }


@app.get("/api/audio/{job_id}")
def stream_audio(job_id: str) -> FileResponse:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        audio_path = job.audio_path if job else ""
    if not audio_path or not Path(audio_path).is_file():
        raise HTTPException(status_code=404, detail="Audio not available")
    return FileResponse(audio_path)


@app.post("/api/shift")
def shift_lrc(req: ShiftRequest) -> dict:
    return {"lrc": shift_lrc_timestamps(req.lrc, req.offset)}

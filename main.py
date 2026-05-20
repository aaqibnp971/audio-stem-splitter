"""FastAPI service for the Prism audio stem splitter.

Run with:  uvicorn main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import os
import shutil
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import audio_utils
import config
import splitter

app = FastAPI(title="Prism Stem Splitter", version="1.0.0")

os.makedirs(config.OUTPUT_DIR, exist_ok=True)

# Web interface assets (HTML/CSS/JS + logo) live in ./static.
_STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")

# In-memory job store.
# TODO: replace with Redis so job state survives restarts and can be shared
#       across multiple worker processes / machines.
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()

# Background pool — caps simultaneous separations at MAX_CONCURRENT_JOBS.
# Extra jobs queue here until a worker frees up.
_executor = ThreadPoolExecutor(max_workers=config.MAX_CONCURRENT_JOBS)


def _update_job(job_id: str, **fields) -> None:
    with _jobs_lock:
        if job_id in _jobs:
            _jobs[job_id].update(fields)


def _process_job(job_id: str, input_path: str) -> None:
    """Worker body: normalize input, run separation, record results."""
    _update_job(job_id, status="processing")
    out_dir = os.path.join(config.OUTPUT_DIR, job_id)
    norm_path = None
    try:
        norm_path = audio_utils.normalize_input(input_path)

        done: list[str] = []

        def _on_stem(stem_name: str, _path: str) -> None:
            done.append(stem_name)
            _update_job(
                job_id,
                progress=round(len(done) / len(config.STEMS), 4),
                stems_done=list(done),
            )

        stems = splitter.split_with_progress(norm_path, out_dir, _on_stem)
        _update_job(job_id, status="complete", progress=1.0, stems=stems)
    except Exception as exc:  # surface any failure to the status endpoint
        _update_job(job_id, status="failed", error=str(exc))
    finally:
        # Remove the raw upload and the normalized temp file; keep the stems.
        for tmp in (input_path, norm_path):
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass


@app.get("/")
async def index() -> FileResponse:
    """Serve the web interface."""
    return FileResponse(os.path.join(_STATIC_DIR, "index.html"))


@app.get("/health")
async def health() -> dict:
    """Health check — reports the model and active compute device."""
    return {
        "service": "Prism Stem Splitter",
        "model": config.MODEL_NAME,
        "device": splitter.DEVICE,
        "stems": config.STEMS,
    }


@app.post("/split")
async def split(file: UploadFile = File(...)) -> dict:
    """Accept a multipart audio upload and queue a separation job."""
    job_id = uuid.uuid4().hex
    suffix = os.path.splitext(file.filename or "")[1] or ".bin"
    fd, input_path = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as out:
            shutil.copyfileobj(file.file, out)
    finally:
        await file.close()

    with _jobs_lock:
        _jobs[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "progress": 0.0,
            "stems_done": [],
            "stems": {},
            "error": None,
            "filename": file.filename,
        }

    _executor.submit(_process_job, job_id, input_path)
    return {"job_id": job_id, "status": "queued"}


@app.get("/status/{job_id}")
async def status(job_id: str) -> dict:
    """Report job progress; include stem download URLs once complete."""
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        job = dict(job)

    response = {
        "job_id": job_id,
        "status": job["status"],
        "progress": job["progress"],
        "stems_done": job["stems_done"],
        "error": job["error"],
    }
    if job["status"] == "complete":
        response["stems"] = {
            stem: f"/download/{job_id}/{stem}" for stem in job["stems"]
        }
    return response


@app.get("/download/{job_id}/{stem_name}")
async def download(job_id: str, stem_name: str) -> FileResponse:
    """Stream a finished stem WAV file."""
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        job = dict(job)

    if job["status"] != "complete":
        raise HTTPException(status_code=409, detail=f"job is {job['status']}")

    path = job["stems"].get(stem_name)
    if not path or not os.path.exists(path):
        raise HTTPException(status_code=404, detail="stem not found")

    return FileResponse(path, media_type="audio/wav", filename=f"{stem_name}.wav")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)

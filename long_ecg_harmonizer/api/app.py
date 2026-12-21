"""HTTP API: upload an (anonymised) recording, get back the LEH-1.0 file with the signal, the beat-level
SQIs and quality classes, for the next step of the pipeline (annotation).

  uvicorn long_ecg_harmonizer.api.app:app --host 0.0.0.0 --port 8000

  POST   /jobs              upload the recording (multipart), returns the job (202)
  GET    /jobs/{id}         state (queued, running, done, failed), progress 0..1, summary, error
  GET    /jobs/{id}/result  the LEH-1.0 HDF5 file (when the state is done)
  DELETE /jobs/{id}         remove the job and its files
  GET    /health            liveness check (no key needed)

Interactive documentation: /docs
"""
from __future__ import annotations

import re
import secrets
import shutil
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .. import __version__
from ..core.process import pick_lead
from .jobs import DONE, FAILED, QUEUED, RUNNING, JobStore, new_id, now
from .settings import get_settings
from .tasks import process_job

SINGLE = {".edf", ".bdf", ".rec", ".h5", ".hdf5"}
WFDB = {".hea", ".dat"}

settings = get_settings()
store = JobStore(settings.data_dir)
app = FastAPI(title="Long ECG Harmonizer API", version=__version__,
              description="Beat-level ECG quality (Good/Medium/Bad) with SQIs, exported as LEH-1.0 HDF5.")


class Summary(BaseModel):
    lead: str
    classifier: str
    duration_h: float
    n_beats: int
    hours_good: float
    hours_medium: float
    hours_bad: float


class Job(BaseModel):
    id: str
    state: Literal["queued", "running", "done", "failed"]
    progress: float
    created_utc: str
    started_utc: str | None = None
    finished_utc: str | None = None
    input_file: str
    options: dict
    output_file: str | None = None
    summary: Summary | None = None
    validation_problems: list[str] = []
    error: str | None = None


def require_key(x_api_key: str | None = Header(default=None)) -> None:
    if settings.api_key and not secrets.compare_digest(x_api_key or "", settings.api_key):
        raise HTTPException(401, "Missing or wrong X-API-Key header.")


def _job_or_404(job_id: str) -> dict:
    job = store.get(job_id)
    if job is None:
        raise HTTPException(404, "Job not found.")
    return job


def _safe_name(name: str | None) -> str:
    n = re.sub(r"[^A-Za-z0-9._-]", "_", Path(name or "").name).lstrip(".")
    if not n:
        raise HTTPException(422, "Every uploaded file needs a file name.")
    return n


def _check_files(names: list[str]) -> str:
    """The file the recording is opened from: the single file, or the .hea of a WFDB record."""
    exts = [Path(n).suffix.lower() for n in names]
    if len(set(names)) != len(names):
        raise HTTPException(422, "Two uploaded files have the same name.")
    if any(e not in SINGLE | WFDB for e in exts):
        raise HTTPException(422, "Unsupported file type. Upload one .h5/.hdf5, .edf, .bdf or .rec file, "
                                 "or the .hea and .dat files of one WFDB record.")
    if len(names) == 1 and exts[0] in SINGLE:
        return names[0]
    if exts.count(".hea") == 1 and all(e in WFDB for e in exts):
        return names[exts.index(".hea")]
    raise HTTPException(422, "Upload one recording: a single file, or one .hea file with its .dat file(s).")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "version": __version__}


@app.post("/jobs", status_code=202, response_model=Job, dependencies=[Depends(require_key)])
def create_job(files: list[UploadFile] = File(..., description="The recording: one HDF5/EDF/BDF file, "
                                                                "or the .hea and .dat files of a WFDB record"),
               lead: str | None = Form(None, description="Lead name or index; default lead II or the first ECG lead"),
               classifier: Literal["rules", "lgbm"] = Form("rules"),
               include_sqi: bool = Form(True, description="Write the SQI features of every beat"),
               t_wave_rejection: bool = Form(True)) -> dict:
    names = [_safe_name(f.filename) for f in files]
    input_file = _check_files(names)
    job_id = new_id()
    store.prepare(job_id)
    try:
        limit, total = settings.max_upload_mb << 20, 0
        for f, name in zip(files, names):
            with open(store.input_dir(job_id) / name, "wb") as out:
                while chunk := f.file.read(1 << 20):
                    total += len(chunk)
                    if total > limit:
                        raise HTTPException(413, f"Upload larger than {settings.max_upload_mb} MB.")
                    out.write(chunk)
        src = str(store.input_dir(job_id) / input_file)
        try:                                         # reject unreadable files now, not in the worker
            pick_lead(src, lead)
        except Exception as e:                       # without the server's folder names
            raise HTTPException(422, f"Cannot read the recording: {str(e).replace(src, input_file)}")
    except BaseException:
        store.delete(job_id)
        raise
    job = store.write(dict(id=job_id, state=QUEUED, progress=0.0, created_utc=now(), input_file=input_file,
                           options=dict(lead=lead, classifier=classifier, include_sqi=include_sqi,
                                        t_wave_rejection=t_wave_rejection),
                           validation_problems=[]))
    try:
        process_job.send(job_id)
    except Exception as e:
        store.update(job_id, state=FAILED, finished_utc=now(), error=f"Could not queue the job: {e}")
        raise HTTPException(503, "The job queue is not reachable; try again later.")
    return job


@app.get("/jobs/{job_id}", response_model=Job, dependencies=[Depends(require_key)])
def get_job(job_id: str) -> dict:
    return _job_or_404(job_id)


@app.get("/jobs/{job_id}/result", dependencies=[Depends(require_key)],
         responses={200: {"content": {"application/x-hdf5": {}}, "description": "The LEH-1.0 file"}})
def get_result(job_id: str) -> FileResponse:
    job = _job_or_404(job_id)
    if job["state"] != DONE:
        raise HTTPException(409, f"The job is {job['state']}; the result is available when it is done.")
    path = store.output_dir(job_id) / job["output_file"]
    return FileResponse(path, media_type="application/x-hdf5", filename=job["output_file"])


@app.delete("/jobs/{job_id}", status_code=204, dependencies=[Depends(require_key)])
def delete_job(job_id: str) -> None:
    job = _job_or_404(job_id)
    if job["state"] in (QUEUED, RUNNING):
        raise HTTPException(409, f"The job is {job['state']}; delete it when it is done or failed.")
    store.delete(job_id)

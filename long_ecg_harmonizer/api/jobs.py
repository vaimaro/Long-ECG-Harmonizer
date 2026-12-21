"""Job folders on the storage shared by the API and the workers.

  <data_dir>/<job id>/job.json      state, progress, options, summary, error
  <data_dir>/<job id>/input/        the uploaded recording (one file, or the .hea + .dat files of WFDB)
  <data_dir>/<job id>/output/       the LEH-1.0 result

job.json is replaced atomically, so a reader never sees a half-written file. After creation only
the worker that runs the job writes it.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

QUEUED, RUNNING, DONE, FAILED = "queued", "running", "done", "failed"
_ID = re.compile(r"^[0-9a-f]{32}$")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex


def valid_id(job_id: str) -> bool:
    return bool(_ID.match(job_id or ""))


class JobStore:
    def __init__(self, root: Path):
        self.root = Path(root)

    def dir(self, job_id: str) -> Path:
        if not valid_id(job_id):
            raise KeyError(job_id)
        return self.root / job_id

    def input_dir(self, job_id: str) -> Path:
        return self.dir(job_id) / "input"

    def output_dir(self, job_id: str) -> Path:
        return self.dir(job_id) / "output"

    def prepare(self, job_id: str) -> None:
        self.input_dir(job_id).mkdir(parents=True, exist_ok=True)
        self.output_dir(job_id).mkdir(parents=True, exist_ok=True)

    def get(self, job_id: str) -> dict | None:
        try:
            with open(self.dir(job_id) / "job.json", encoding="utf-8") as f:
                return json.load(f)
        except (KeyError, FileNotFoundError):
            return None

    def write(self, job: dict) -> dict:
        d = self.dir(job["id"])
        tmp = d / f"job.json.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(job, f, indent=1)
        os.replace(tmp, d / "job.json")
        return job

    def update(self, job_id: str, **fields) -> dict:
        job = self.get(job_id)
        if job is None:
            raise KeyError(job_id)
        job.update(fields)
        return self.write(job)

    def delete(self, job_id: str) -> None:
        shutil.rmtree(self.dir(job_id), ignore_errors=True)

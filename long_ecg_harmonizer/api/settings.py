"""API and worker settings, read from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path           # LEH_API_DATA_DIR: job folders (shared by the API and the workers)
    broker_url: str          # LEH_BROKER_URL: redis://..., amqp://... or "stub" (tests)
    api_key: str             # LEH_API_KEY: required in the X-API-Key header; empty = no key
    max_upload_mb: int       # LEH_MAX_UPLOAD_MB: largest accepted upload (all files of a job)
    job_time_limit_s: int    # LEH_JOB_TIME_LIMIT_S: a job running longer is stopped and fails
    queue: str               # LEH_QUEUE: Dramatiq queue name


@lru_cache
def get_settings() -> Settings:
    e = os.environ.get
    return Settings(data_dir=Path(e("LEH_API_DATA_DIR", "data/api")).resolve(),
                    broker_url=e("LEH_BROKER_URL", "redis://localhost:6379/0"),
                    api_key=e("LEH_API_KEY", ""),
                    max_upload_mb=int(e("LEH_MAX_UPLOAD_MB", "4096")),
                    job_time_limit_s=int(e("LEH_JOB_TIME_LIMIT_S", str(4 * 3600))),
                    queue=e("LEH_QUEUE", "leh"))

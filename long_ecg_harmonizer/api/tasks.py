"""Dramatiq worker: runs one job from its uploaded recording to the LEH-1.0 file.

  dramatiq long_ecg_harmonizer.api.tasks --processes 2 --threads 1 --queues leh

One thread per process: a job keeps the whole lead in memory and uses a full CPU core,
so scale with --processes (or more worker containers), not threads. Set the environment variable
dramatiq_queue_prefetch=1 (done in the Docker image), otherwise a process reserves a second job
while another process is idle.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import dramatiq

from ..core.process import ProcessOptions, process_recording
from .jobs import DONE, FAILED, RUNNING, JobStore, now
from .settings import get_settings

log = logging.getLogger(__name__)
settings = get_settings()


def _make_broker(url: str) -> dramatiq.Broker:
    if url == "stub":
        from dramatiq.brokers.stub import StubBroker
        return StubBroker()
    if url.startswith(("amqp://", "amqps://")):
        from dramatiq.brokers.rabbitmq import RabbitmqBroker
        return RabbitmqBroker(url=url)
    from dramatiq.brokers.redis import RedisBroker
    return RedisBroker(url=url)


broker = _make_broker(settings.broker_url)
dramatiq.set_broker(broker)


@dramatiq.actor(queue_name=settings.queue, max_retries=0, time_limit=settings.job_time_limit_s * 1000)
def process_job(job_id: str) -> None:
    """No retries: a recording that fails once fails again. The error is stored in the job."""
    store = JobStore(settings.data_dir)
    job = store.get(job_id)
    if job is None:
        log.warning("job %s no longer exists", job_id)
        return
    store.update(job_id, state=RUNNING, started_utc=now(), progress=0.0)
    last = [0.0, 0.0]                                    # time and value of the last progress write

    def progress(f: float) -> None:
        t = time.monotonic()
        if f >= 1.0 or (t - last[0] >= 2.0 and f - last[1] >= 0.01):
            last[:] = [t, f]
            store.update(job_id, progress=round(min(f, 0.99), 3))

    try:
        src = store.input_dir(job_id) / job["input_file"]
        out = store.output_dir(job_id) / f"{Path(job['input_file']).stem}_harm.h5"
        # The file comes from the anonymisation step: keep its subject ID and dates as they are.
        opts = ProcessOptions(**job["options"], pseudonymise=False, date_shift_days=0)
        r = process_recording(src, out, opts, progress=progress)
        store.update(job_id, state=DONE, progress=1.0, finished_utc=now(), output_file=r.output.name,
                     summary=r.summary, validation_problems=r.problems)
        log.info("job %s done: %s", job_id, r.summary)
    except BaseException as e:                           # also the time limit (dramatiq Interrupt)
        msg = str(e) or type(e).__name__
        if type(e).__name__ == "TimeLimitExceeded":
            msg = f"Stopped after the time limit of {settings.job_time_limit_s} s."
        log.exception("job %s failed", job_id)
        try:
            store.update(job_id, state=FAILED, finished_utc=now(), error=msg)
        except KeyError:
            pass                                         # deleted meanwhile
        if not isinstance(e, Exception):
            raise

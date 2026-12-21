import io

import h5py
import pytest
from dramatiq import Worker
from fastapi.testclient import TestClient

from long_ecg_harmonizer.api.app import app, settings, store
from long_ecg_harmonizer.api.tasks import broker
from long_ecg_harmonizer.export.validator import validate

KEY = {"X-API-Key": "test-key"}


@pytest.fixture
def client():
    broker.flush_all()
    return TestClient(app)


def run_worker():
    w = Worker(broker, worker_timeout=100, worker_threads=1)
    w.start()
    try:
        broker.join(settings.queue, timeout=600_000)
        w.join()
    finally:
        w.stop()


def upload(client, path, **form):
    with open(path, "rb") as f:
        return client.post("/jobs", headers=KEY, files=[("files", (path.name, f, "application/x-hdf5"))], data=form)


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_key_required(client, anonymised_h5):
    assert client.get("/jobs/" + "0" * 32).status_code == 401
    with open(anonymised_h5, "rb") as f:
        r = client.post("/jobs", files=[("files", ("a.h5", f))])
    assert r.status_code == 401


def test_rejects_bad_uploads(client, tmp_path):
    before = set(settings.data_dir.iterdir())
    r = client.post("/jobs", headers=KEY, files=[("files", ("notes.txt", io.BytesIO(b"x")))])
    assert r.status_code == 422
    r = client.post("/jobs", headers=KEY, files=[("files", ("a.h5", io.BytesIO(b"not hdf5")))])
    assert r.status_code == 422 and "Cannot read" in r.json()["detail"]
    r = client.post("/jobs", headers=KEY, files=[("files", ("a.edf", io.BytesIO(b"x"))),
                                                 ("files", ("b.edf", io.BytesIO(b"x")))])
    assert r.status_code == 422
    assert set(settings.data_dir.iterdir()) == before, "rejected uploads must not leave job folders"


def test_unknown_lead(client, anonymised_h5):
    r = upload(client, anonymised_h5, lead="V5")
    assert r.status_code == 422 and "not found" in r.json()["detail"]


def test_unknown_job(client):
    assert client.get("/jobs/" + "f" * 32, headers=KEY).status_code == 404
    assert client.get("/jobs/../../etc", headers=KEY).status_code == 404


def test_job_end_to_end(client, anonymised_h5, tmp_path):
    r = upload(client, anonymised_h5, classifier="rules")
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["state"] == "queued" and job["input_file"] == "S-0001.h5"
    assert client.get(f"/jobs/{job['id']}/result", headers=KEY).status_code == 409
    assert client.delete(f"/jobs/{job['id']}", headers=KEY).status_code == 409

    run_worker()

    job = client.get(f"/jobs/{job['id']}", headers=KEY).json()
    assert job["state"] == "done", job.get("error")
    assert job["progress"] == 1.0 and job["validation_problems"] == []
    sm = job["summary"]
    assert sm["lead"] == "II" and 190 <= sm["n_beats"] <= 220          # 3 min at 70 bpm
    assert sm["hours_good"] > 0.8 * sm["duration_h"]

    res = client.get(f"/jobs/{job['id']}/result", headers=KEY)
    assert res.status_code == 200 and res.headers["content-type"] == "application/x-hdf5"
    out = tmp_path / "result.h5"
    out.write_bytes(res.content)
    assert validate(str(out)) == []
    with h5py.File(out, "r") as f:
        assert f["signal/ECG"].attrs["fs"] == 500 and f["signal/ECG"].shape[0] == 180 * 500
        assert "beats/sqi" in f and len(f["beats/sqi"]) > 0
        m = f["metadata"].attrs
        assert m["subject_id"] == "S-0001"                 # the upstream ID is kept, not pseudonymised again
        assert m["start_time"] == "2026-01-01T08:00:00" and m["source_format"] == "HDF5"

    assert client.delete(f"/jobs/{job['id']}", headers=KEY).status_code == 204
    assert store.get(job["id"]) is None


def test_failed_job_reports_error(client, anonymised_h5, monkeypatch):
    import long_ecg_harmonizer.api.tasks as tasks

    def boom(*a, **k):
        raise RuntimeError("analysis exploded")
    monkeypatch.setattr(tasks, "process_recording", boom)
    job = upload(client, anonymised_h5).json()
    run_worker()
    job = client.get(f"/jobs/{job['id']}", headers=KEY).json()
    assert job["state"] == "failed" and job["error"] == "analysis exploded"

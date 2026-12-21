import h5py
import numpy as np
import pytest

from long_ecg_harmonizer.io import open_recording
from long_ecg_harmonizer.io.hdf5_generic import Hdf5Reader


def test_one_lead_per_dataset(anonymised_h5):
    with open_recording(anonymised_h5) as r:
        assert isinstance(r, Hdf5Reader)
        assert [l.name for l in r.info.leads] == ["II"]
        assert r.info.leads[0].fs == 250.0
        assert r.info.subject_id == "S-0001"
        assert r.info.start_time.isoformat() == "2026-01-01T08:00:00"
        assert r.default_lead().name == "II"
        x, clip = r.read(0, 0, 500)
        assert x.dtype == np.float32 and len(x) == 500 and not clip.any()


def test_matrix_with_gain_units_and_clipping(tmp_path):
    p = tmp_path / "rec.hdf5"
    d = np.zeros((1000, 3), np.int16)
    d[:, 1] = 200                                   # (200 - 50) / 100 = 1.5 uV = 0.0015 mV
    d[10, 2] = np.iinfo(np.int16).max
    with h5py.File(p, "w") as f:
        g = f.create_group("signals")
        g.attrs["sampling_rate"] = 500
        ds = g.create_dataset("ecg", data=d)
        ds.attrs.update(gain=100.0, baseline=50.0, units="uV", lead_names=["I", "II", "V1"])
    with open_recording(p) as r:
        assert [l.name for l in r.info.leads] == ["I", "II", "V1"]
        assert all(l.n_samples == 1000 and l.fs == 500 for l in r.info.leads)
        x, _ = r.read(1, 0, 10)
        np.testing.assert_allclose(x, (200 - 50) / 100 * 1e-3)
        _, clip = r.read(2, 0, 20)
        assert clip[10] and clip.sum() == 1


def test_leads_by_rows_without_names(tmp_path):
    p = tmp_path / "rows.h5"
    with h5py.File(p, "w") as f:
        f.create_dataset("data", data=np.ones((2, 3000), np.float32)).attrs["fs"] = 100
    with open_recording(p) as r:
        assert [l.name for l in r.info.leads] == ["data[0]", "data[1]"]
        assert r.info.leads[0].n_samples == 3000
        assert len(r.read(1, 100, 200)[0]) == 100


def test_no_signal(tmp_path):
    p = tmp_path / "empty.h5"
    with h5py.File(p, "w") as f:
        f.create_dataset("x", data=np.ones(10))      # no sampling rate
    with pytest.raises(ValueError, match="No signals"):
        open_recording(p)

import os
import tempfile

import h5py
import numpy as np
import pytest

# The API reads its settings when it is imported: point it at an in-memory broker and a temporary folder.
os.environ["LEH_BROKER_URL"] = "stub"
os.environ["LEH_API_DATA_DIR"] = tempfile.mkdtemp(prefix="leh_api_test_")
os.environ["LEH_API_KEY"] = "test-key"


def synthetic_ecg(fs: float = 250.0, seconds: float = 180.0, hr: float = 70.0, seed: int = 0) -> np.ndarray:
    """Clean sinus rhythm in mV (P, QRS, T as Gaussians) with a little noise."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(fs * seconds)) / fs
    x = np.zeros_like(t)
    rr = 60.0 / hr
    for b in np.arange(0.5, seconds - 0.5, rr):
        b += rng.normal(0, 0.01)
        for dt, amp, width in ((-0.2, 0.12, 0.025), (-0.03, -0.1, 0.008), (0.0, 1.2, 0.01),
                               (0.03, -0.25, 0.008), (0.25, 0.3, 0.04)):
            x += amp * np.exp(-0.5 * ((t - b - dt) / width) ** 2)
    return (x + rng.normal(0, 0.01, len(t))).astype(np.float32)


@pytest.fixture
def anonymised_h5(tmp_path):
    """A plain HDF5 recording as an anonymisation step might write it (not LEH-1.0)."""
    p = tmp_path / "S-0001.h5"
    with h5py.File(p, "w") as f:
        f.attrs["subject_id"] = "S-0001"
        f.attrs["start_time"] = "2026-01-01T08:00:00"
        ds = f.create_dataset("ecg/II", data=synthetic_ecg())
        ds.attrs["fs"] = 250.0
        ds.attrs["unit"] = "mV"
    return p

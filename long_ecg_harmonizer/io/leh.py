"""Reader for harmonized LEH-1.0 HDF5 files (the application's own export format).

Other HDF5 layouts are not supported in version 1.0.
"""
from __future__ import annotations

from datetime import datetime

import h5py
import numpy as np

from ..export.schema import SCHEMA
from .base import LeadInfo, Reader, SourceInfo


class NotLehFile(ValueError):
    pass


def _s(v):
    return v.decode() if isinstance(v, bytes) else (str(v) if v is not None else "")


class LehReader(Reader):
    format_name = "LEH-1.0"

    def _open(self) -> SourceInfo:
        self._f = h5py.File(self.path, "r")
        f = self._f
        if _s(f.attrs.get("schema", "")) != SCHEMA:
            f.close()
            raise NotLehFile("This HDF5 file is not a harmonized LEH-1.0 file. "
                             "Only LEH-1.0 HDF5 files are supported in this version.")
        ds = f["signal/ECG"]
        a = ds.attrs
        self._gain, self._base = float(a["gain"]), float(a["baseline"])
        self._clip = int(a["clip_value"])
        lead = LeadInfo(0, _s(a["lead_name"]) or "ECG", float(a["fs"]), int(ds.shape[0]), "mV", True)
        m = f["metadata"].attrs
        st = _s(m.get("start_time", ""))
        try:
            start = datetime.fromisoformat(st) if st else None
        except ValueError:
            start = None
        extra = {k: _s(v) for k, v in m.items()}
        events = []
        if "annotations/source_events/onset_s" in f:
            g = f["annotations/source_events"]
            events = [(float(o), float(d), _s(t)) for o, d, t in zip(g["onset_s"][:], g["duration_s"][:], g["text"][:])]
        return SourceInfo(self.path, SCHEMA, [lead], start, _s(m.get("subject_id", "")),
                          _s(m.get("device", "")), extra, events)

    def read(self, lead: int, start: int, stop: int):
        d = self._f["signal/ECG"][start:stop].astype(np.float32)
        clip = np.abs(d) >= self._clip
        return (d - self._base) / self._gain, clip

    def signal_dataset(self):
        return self._f["signal/ECG"]

    def has_results(self) -> bool:
        return "beats/r_sample" in self._f and self._f["beats/r_sample"].shape[0] > 0

    def close(self):
        try:
            self._f.close()
        except Exception:
            pass

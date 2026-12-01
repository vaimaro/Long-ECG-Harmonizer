"""Common reader interface for long ECG recordings.

Every reader opens a file lazily and returns any sample range of any lead in millivolts,
so that recordings of several days are never loaded into memory at once.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np


@dataclass
class LeadInfo:
    index: int
    name: str
    fs: float
    n_samples: int
    unit: str = "mV"
    is_ecg: bool = True          # False for accelerometer, annotations, etc.

    @property
    def duration_s(self) -> float:
        return self.n_samples / self.fs if self.fs else 0.0


@dataclass
class SourceInfo:
    path: str
    format: str                                  # "EDF", "EDF+", "BDF", "WFDB", "LEH-1.0"
    leads: list[LeadInfo]
    start_time: datetime | None = None
    subject_id: str = ""
    device: str = ""
    extra: dict = field(default_factory=dict)    # format-specific header fields
    events: list[tuple[float, float, str]] = field(default_factory=list)  # (onset s, duration s, text)


class Reader:
    """Base class. Subclasses implement _open() and read()."""

    format_name = "?"

    def __init__(self, path: str):
        self.path = str(path)
        self.info: SourceInfo = self._open()

    # -- to implement
    def _open(self) -> SourceInfo:
        raise NotImplementedError

    def read(self, lead: int, start: int, stop: int) -> tuple[np.ndarray, np.ndarray]:
        """Return (signal in mV as float32, boolean mask of samples at the converter limits)."""
        raise NotImplementedError

    def close(self) -> None:
        pass

    # -- helpers
    def ecg_leads(self) -> list[LeadInfo]:
        return [l for l in self.info.leads if l.is_ecg]

    def default_lead(self) -> LeadInfo:
        """Lead II if present, otherwise the first ECG lead."""
        ecg = self.ecg_leads() or self.info.leads
        for l in ecg:
            if l.name.replace("ECG", "").strip().upper() in ("II", "LEAD II", "MLII"):
                return l
        return ecg[0]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def unit_scale_to_mv(unit: str) -> float:
    u = (unit or "").strip().replace("µ", "u").replace("μ", "u").lower()
    return {"uv": 1e-3, "mv": 1.0, "v": 1e3, "nv": 1e-6}.get(u, 1.0)


NON_ECG_HINTS = ("acc", "resp", "spo2", "pleth", "temp", "annotation", "marker", "event", "status",
                 "battery", "pos", "x", "y", "z", "light", "imp")


def looks_like_ecg(label: str, unit: str) -> bool:
    lab = label.strip().lower()
    u = (unit or "").strip().replace("µ", "u").replace("μ", "u").lower()
    if "ecg" in lab or "ekg" in lab:
        return True
    if lab in ("i", "ii", "iii", "avr", "avl", "avf", "v1", "v2", "v3", "v4", "v5", "v6", "mlii", "ml2"):
        return True
    if any(lab.startswith(h) for h in NON_ECG_HINTS):
        return False
    return u in ("uv", "mv", "v")

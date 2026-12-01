"""Validation of LEH-1.0 files: required structure, dtypes, consistent lengths and label codes."""
from __future__ import annotations

import h5py
import numpy as np

from .schema import BEAT_COLUMNS, REQUIRED, SCHEMA, SEGMENT_COLUMNS


def validate(path: str) -> list[str]:
    """Return a list of problems (empty if the file is valid)."""
    errs: list[str] = []
    with h5py.File(path, "r") as f:
        sch = f.attrs.get("schema", b"")
        sch = sch.decode() if isinstance(sch, bytes) else str(sch)
        if sch != SCHEMA:
            return [f"schema attribute is {sch!r}, expected {SCHEMA!r}"]
        for a in REQUIRED["root_attrs"]:
            if a not in f.attrs:
                errs.append(f"missing root attribute {a}")
        for g in REQUIRED["groups"]:
            if g not in f or not isinstance(f[g], h5py.Group):
                errs.append(f"missing group /{g}")
        for d in REQUIRED["datasets"]:
            if d not in f or not isinstance(f[d], h5py.Dataset):
                errs.append(f"missing dataset /{d}")
        if errs:
            return errs
        for grp, key in (("signal/ECG", "signal_attrs"), ("metadata", "metadata_attrs"), ("provenance", "provenance_attrs")):
            for a in REQUIRED[key]:
                if a not in f[grp].attrs:
                    errs.append(f"missing attribute {a} on /{grp}")
        sig = f["signal/ECG"]
        if sig.dtype != np.int16:
            errs.append(f"/signal/ECG dtype {sig.dtype}, expected int16")
        fs = float(sig.attrs.get("fs", 0))
        if fs != 500.0:
            errs.append(f"/signal/ECG fs = {fs}, expected 500")
        n = sig.shape[0]
        nb = f["beats/r_sample"].shape[0]
        for c, dt in BEAT_COLUMNS.items():
            d = f[f"beats/{c}"]
            if d.shape[0] != nb:
                errs.append(f"/beats/{c} has {d.shape[0]} rows, expected {nb}")
            if d.dtype != np.dtype(dt):
                errs.append(f"/beats/{c} dtype {d.dtype}, expected {dt}")
        if "beats/sqi" in f:
            for c in f["beats/sqi"]:
                if f["beats/sqi"][c].shape[0] != nb:
                    errs.append(f"/beats/sqi/{c} has wrong length")
        if nb:
            r = f["beats/r_sample"][:]
            if np.any(np.diff(r) <= 0):
                errs.append("/beats/r_sample is not strictly increasing")
            if r[0] < 0 or r[-1] >= n:
                errs.append("/beats/r_sample outside the signal")
            for c in ("label", "label_algorithm"):
                v = f[f"beats/{c}"][:]
                if not np.isin(v, [0, 1, 2, 3]).all():
                    errs.append(f"/beats/{c} contains codes other than 0-3")
        ns = f["quality/segments/start_s"].shape[0]
        for c in SEGMENT_COLUMNS:
            if f[f"quality/segments/{c}"].shape[0] != ns:
                errs.append(f"/quality/segments/{c} has wrong length")
        if ns:
            s, e = f["quality/segments/start_s"][:], f["quality/segments/end_s"][:]
            if np.any(e < s) or np.any(s[1:] < e[:-1] - 1e-6):
                errs.append("/quality/segments overlap or are unordered")
        dur = n / fs if fs else 0
        if f["quality/per_second"].shape[0] != int(np.ceil(dur)):
            errs.append("/quality/per_second length does not match the signal duration")
    return errs

"""Reader for HDF5 recordings in other layouts than LEH-1.0 (for example the output of an
anonymisation step).

A signal is any numeric dataset with a sampling-rate attribute, on the dataset itself or on
one of its parent groups:
  fs, sampling_rate, sample_rate, sampling_frequency, sfreq
- 1-D dataset: one lead, named after the dataset (or its lead_name / label attribute).
- 2-D dataset: several leads; the longer axis is time. Lead names from the attribute
  lead_names, channel_names, labels or leads (one per lead), otherwise <dataset>[k].
Physical values: x = (stored - baseline) / gain if a gain attribute is present,
otherwise stored * scale_factor + add_offset (both optional), then converted from the
unit attribute (unit or units: V, mV, uV, nV; mV if missing) to mV.
Integer samples at the limits of their type are marked as converter clipping.
Recording metadata (start_time as ISO 8601, subject_id, device) is read from the attributes
of the root or of a /metadata group.
"""
from __future__ import annotations

from datetime import datetime

import h5py
import numpy as np

from .base import LeadInfo, Reader, SourceInfo, looks_like_ecg, unit_scale_to_mv

FS_ATTRS = ("fs", "sampling_rate", "sample_rate", "sampling_frequency", "sfreq")
NAME_ATTRS = ("lead_names", "channel_names", "labels", "leads")


def _s(v) -> str:
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace")
    if isinstance(v, np.ndarray) and v.shape == ():
        return _s(v.item())
    return "" if v is None else str(v)


def _first(attrs, names):
    for n in names:
        if n in attrs:
            return attrs[n]
    return None


def _scalar(v) -> float | None:
    try:
        return float(np.asarray(v).reshape(-1)[0])
    except (TypeError, ValueError, IndexError):
        return None


class Hdf5Reader(Reader):
    format_name = "HDF5"

    def _open(self) -> SourceInfo:
        self._f = h5py.File(self.path, "r")
        try:
            return self._scan()
        except Exception:
            self._f.close()
            raise

    def _scan(self) -> SourceInfo:
        f = self._f
        leads: list[LeadInfo] = []
        self._src = []          # per lead: (dataset, column or None, time axis, slope, offset)

        def visit(name, obj):
            if not isinstance(obj, h5py.Dataset) or obj.ndim not in (1, 2) or obj.dtype.kind not in "iuf":
                return
            fs, node = None, obj
            while fs is None and node is not None:
                fs = _scalar(_first(node.attrs, FS_ATTRS))
                node = node.parent if node.name != "/" else None
            if not fs or fs <= 0:
                return
            a = obj.attrs
            unit = _s(_first(a, ("unit", "units"))) or "mV"
            to_mv = unit_scale_to_mv(unit)
            gain = _scalar(a["gain"]) if "gain" in a else None
            if gain:
                slope, offset = 1.0 / gain, -(_scalar(a.get("baseline", 0.0)) or 0.0) / gain
            else:
                slope = _scalar(a.get("scale_factor", 1.0)) or 1.0
                offset = _scalar(a.get("add_offset", 0.0)) or 0.0
            slope, offset = slope * to_mv, offset * to_mv
            base = name.rsplit("/", 1)[-1]
            if obj.ndim == 1:
                label = _s(_first(a, ("lead_name", "label"))) or base
                cols, axis, n = [(None, label)], 0, obj.shape[0]
            else:
                axis = 0 if obj.shape[0] >= obj.shape[1] else 1
                n, k = obj.shape[axis], obj.shape[1 - axis]
                names = _first(a, NAME_ATTRS)
                names = [_s(x) for x in np.asarray(names).reshape(-1)] if names is not None else []
                if len(names) != k:
                    names = [f"{base}[{j}]" for j in range(k)]
                cols = list(enumerate(names))
            for col, label in cols:
                leads.append(LeadInfo(len(leads), label, float(fs), int(n), unit, looks_like_ecg(label, unit)))
                self._src.append((obj, col, axis, slope, offset))

        f.visititems(visit)
        if not leads:
            raise ValueError("No signals found in this HDF5 file: expected numeric datasets with a sampling-rate "
                             f"attribute ({', '.join(FS_ATTRS)}) or the LEH-1.0 layout.")
        meta = dict(f.attrs)
        if "metadata" in f and isinstance(f["metadata"], h5py.Group):
            meta.update(f["metadata"].attrs)
        st = _s(meta.get("start_time", ""))
        try:
            start = datetime.fromisoformat(st) if st else None
        except ValueError:
            start = None
        extra = {k: _s(v) for k, v in meta.items() if np.asarray(v).size == 1}
        return SourceInfo(self.path, self.format_name, leads, start, _s(meta.get("subject_id", "")),
                          _s(meta.get("device", "")), extra, [])

    def read(self, lead: int, start: int, stop: int):
        ds, col, axis, slope, offset = self._src[lead]
        stop = min(stop, self.info.leads[lead].n_samples)
        if col is None:
            d = ds[start:stop]
        elif axis == 0:
            d = ds[start:stop, col]
        else:
            d = ds[col, start:stop]
        if ds.dtype.kind in "iu":
            lim = np.iinfo(ds.dtype)
            clip = (d <= lim.min) | (d >= lim.max)
        else:
            clip = np.zeros(d.shape, bool)
        x = d.astype(np.float64) * slope + offset
        return x.astype(np.float32), clip

    def close(self):
        try:
            self._f.close()
        except Exception:
            pass

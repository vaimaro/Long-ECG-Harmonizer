"""WFDB reader. Format-16/212 single-file records use a fast memory-mapped path;
all other records are read with the wfdb package (sampfrom/sampto)."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .base import LeadInfo, Reader, SourceInfo, looks_like_ecg, unit_scale_to_mv


class WfdbReader(Reader):
    format_name = "WFDB"

    def _open(self) -> SourceInfo:
        import wfdb
        p = Path(self.path)
        self._rec = str(p.with_suffix("")) if p.suffix.lower() in (".hea", ".dat") else str(p)
        h = wfdb.rdheader(self._rec)
        self._h = h
        n = int(h.sig_len or 0)
        leads = []
        self._conv = []
        for i, name in enumerate(h.sig_name or []):
            unit = (h.units[i] if h.units else "mV") or "mV"
            gain = float(h.adc_gain[i]) or 200.0
            base = float(h.baseline[i]) if h.baseline else 0.0
            res = int(h.adc_res[i]) if h.adc_res and h.adc_res[i] else {"16": 16, "212": 12, "80": 8, "24": 24, "32": 32}.get(str(h.fmt[i]), 16)
            lo, hi = -(2 ** (res - 1)), 2 ** (res - 1) - 1
            self._conv.append((gain, base, unit_scale_to_mv(unit), lo, hi))
            leads.append(LeadInfo(i, name, float(h.fs), n, unit, looks_like_ecg(name, unit)))
        # fast path: single .dat file, format 16, all signals interleaved
        self._mm = None
        fnames = set(h.file_name or [])
        offsets = [o for o in (getattr(h, "byte_offset", None) or []) if o]
        if len(fnames) == 1 and all(str(f) == "16" for f in h.fmt) and not offsets:
            dat = Path(self._rec).with_name(next(iter(fnames)))
            if dat.exists():
                self._mm = np.memmap(dat, dtype="<i2", mode="r").reshape(-1, len(leads))
        start = None
        if h.base_datetime is not None:
            start = h.base_datetime
        elif h.base_time is not None and h.base_date is not None:
            from datetime import datetime
            start = datetime.combine(h.base_date, h.base_time)
        comments = list(h.comments or [])
        return SourceInfo(self.path, "WFDB", leads, start, Path(self._rec).name, "",
                          {"comments": "; ".join(comments), "formats": ",".join(map(str, h.fmt))})

    def read(self, lead: int, start: int, stop: int):
        gain, base, to_mv, lo, hi = self._conv[lead]
        stop = min(stop, self.info.leads[lead].n_samples)
        if self._mm is not None:
            d = np.asarray(self._mm[start:stop, lead]).astype(np.float64)
        else:
            import wfdb
            r = wfdb.rdrecord(self._rec, sampfrom=start, sampto=stop, channels=[lead], physical=False)
            d = r.d_signal[:, 0].astype(np.float64)
        x = (d - base) / gain * to_mv
        clip = (d >= hi) | (d <= lo + 1)       # +1: WFDB reserves the lowest value for "invalid"
        return x.astype(np.float32), clip

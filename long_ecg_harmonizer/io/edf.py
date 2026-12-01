"""EDF / EDF+ / BDF reader (pyedflib), reading any sample range per signal."""
from __future__ import annotations

import numpy as np
import pyedflib

from .base import LeadInfo, Reader, SourceInfo, looks_like_ecg, unit_scale_to_mv


class EdfReader(Reader):
    format_name = "EDF"

    def _open(self) -> SourceInfo:
        self._f = pyedflib.EdfReader(self.path)
        f = self._f
        ns = f.getNSamples()
        leads, self._scale = [], []
        for i in range(f.signals_in_file):
            label = f.getLabel(i).strip()
            unit = f.getPhysicalDimension(i).strip()
            fs = float(f.getSampleFrequency(i))
            pmin, pmax = f.getPhysicalMinimum(i), f.getPhysicalMaximum(i)
            dmin, dmax = f.getDigitalMinimum(i), f.getDigitalMaximum(i)
            k = (pmax - pmin) / (dmax - dmin) if dmax != dmin else 1.0
            self._scale.append((dmin, dmax, pmin, k, unit_scale_to_mv(unit)))
            leads.append(LeadInfo(i, label or f"signal {i}", fs, int(ns[i]), unit, looks_like_ecg(label, unit)))
        ftype = {0: "EDF", 1: "EDF+", 2: "BDF", 3: "BDF+"}.get(getattr(f, "filetype", 0), "EDF")
        try:
            ann = f.readAnnotations()
            events = [(float(o), float(d), str(t)) for o, d, t in zip(*ann)]
        except Exception:
            events = []
        try:
            start = f.getStartdatetime()
        except Exception:
            start = None
        subject = (getattr(f, "getPatientCode", lambda: "")() or f.getPatientName() or "").strip()
        device = (getattr(f, "getEquipment", lambda: "")() or "").strip()
        extra = {"patient": f.getPatientName().strip() if hasattr(f, "getPatientName") else "",
                 "recording": getattr(f, "getRecordingAdditional", lambda: "")().strip(),
                 "technician": getattr(f, "getTechnician", lambda: "")().strip()}
        return SourceInfo(self.path, ftype, leads, start, subject, device, extra, events)

    def read(self, lead: int, start: int, stop: int):
        stop = min(stop, self.info.leads[lead].n_samples)
        n = max(0, stop - start)
        d = self._f.readSignal(lead, start, n, digital=True).astype(np.float64)
        dmin, dmax, pmin, k, to_mv = self._scale[lead]
        x = ((d - dmin) * k + pmin) * to_mv
        clip = (d >= dmax) | (d <= dmin)
        return x.astype(np.float32), clip

    def close(self):
        try:
            self._f.close()
        except Exception:
            pass

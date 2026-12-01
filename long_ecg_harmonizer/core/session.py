"""Session: one opened recording, its harmonized lead, the analysis result and user state.
GUI-independent; used by the desktop application and by the command-line interface."""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from ..ecgquality import VERSION as ALG_VERSION
from ..ecgquality.classify import FEATURES, RULES, classify_rules, suitability_flags
from ..ecgquality.pipeline import Cancelled as PipelineCancelled
from ..ecgquality.pipeline import Config, run
from ..export.schema import CLIP_VALUE, HARMONIZED_FS
from ..io import open_recording
from ..io.base import LeadInfo, SourceInfo
from .harmonize import Cancelled, HarmonizedSignal, from_leh_dataset, harmonize
from .pyramid import Pyramid
from .results import Results, derive

# Leave-one-subject-out values on BUT QDB (identical in 13 of 15 folds)
TUNED_RULES = dict(hf_noise_good=0.008, corr_full_good=0.95, lf_drift_good=0.20)
SQI_COLUMNS = list(FEATURES) + ["w_reason"]


def sha256_of(path: str, limit_mb: int | None = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        read = 0
        while chunk := f.read(1 << 22):
            h.update(chunk)
            read += len(chunk)
            if limit_mb and read >= limit_mb << 20:
                break
    return h.hexdigest()


def source_files(info: SourceInfo) -> list[str]:
    p = Path(info.path)
    if info.format == "WFDB":
        return [str(f) for f in sorted(p.parent.glob(p.stem + ".*")) if f.suffix.lower() in (".hea", ".dat")]
    return [str(p)]


@dataclass
class Session:
    info: SourceInfo
    lead: LeadInfo
    sig: HarmonizedSignal
    pyramid: Pyramid | None = None
    beats: pd.DataFrame | None = None
    results: Results | None = None
    rules: dict = field(default_factory=lambda: dict(TUNED_RULES))
    smoothing: int = 5
    classifier: str = "rules"
    t_wave_rejection: bool = True                   # R-peak detector option (since 0.5)
    timings: dict = field(default_factory=dict)
    templates: dict = field(default_factory=dict)    # cluster id -> (template, count)
    bookmarks: list = field(default_factory=list)    # (time_s, text)
    loaded_from_leh: bool = False
    source_sha256: str = ""

    # ------------------------------------------------------------------ construction
    @classmethod
    def open(cls, path: str, lead_index: int, progress=None, cancel=None) -> "Session":
        """Read the selected lead and harmonize it to 500 Hz (progress 0..1)."""
        t0 = time.perf_counter()
        reader = open_recording(path)
        try:
            info = reader.info
            lead = info.leads[lead_index]
            p = (lambda f: progress(0.85 * f)) if progress else None
            if info.format == "LEH-1.0":
                sig = from_leh_dataset(reader.signal_dataset(), lead.name,
                                       float(reader.signal_dataset().attrs["source_fs"]))
            else:
                sig = harmonize(reader, lead_index, HARMONIZED_FS, progress=p, cancel=cancel)
        finally:
            reader.close()
        pyr = Pyramid.build(sig.data, sig.gain, progress=(lambda f: progress(0.85 + 0.15 * f)) if progress else None)
        s = cls(info, lead, sig, pyr)
        s.timings["harmonize_s"] = time.perf_counter() - t0
        if info.format == "LEH-1.0":
            s._load_leh_results(path)
        return s

    def close(self):
        if self.sig is not None:
            self.sig.release()

    # ------------------------------------------------------------------ analysis
    def analyse(self, progress=None, cancel=None) -> None:
        t0 = time.perf_counter()
        cfg = Config(adc_rail=CLIP_VALUE, smooth_beats=self.smoothing, t_wave_rejection=self.t_wave_rejection)
        try:
            beats, _ = run(self.sig.record(), cfg, progress=progress, cancel=cancel, rules=self._rules_full())
        except PipelineCancelled:
            raise Cancelled()
        self.beats = beats
        self.timings.update({f"alg_{k}": v for k, v in cfg.timings.items()})
        self.timings["analysis_s"] = time.perf_counter() - t0
        c = cfg.clusterer
        self.templates = {k: (c.tf[k].copy(), int(c.counts[k])) for k in range(c.n)} if c is not None else {}
        self.loaded_from_leh = False
        self.relabel()

    def _rules_full(self) -> dict:
        return {**RULES, **self.rules}

    def relabel(self, rules: dict | None = None, smoothing: int | None = None, classifier: str | None = None) -> None:
        """Re-run only the classification step on stored SQIs (milliseconds).

        classifier "rules": transparent rules with the current thresholds.
        classifier "lgbm": LightGBM probabilities (computed once per analysis) -> argmax ->
        median smoothing. Rule reason codes are kept as explanatory indicators."""
        if rules is not None:
            self.rules = {**self.rules, **rules}
        if smoothing is not None:
            self.smoothing = int(smoothing)
        if classifier is not None:
            self.classifier = classifier
        if self.beats is None or len(self.beats) == 0:
            return
        b = classify_rules(self.beats, self._rules_full(), smooth=self.smoothing)
        b["quality_rules"] = b["quality"].to_numpy()
        if self.classifier == "lgbm":
            from . import lgbm
            if not all(c in b for c in lgbm.PROBA_COLS):
                pr = lgbm.predict_proba(b, self.t_wave_rejection)
                for k, c in enumerate(lgbm.PROBA_COLS):
                    b[c] = pr[:, k].astype(np.float32)
            b["quality"] = lgbm.label(b[lgbm.PROBA_COLS].to_numpy(), self.smoothing)
        self.beats = suitability_flags(b)
        self._derive()

    def _derive(self) -> None:
        self.results = derive(self.beats, self.sig.duration_s, "quality")

    # ------------------------------------------------------------------ accessors
    @property
    def fs(self) -> float:
        return self.sig.fs

    @property
    def duration_s(self) -> float:
        return self.sig.duration_s

    def has_results(self) -> bool:
        return self.beats is not None and self.results is not None

    def provenance(self) -> dict:
        return dict(algorithm="ecgquality (KTU beat-level ECG quality)", algorithm_version=ALG_VERSION,
                    classifier="rules (tuned)" if self.classifier == "rules" else "lightgbm",
                model=self._model_info(),
                    rules_json=json.dumps(self._rules_full(), sort_keys=True), smoothing=self.smoothing,
                    detectors="Pan-Tompkins-type" + (" with T-wave rejection" if self.t_wave_rejection else "")
                          + " + Elgendi two-moving-average, agreement 100 ms",
                t_wave_rejection=bool(self.t_wave_rejection),
                    harmonize_fs=float(HARMONIZED_FS),
                    resampling=f"scipy.signal.resample_poly up={self.sig.up} down={self.sig.down}",
                    analysis_time_s=float(self.timings.get("analysis_s", np.nan)))

    def _model_info(self) -> str:
        if self.classifier != "lgbm":
            return ""
        from . import lgbm
        m = lgbm.meta(self.t_wave_rejection)
        return f"{lgbm.model_file(self.t_wave_rejection).name} sha256={m.get('sha256', '')[:16]} ({m.get('name', '')})"

    # ------------------------------------------------------------------ LEH reopening
    def _load_leh_results(self, path: str) -> None:
        import h5py
        with h5py.File(path, "r") as f:
            if "beats/r_sample" not in f or f["beats/r_sample"].shape[0] == 0:
                return
            g = f["beats"]
            d = {"r_sample": g["r_sample"][:], "r_time_s": g["r_time_s"][:],
                 "quality": g["label_algorithm"][:].astype(np.int8),
                 "reason_codes": g["reason"][:].astype(np.uint16),
                 "cluster": g["cluster"][:], "confirmed": g["confirmed"][:].astype(bool)}
            for k in ("classify_ok", "rr_only_ok", "qtc_ok"):
                d[k] = g[k][:].astype(bool)
            if "sqi" in g:
                for k in g["sqi"]:
                    d[k] = g["sqi"][k][:]
            if "proba" in g:
                for k in ("p_good", "p_medium", "p_bad"):
                    if k in g["proba"]:
                        d[k] = g["proba"][k][:]
            self.beats = pd.DataFrame(d)
            pv = f["provenance"].attrs
            try:
                r = json.loads(pv["rules_json"])
                self.rules = {k: r[k] for k in TUNED_RULES if k in r}
                # files before 0.6 used the original Bad rule (morphology alone could make a beat Bad)
                self.rules["morph_bad_needs_disagreement"] = bool(r.get("morph_bad_needs_disagreement", False))
            except Exception:
                pass
            self.smoothing = int(pv.get("smoothing", 5))
            clf = pv.get("classifier", "rules")
            clf = clf.decode() if isinstance(clf, bytes) else str(clf)
            self.classifier = "lgbm" if clf.startswith("lightgbm") else "rules"
            self.t_wave_rejection = bool(pv.get("t_wave_rejection", False))   # files before 0.5: original detector
            if "annotations/bookmarks/time_s" in f:
                bm = f["annotations/bookmarks"]
                self.bookmarks = [(float(t), (x.decode() if isinstance(x, bytes) else str(x)))
                                  for t, x in zip(bm["time_s"][:], bm["text"][:])]
        self.loaded_from_leh = True
        self._derive()

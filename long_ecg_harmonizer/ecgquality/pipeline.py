"""Vendored from ecgquality_v1 (KTU). Changes: progress callback, cancellation,
clusterer kept in Config for the cluster browser.

Chunked processing cascade: pre-processing -> window gates -> beat detection ->
beat SQIs -> per-beat quality label and downstream suitability flags."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.signal import resample_poly, sosfiltfilt

from .beat_sqi import Clusterer, beat_features, local_context, local_mean, rr_features
from .classify import classify_rules, suitability_flags
from .detectors import _sos, detect_elgendi, detect_pan_tompkins, detect_xqrs, match_beats
from .io import Record
from .window_sqi import window_features


@dataclass
class Config:
    fs_target: float = 250.0
    chunk_s: float = 600.0
    overlap_s: float = 10.0
    win_s: float = 10.0
    match_tol_s: float = 0.10
    adc_rail: int = 32767
    smooth_beats: int = 5
    detector_a: str = "pt"      # "pt" (Pan-Tompkins-type) or "xqrs" (WFDB XQRS)
    t_wave_rejection: bool = True   # T-wave discrimination in detector A (False = paper v44 / app 0.4 behaviour)
    timings: dict = field(default_factory=dict)
    clusterer: object = None


class Cancelled(Exception):
    pass


def _decimation_factor(fs0: float, fs_target: float) -> int:
    return max(1, int(round(fs0 / fs_target)))


def run(record: Record, cfg: Config | None = None, progress=None, cancel=None, rules: dict | None = None):
    """progress: optional callable(fraction 0..1); cancel: optional callable returning True to stop."""
    cfg = cfg or Config()
    t_all = time.perf_counter()
    T = {k: 0.0 for k in ["read+preprocess", "window_sqi", "detect", "beat_sqi", "classify"]}
    fs0 = record.fs
    q = _decimation_factor(fs0, cfg.fs_target)
    fs = fs0 / q
    chunk = int(cfg.chunk_s * fs0) // (q * int(cfg.win_s * fs0)) * (q * int(cfg.win_s * fs0))
    ovl = int(cfg.overlap_s * fs0) // q * q
    n = record.n_samples
    win0 = int(cfg.win_s * fs0)

    clusterer = Clusterer(lq=int(0.10 * fs) + int(0.15 * fs), lf=int(0.25 * fs) + int(0.45 * fs))
    sos_bp = _sos(2, [0.5, 40], "band", fs)
    sos_hp = _sos(2, 25, "high", fs)
    sos_lf = _sos(2, 0.7, "low", fs)

    beat_parts, win_parts = [], []
    for start in range(0, n, chunk):
        t0 = time.perf_counter()
        a, b = max(0, start - ovl), min(n, start + chunk + ovl)
        core_len = min(chunk, n - start)
        adc = np.asarray(record.adc[a:b])
        x = record.to_mv(adc)
        xd = resample_poly(x - np.median(x), 1, q).astype(np.float32) if q > 1 else x - np.median(x)
        x_bp = sosfiltfilt(sos_bp, xd).astype(np.float32)
        x_hp = sosfiltfilt(sos_hp, xd).astype(np.float32)
        x_lf = sosfiltfilt(sos_lf, xd).astype(np.float32)
        T["read+preprocess"] += time.perf_counter() - t0

        # ---- window level (core part of the chunk only)
        t0 = time.perf_counter()
        c0 = start - a
        nw = core_len // win0
        core_adc = adc[c0: c0 + nw * win0].reshape(nw, win0) if nw else np.zeros((0, win0))
        clip = (np.abs(core_adc.astype(np.int32)) >= cfg.adc_rail).mean(axis=1) if nw else np.zeros(0)
        ca, cb = c0 // q, (c0 + core_len) // q
        wf = window_features(x_bp[ca:cb], xd[ca:cb], clip, fs, cfg.win_s)
        wdf = pd.DataFrame(wf)
        wdf.insert(0, "t_start_s", start / fs0 + np.arange(len(wdf)) * cfg.win_s)
        win_parts.append(wdf)
        T["window_sqi"] += time.perf_counter() - t0

        # ---- beat detection on the extended chunk; keep beats in the core part
        t0 = time.perf_counter()
        ra = detect_xqrs(x_bp, fs) if cfg.detector_a == "xqrs" else detect_pan_tompkins(x_bp, fs, tw=cfg.t_wave_rejection)
        rb = detect_elgendi(x_bp, fs)
        tol = int(cfg.match_tol_s * fs)
        conf_a = match_beats(ra, rb, tol)
        conf_b = match_beats(rb, ra, tol)
        r = np.r_[ra, rb[~conf_b]]
        confirmed = np.r_[conf_a, np.zeros((~conf_b).sum(), bool)]
        src = np.r_[np.zeros(len(ra), np.int8), np.ones((~conf_b).sum(), np.int8)]
        o = np.argsort(r, kind="stable")
        r, confirmed, src = r[o], confirmed[o], src[o]
        # drop unconfirmed beats closer than 250 ms to a confirmed one (duplicates)
        rc = r[confirmed]
        dup = ~confirmed & match_beats(r, rc, int(0.25 * fs)) if len(rc) else np.zeros(len(r), bool)
        keep = (r >= ca) & (r < cb) & ~dup
        r, confirmed, src = r[keep], confirmed[keep], src[keep]
        T["detect"] += time.perf_counter() - t0

        t0 = time.perf_counter()
        bf = beat_features(x_bp, x_hp, x_lf, r, fs, clusterer, confirmed)
        bdf = pd.DataFrame(bf)
        r_global = (a // q) + r
        bdf.insert(0, "r_sample", (r_global * q).astype(np.int64))       # original rate
        bdf.insert(1, "r_time_s", r_global / fs)
        bdf["confirmed"] = confirmed
        bdf["detector"] = np.where(src == 0, "A", "B")
        widx = np.clip(((r - ca) // int(cfg.win_s * fs)).astype(int), 0, max(len(wdf) - 1, 0))
        for k, v in wf.items():
            bdf[k] = v[widx] if len(wdf) else np.nan
        beat_parts.append(bdf)
        T["beat_sqi"] += time.perf_counter() - t0
        if cancel is not None and cancel():
            raise Cancelled()
        if callable(progress):
            progress(min(1.0, (start + chunk) / n))

    t0 = time.perf_counter()
    beats = pd.concat(beat_parts, ignore_index=True)
    beats = beats.drop_duplicates("r_sample").sort_values("r_sample").reset_index(drop=True)
    for k, v in rr_features(beats.r_time_s.to_numpy()).items():
        beats[k] = v
    beats["agree_local"] = local_mean(beats.confirmed.to_numpy(), 5)
    for k, v in local_context(beats).items():
        beats[k] = v
    beats = classify_rules(beats, rules, smooth=cfg.smooth_beats)
    beats = suitability_flags(beats)
    windows = pd.concat(win_parts, ignore_index=True)
    T["classify"] += time.perf_counter() - t0
    T["total"] = time.perf_counter() - t_all
    cfg.timings = T
    cfg.clusterer = clusterer
    return beats, windows

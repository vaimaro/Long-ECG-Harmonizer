"""Per-beat quality classification (rule-based baseline) and downstream suitability flags.

Thresholds are initial, literature/physiology-based guesses and are meant to be
tuned on annotated training data (never on the test recording).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.ndimage import median_filter

from .window_sqi import (R_BASELINE, R_HF_NOISE, R_LOWAMP_QRS, R_MORPH, R_RR, R_UNCONFIRMED)

RULES = dict(
    rr_min=0.25, rr_max=3.0,          # s; plausible RR range (30-240 bpm incl. pauses)
    agree_bad=0.70,                   # local detector agreement below this -> Bad
    agree_good=0.90,
    qrs_snr_min=2.5,                  # QRS amplitude vs. out-of-QRS RMS
    hf_noise_good=0.025,              # RMS(>25 Hz outside QRS) / QRS amplitude
    lf_drift_good=0.50,               # baseline (<0.7 Hz) range within the beat / QRS amplitude
    corr_full_good=0.85,              # correlation with own cluster's full-beat template
    corr_qrs_good=0.90,
    sign_incons_bad=0.25,             # share of neighbouring beats with flipped R polarity
    small_cluster_bad=0.40,           # share of neighbouring beats not fitting any established cluster
    morph_bad_needs_disagreement=True,   # morphology alone (polarity flips / small clusters) -> Medium, not Bad,
                                         # when both detectors agree on the R peaks (agreement >= agree_good)
)

FEATURES = ["qrs_amp", "hf_noise", "lf_drift", "iso_std", "qrs_snr", "corr_qrs", "corr_full",
            "cluster_size", "r_sign", "sign_incons", "small_cluster_frac", "rr_cv", "confirmed", "agree_local", "rr_prev", "rr_next", "rr_ratio",
            "w_std", "w_ptp", "w_flat", "w_pqrs", "w_bas", "w_hf", "w_sent", "w_kurt", "w_skew"]


def classify_rules(beats: pd.DataFrame, rules: dict | None = None, smooth: int = 5) -> pd.DataFrame:
    p = {**RULES, **(rules or {})}
    b = beats
    reason = b["w_reason"].to_numpy().astype(np.uint16).copy()

    rrp, rrn = b.rr_prev.to_numpy(), b.rr_next.to_numpy()
    rr_bad = ((rrp < p["rr_min"]) | (rrp > p["rr_max"]) | (rrn < p["rr_min"]) | (rrn > p["rr_max"]))
    agree = b.agree_local.to_numpy()
    conf = b.confirmed.to_numpy().astype(bool)
    unconf = (~conf & (agree < p["agree_good"])) | (agree < p["agree_bad"])
    lowsnr = b.qrs_snr.to_numpy() < p["qrs_snr_min"]
    morph_chaos = ((b.sign_incons.to_numpy() > p["sign_incons_bad"]) |
                   (b.small_cluster_frac.to_numpy() > p["small_cluster_bad"]))
    reason[rr_bad] |= R_RR
    reason[unconf] |= R_UNCONFIRMED
    reason[lowsnr] |= R_LOWAMP_QRS
    if p.get("morph_bad_needs_disagreement", False):
        morph_bad = morph_chaos & (agree < p["agree_good"])
    else:
        morph_bad = morph_chaos
    reason[morph_bad] |= R_MORPH
    bad = reason != 0

    hf = b.hf_noise.to_numpy() > p["hf_noise_good"]
    lf = b.lf_drift.to_numpy() > p["lf_drift_good"]
    cf = np.nan_to_num(b.corr_full.to_numpy(), nan=0.0) < p["corr_full_good"]
    cq = b.corr_qrs.to_numpy() < p["corr_qrs_good"]
    reason_m = np.zeros_like(reason)
    reason_m[hf] |= R_HF_NOISE
    reason_m[lf] |= R_BASELINE
    reason_m[cf | cq | (morph_chaos & ~morph_bad)] |= R_MORPH
    medium = ~bad & ((reason_m != 0) | (agree < p["agree_good"]))

    q = np.where(bad, 3, np.where(medium, 2, 1)).astype(np.int8)
    b["quality_raw"] = q
    b["quality"] = median_filter(q, size=smooth, mode="nearest") if smooth > 1 else q
    b["reason_codes"] = reason | reason_m
    return b


def suitability_flags(b: pd.DataFrame) -> pd.DataFrame:
    q = b.quality.to_numpy()
    prev_q = np.r_[3, q[:-1]]
    next_q = np.r_[q[1:], 3]
    neighbours_ok = (prev_q <= 2) & (next_q <= 2)
    b["classify_ok"] = (q == 1) & neighbours_ok
    b["rr_only_ok"] = (q <= 2) & neighbours_ok
    # QTc: Good beat, low noise, measurable T wave would be checked here (T-end SQIs: next version)
    b["qtc_ok"] = (q == 1) & (prev_q <= 2) & (b.lf_drift.to_numpy() < 0.3)
    return b

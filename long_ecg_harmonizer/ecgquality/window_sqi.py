"""Window-level gates and global SQIs (vectorised over all windows of a chunk)."""
from __future__ import annotations

import numpy as np

# reason-code bits (shared with beat level)
R_FLAT = 1 << 0
R_CLIP = 1 << 1
R_AMP = 1 << 2
R_NOQRS = 1 << 3       # spectral/statistical evidence of no ECG
R_UNCONFIRMED = 1 << 4
R_RR = 1 << 5
R_HF_NOISE = 1 << 6
R_BASELINE = 1 << 7
R_MORPH = 1 << 8
R_LOWAMP_QRS = 1 << 9

REASONS = {R_FLAT: "flat", R_CLIP: "clipping", R_AMP: "amplitude", R_NOQRS: "no_qrs_spectrum",
           R_UNCONFIRMED: "detectors_disagree", R_RR: "rr_implausible", R_HF_NOISE: "hf_noise",
           R_BASELINE: "baseline_wander", R_MORPH: "morphology_inconsistent", R_LOWAMP_QRS: "low_qrs_snr"}


def window_features(x_bp: np.ndarray, x_raw: np.ndarray, adc_clip_frac: np.ndarray,
                    fs: float, win_s: float) -> dict[str, np.ndarray]:
    """Compute gates and SQIs for consecutive non-overlapping windows.

    x_bp: 0.5-40 Hz band-passed signal (mV); x_raw: DC-removed decimated signal (mV);
    adc_clip_frac: per-window fraction of samples at the ADC rails (from original rate).
    """
    w = int(round(win_s * fs))
    n = len(x_bp) // w
    xb = x_bp[: n * w].reshape(n, w)
    xr = x_raw[: n * w].reshape(n, w)

    std = xb.std(axis=1)
    k1, k2 = int(0.005 * (w - 1)), int(0.995 * (w - 1))
    part = np.partition(xb, [k1, k2], axis=1)          # robust peak-to-peak, faster than percentile
    ptp = part[:, k2] - part[:, k1]
    flat_frac = (np.abs(np.diff(xb, axis=1)) < 1e-4).mean(axis=1)

    win = np.hanning(w).astype(np.float32)
    spec = np.abs(np.fft.rfft((xr - xr.mean(axis=1, keepdims=True)) * win, axis=1)) ** 2
    f = np.fft.rfftfreq(w, 1 / fs)

    cs = np.concatenate([np.zeros((n, 1), spec.dtype), np.cumsum(spec, axis=1)], axis=1)

    def band(lo, hi):  # band power via cumulative sum: no per-band copies
        i0, i1 = np.searchsorted(f, lo), np.searchsorted(f, hi)
        return cs[:, i1] - cs[:, i0] + 1e-12

    total = band(0, fs / 2)
    p_qrs = band(5, 15) / band(5, 40)
    bas = 1.0 - band(0, 1) / band(0, 40)
    hf = band(40, fs / 2) / total
    ps = spec[:, np.searchsorted(f, 0.5): np.searchsorted(f, 40)]
    ps = ps / (ps.sum(axis=1, keepdims=True) + 1e-12)
    sent = -(ps * np.log(ps + 1e-12)).sum(axis=1) / np.log(ps.shape[1])
    xc = xb - xb.mean(axis=1, keepdims=True)
    xc2 = xc * xc                                   # explicit products: float32 ** n is slow
    m2 = xc2.mean(axis=1) + 1e-12
    kurt = (xc2 * xc2).mean(axis=1) / m2 ** 2
    skew = (xc2 * xc).mean(axis=1) / m2 ** 1.5

    reason = np.zeros(n, dtype=np.uint16)
    reason[(flat_frac > 0.5) | (std < 0.01)] |= R_FLAT
    reason[adc_clip_frac[:n] > 0.02] |= R_CLIP
    reason[(ptp < 0.1) | (ptp > 10.0)] |= R_AMP
    reason[(kurt < 2.0) & (sent > 0.9)] |= R_NOQRS
    return dict(w_std=std, w_ptp=ptp, w_flat=flat_frac, w_pqrs=p_qrs, w_bas=bas, w_hf=hf,
                w_sent=sent, w_kurt=kurt, w_skew=skew, w_reason=reason)

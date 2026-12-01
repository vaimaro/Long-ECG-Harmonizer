"""Vendored from ecgquality_v1 (KTU); detector A extended with T-wave discrimination (0.5).

Two fast R-peak detectors with different principles, plus beat matching.

Detector A: Pan-Tompkins-type (band-pass, derivative, squaring, moving-window
integration, adaptive thresholds with search-back).
Detector A (alternative): XQRS of the WFDB package (Config.detector_a = "xqrs").
Detector B: Elgendi's two-moving-average block detector.
Both run on the continuous (decimated) chunk; sequential logic is Numba-compiled.
"""
from __future__ import annotations

import numpy as np
from numba import njit
from scipy.ndimage import maximum_filter1d, uniform_filter1d
from scipy.signal import butter, sosfiltfilt

_SOS_CACHE: dict = {}


def _sos(order, wn, btype, fs):
    key = (order, tuple(np.atleast_1d(wn)), btype, fs)
    if key not in _SOS_CACHE:
        _SOS_CACHE[key] = butter(order, wn, btype=btype, fs=fs, output="sos")
    return _SOS_CACHE[key]


# ----------------------------------------------------------------- detector A
@njit(cache=True)
def _pt_threshold(f, cand, fs, slope, tw_win, tw_ratio):
    """Adaptive-threshold peak selection on MWI candidates (Pan-Tompkins logic)."""
    n_c = cand.shape[0]
    out = np.empty(n_c, dtype=np.int64)
    n_out = 0
    refr = int(0.25 * fs)
    # robust initialisation: median of 1-s maxima over the first 10 s (a start-up
    # transient must not freeze the threshold at a very high level)
    sec = int(fs)
    nsec = max(1, min(10, f.shape[0] // sec))
    mx = np.empty(nsec)
    mn = 0.0
    for s_ in range(nsec):
        m = 0.0
        for i in range(s_ * sec, min((s_ + 1) * sec, f.shape[0])):
            if f[i] > m:
                m = f[i]
            mn += f[i]
        mx[s_] = m
    spk = 0.5 * np.median(mx)
    npk = 0.5 * mn / (nsec * sec)
    rr_avg = 0.8 * fs
    last = -10 * refr
    last_cand = 0  # index into cand of last accepted
    last_slope = 0.0
    for k in range(n_c):
        i = cand[k]
        v = f[i]
        # T-wave discrimination (Pan & Tompkins 1985): a candidate within tw_win of the previous
        # QRS whose maximal slope is below tw_ratio x that of the previous QRS is a T wave
        if n_out > 0 and i - last < tw_win and slope[k] < tw_ratio * last_slope:
            npk = 0.125 * v + 0.875 * npk
            continue
        if i - last > 2.5 * fs:
            spk *= 0.98          # long pause without beats: relax the threshold gradually
        thr = npk + 0.25 * (spk - npk)
        if v > thr:
            if i - last < refr:
                if n_out > 0 and v > f[out[n_out - 1]]:
                    out[n_out - 1] = i
                    last = i
                    last_slope = slope[k]
                continue
            # search-back for a missed beat before accepting this one
            if n_out > 0 and (i - last) > 1.66 * rr_avg:
                best = -1
                bv = 0.5 * thr
                for j in range(last_cand + 1, k):
                    c = cand[j]
                    if c - last > refr and i - c > refr and f[c] > bv:
                        bv = f[c]
                        best = c
                if best >= 0:
                    for jj in range(last_cand + 1, k):
                        if cand[jj] == best:
                            last_slope = slope[jj]
                    out[n_out] = best
                    n_out += 1
                    spk = 0.25 * f[best] + 0.75 * spk
                    last = best
            if n_out > 0:
                rr = i - last
                if 0.3 * fs < rr < 2.5 * fs:
                    rr_avg = 0.875 * rr_avg + 0.125 * rr
            out[n_out] = i
            n_out += 1
            spk = 0.125 * v + 0.875 * spk
            last = i
            last_cand = k
            last_slope = slope[k]
        else:
            npk = 0.125 * v + 0.875 * npk
    return out[:n_out]


# T-wave discrimination (added in Long ECG Harmonizer 0.5, Nov 2026): a candidate closer than TW_WIN_S
# (on the MWI-peak scale) to the previous beat is a T wave if its maximal |slope| of the 0.5-40 Hz
# signal (+-75 ms) is below TW_RATIO x that of the previous beat (Pan & Tompkins, 1985).
TW_WIN_S, TW_RATIO = 0.45, 0.5


def detect_pan_tompkins(x_bp: np.ndarray, fs: float, tw: bool = True) -> np.ndarray:
    y = sosfiltfilt(_sos(2, [5, 15], "band", fs), x_bp)
    d = np.gradient(y)
    f = uniform_filter1d(d * d, size=max(int(0.15 * fs), 1)).astype(np.float64)
    cand = np.flatnonzero((f[1:-1] > f[:-2]) & (f[1:-1] >= f[2:])) + 1
    # maximal |slope| of the 5-15 Hz signal around each MWI peak
    w = max(int(0.15 * fs), 1)
    ds = np.abs(np.gradient(x_bp))
    smax = maximum_filter1d(ds, size=w)    # max |slope| within +-75 ms (MWI is centred)
    slope = smax[cand].astype(np.float64)
    peaks = _pt_threshold(f, cand.astype(np.int64), fs, slope, int(TW_WIN_S * fs) if tw else 0, TW_RATIO)
    # MWI peaks lag the R wave: refine on the band-passed signal
    return refine_r(x_bp, peaks, fs, before=0.20, after=0.05)


# ----------------------------------------------------------------- detector A, alternative: XQRS
def detect_xqrs(x_bp: np.ndarray, fs: float) -> np.ndarray:
    """XQRS detector of the WFDB Python package (wfdb.processing.XQRS, default settings).

    XQRS band-passes the signal (5-20 Hz), integrates it with a Ricker wavelet and applies
    adaptive thresholds with T-wave rejection and search-back. Its detections are moved to
    the R peak in the same way as those of the Pan-Tompkins-type detector.
    """
    from wfdb.processing import XQRS
    if len(x_bp) < 10 * fs:
        return np.zeros(0, dtype=np.int64)
    xq = XQRS(sig=np.asarray(x_bp, dtype=np.float64), fs=fs)
    xq.detect(verbose=False)
    peaks = np.asarray(xq.qrs_inds, dtype=np.int64)
    if len(peaks) == 0:
        return peaks
    return refine_r(x_bp, peaks, fs, before=XQRS_REFINE[0], after=XQRS_REFINE[1])


XQRS_REFINE = (0.05, 0.05)   # s before / after the XQRS index searched for the R peak


# ----------------------------------------------------------------- detector B
@njit(cache=True)
def _blocks_argmax(absx, on, off, min_w):
    out = np.empty(on.shape[0], dtype=np.int64)
    n = 0
    for k in range(on.shape[0]):
        a, b = on[k], off[k]
        if b - a < min_w:
            continue
        best = a
        for i in range(a, b):
            if absx[i] > absx[best]:
                best = i
        out[n] = best
        n += 1
    return out[:n]


def detect_elgendi(x_bp: np.ndarray, fs: float) -> np.ndarray:
    y = sosfiltfilt(_sos(3, [8, 20], "band", fs), x_bp)
    y2 = y * y
    ma_qrs = uniform_filter1d(y2, max(int(0.097 * fs), 1))
    ma_beat = uniform_filter1d(y2, max(int(0.611 * fs), 1))
    blocks = ma_qrs > (ma_beat + 0.08 * y2.mean())
    d = np.diff(blocks.astype(np.int8))
    on = np.flatnonzero(d == 1) + 1
    off = np.flatnonzero(d == -1) + 1
    if blocks[0]:
        on = np.r_[0, on]
    if blocks[-1]:
        off = np.r_[off, len(blocks)]
    peaks = _blocks_argmax(np.abs(y), on.astype(np.int64), off.astype(np.int64), int(0.08 * fs))
    peaks = _enforce_refractory(peaks, np.abs(x_bp), int(0.25 * fs))
    return refine_r(x_bp, peaks, fs, before=0.05, after=0.05)


# ----------------------------------------------------------------- helpers
@njit(cache=True)
def _enforce_refractory(peaks, amp, refr):
    out = np.empty(peaks.shape[0], dtype=np.int64)
    n = 0
    for p in peaks:
        if n > 0 and p - out[n - 1] < refr:
            if amp[p] > amp[out[n - 1]]:
                out[n - 1] = p
        else:
            out[n] = p
            n += 1
    return out[:n]


def refine_r(x: np.ndarray, peaks: np.ndarray, fs: float, before: float, after: float) -> np.ndarray:
    """Move each detection to the largest |deviation from local median| nearby (vectorised)."""
    if len(peaks) == 0:
        return peaks
    lo, hi = int(before * fs), int(after * fs)
    idx = peaks[:, None] + np.arange(-lo, hi + 1)[None, :]
    idx = np.clip(idx, 0, len(x) - 1)
    seg = x[idx]
    seg = seg - np.median(seg, axis=1, keepdims=True)
    r = idx[np.arange(len(peaks)), np.argmax(np.abs(seg), axis=1)]
    return _enforce_refractory(np.unique(r), np.abs(x), int(0.25 * fs))


def match_beats(a: np.ndarray, b: np.ndarray, tol: int) -> np.ndarray:
    """Boolean mask over `a`: True where a beat in `b` lies within ±tol samples."""
    if len(b) == 0:
        return np.zeros(len(a), dtype=bool)
    if len(b) == 1:
        return np.abs(a - b[0]) <= tol
    j = np.clip(np.searchsorted(b, a), 1, len(b) - 1)
    d = np.minimum(np.abs(b[j] - a), np.abs(b[j - 1] - a))
    return d <= tol

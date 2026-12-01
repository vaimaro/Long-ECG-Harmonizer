"""Beat-level SQIs computed on a (beats x samples) matrix, plus online morphology clustering.

Ectopic beats are protected by comparing each beat with the template of its own
morphology cluster rather than with the dominant beat only.
"""
from __future__ import annotations

import numpy as np
from numba import njit


def beat_matrix(x: np.ndarray, r: np.ndarray, pre: int, post: int) -> np.ndarray:
    idx = r[:, None] + np.arange(-pre, post)[None, :]
    return x[np.clip(idx, 0, len(x) - 1)]


def _zrows(m: np.ndarray) -> np.ndarray:
    m = m - m.mean(axis=1, keepdims=True)
    return m / (np.sqrt((m * m).sum(axis=1, keepdims=True)) + 1e-9)


@njit(cache=True)
def cluster_beats(qrs_z, full, eligible, max_clusters, thr, alpha,
                  tmpl_q, tmpl_f, counts, n_clusters):
    """Online clustering of z-normalised QRS segments.

    State (tmpl_q, tmpl_f, counts, n_clusters) is passed in and returned so that
    clustering continues across chunks. Returns cluster id, correlation with own QRS
    template, correlation with own full-beat template, and the updated state.
    """
    n, lq = qrs_z.shape
    lf = full.shape[1]
    cid = np.full(n, -1, dtype=np.int64)
    cq = np.zeros(n)
    cf = np.zeros(n)
    for i in range(n):
        best = -1
        bc = -2.0
        for k in range(n_clusters):
            c = 0.0
            for j in range(lq):
                c += qrs_z[i, j] * tmpl_q[k, j]
            if c > bc:
                bc = c
                best = k
        # correlation of full beat with that cluster's full template
        if best >= 0:
            mx = 0.0
            mt = 0.0
            for j in range(lf):
                mx += full[i, j]
                mt += tmpl_f[best, j]
            mx /= lf
            mt /= lf
            sxy = 0.0
            sxx = 0.0
            syy = 0.0
            for j in range(lf):
                a = full[i, j] - mx
                b = tmpl_f[best, j] - mt
                sxy += a * b
                sxx += a * a
                syy += b * b
            cf[i] = sxy / (np.sqrt(sxx * syy) + 1e-12)
        cq[i] = bc
        if not eligible[i]:
            cid[i] = best if bc >= thr else -1
            continue
        if best >= 0 and bc >= thr:
            cid[i] = best
            a = alpha if counts[best] > 20 else 1.0 / (counts[best] + 1)
            for j in range(lq):
                tmpl_q[best, j] = (1 - a) * tmpl_q[best, j] + a * qrs_z[i, j]
            # re-normalise QRS template
            m = 0.0
            for j in range(lq):
                m += tmpl_q[best, j]
            m /= lq
            s = 0.0
            for j in range(lq):
                tmpl_q[best, j] -= m
                s += tmpl_q[best, j] ** 2
            s = np.sqrt(s) + 1e-12
            for j in range(lq):
                tmpl_q[best, j] /= s
            for j in range(lf):
                tmpl_f[best, j] = (1 - a) * tmpl_f[best, j] + a * full[i, j]
            counts[best] += 1
        else:
            if n_clusters < max_clusters:
                k = n_clusters
                n_clusters += 1
            else:  # replace the least populated cluster
                k = 0
                for kk in range(max_clusters):
                    if counts[kk] < counts[k]:
                        k = kk
            for j in range(lq):
                tmpl_q[k, j] = qrs_z[i, j]
            for j in range(lf):
                tmpl_f[k, j] = full[i, j]
            counts[k] = 1
            cid[i] = k
            cq[i] = 1.0
            cf[i] = np.nan  # no reference yet
    return cid, cq, cf, n_clusters


class Clusterer:
    def __init__(self, lq: int, lf: int, max_clusters: int = 8, thr: float = 0.90, alpha: float = 0.05):
        self.tq = np.zeros((max_clusters, lq))
        self.tf = np.zeros((max_clusters, lf))
        self.counts = np.zeros(max_clusters, dtype=np.int64)
        self.n = 0
        self.max_clusters, self.thr, self.alpha = max_clusters, thr, alpha

    def run(self, qrs_z, full, eligible):
        cid, cq, cf, self.n = cluster_beats(qrs_z.astype(np.float64), full.astype(np.float64),
                                            eligible, self.max_clusters, self.thr, self.alpha,
                                            self.tq, self.tf, self.counts, self.n)
        size = np.where(cid >= 0, self.counts[np.clip(cid, 0, None)], 0)
        return cid, cq, cf, size


def beat_features(x_bp, x_hp, x_lf, r, fs, clusterer: Clusterer, confirmed) -> dict[str, np.ndarray]:
    """Vectorised beat-level SQIs for beats at sample positions r (decimated rate)."""
    pre, post = int(0.25 * fs), int(0.45 * fs)
    q = int(0.06 * fs)
    B = beat_matrix(x_bp, r, pre, post)
    H = beat_matrix(x_hp, r, pre, post)
    L = beat_matrix(x_lf, r, pre, post)
    qrs = B[:, pre - q: pre + q + 1]
    qrs_amp = qrs.max(axis=1) - qrs.min(axis=1) + 1e-6

    mask = np.ones(pre + post, dtype=bool)
    mask[pre - q: pre + q + 1] = False
    hf_noise = np.sqrt((H[:, mask] ** 2).mean(axis=1)) / qrs_amp
    lf_drift = (L.max(axis=1) - L.min(axis=1)) / qrs_amp
    pr = B[:, : int(0.1 * fs)]                       # -250..-150 ms (before P peak region)
    iso_std = pr.std(axis=1) / qrs_amp
    # QRS SNR relative to everything outside QRS
    out_rms = np.sqrt(((B[:, mask] - np.median(B[:, mask], axis=1, keepdims=True)) ** 2).mean(axis=1))
    qrs_snr = qrs_amp / (out_rms + 1e-6)

    r_sign = np.sign(B[:, pre] - np.median(B, axis=1))
    qz = _zrows(beat_matrix(x_bp, r, int(0.10 * fs), int(0.15 * fs)))
    cid, cq, cf, size = clusterer.run(qz, B, confirmed)
    return dict(qrs_amp=qrs_amp, hf_noise=hf_noise, lf_drift=lf_drift, iso_std=iso_std,
                qrs_snr=qrs_snr, r_sign=r_sign, cluster=cid, corr_qrs=cq, corr_full=cf, cluster_size=size)


def rr_features(r_s: np.ndarray) -> dict[str, np.ndarray]:
    """RR context for a beat sequence given R times in seconds."""
    n = len(r_s)
    if n < 3:
        nan = np.full(n, np.nan)
        return dict(rr_prev=nan, rr_next=nan.copy(), rr_ratio=nan.copy())
    rr = np.diff(r_s)
    rr_prev = np.r_[np.nan, rr]
    rr_next = np.r_[rr, np.nan]
    pad = 10
    rp = np.pad(rr, pad, mode="edge")
    med = np.median(np.lib.stride_tricks.sliding_window_view(rp, 2 * pad + 1), axis=1)
    med_prev = np.r_[med[:1], med]
    return dict(rr_prev=rr_prev, rr_next=rr_next, rr_ratio=rr_prev / med_prev)


def local_mean(v: np.ndarray, half: int) -> np.ndarray:
    if len(v) == 0:
        return np.zeros(0)
    k = 2 * half + 1
    c = np.cumsum(np.r_[0.0, np.pad(v.astype(float), half, mode="edge")])
    return (c[k:] - c[:-k]) / k


def local_context(beats) -> dict[str, np.ndarray]:
    """Neighbourhood features over +-5 beats: morphology/polarity consistency, RR irregularity."""
    sign = beats.r_sign.to_numpy()
    dom = np.sign(local_mean(sign, 10))
    dom[dom == 0] = 1
    sign_incons = local_mean((sign != dom).astype(float), 5)
    small = local_mean((beats.cluster_size.to_numpy() <= 3).astype(float), 5)
    rrp = beats.rr_prev.to_numpy()
    fill = np.nanmedian(rrp) if np.isfinite(rrp).any() else 1.0
    rr = np.nan_to_num(rrp, nan=fill)
    m = local_mean(rr, 5)
    sd = np.sqrt(np.maximum(local_mean(rr * rr, 5) - m * m, 0))
    return dict(sign_incons=sign_incons, small_cluster_frac=small, rr_cv=sd / (m + 1e-9))

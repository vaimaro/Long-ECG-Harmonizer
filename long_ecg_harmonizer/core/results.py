"""Quantities derived from the per-beat labels: quality segments, per-second labels,
RR events, episodes and summary statistics. All vectorised (100 000 beats in milliseconds)."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.ndimage import median_filter

from ..export.schema import R_NO_BEATS

MAX_GAP_S = 2.0


@dataclass
class Segments:
    start: np.ndarray
    end: np.ndarray
    cls: np.ndarray
    reason: np.ndarray

    def __len__(self):
        return len(self.start)


@dataclass
class RREvents:
    rr: np.ndarray            # RR interval ending at beat i (nan for the first beat)
    abnormal: np.ndarray      # bool per beat: deviation > 20 % from local median or implausible
    pause: np.ndarray         # bool per beat: RR > 2 s


@dataclass
class Summary:
    duration_s: float
    n_beats: int
    seconds: dict             # class -> seconds
    longest_bad_s: float
    longest_bad_start_s: float
    usable_h: dict            # purpose -> hours
    n_bad_episodes: int
    mean_hr: float


@dataclass
class Results:
    segments: Segments
    per_second: np.ndarray
    rr: RREvents
    summary: Summary
    extra: dict = field(default_factory=dict)


def beat_segments(t: np.ndarray, lab: np.ndarray, reason: np.ndarray, duration_s: float) -> Segments:
    """Each beat owns the interval between the midpoints to its neighbours; intervals without
    beats longer than MAX_GAP_S are Bad ("no beats"). Consecutive equal classes are merged."""
    n = len(t)
    if n == 0:
        return Segments(np.array([0.0]), np.array([duration_s]), np.array([3], np.uint8), np.array([R_NO_BEATS], np.uint16))
    gaps = np.diff(t)
    mid = (t[:-1] + t[1:]) / 2
    left = np.r_[max(0.0, t[0] - 0.5 * MAX_GAP_S) if t[0] > MAX_GAP_S else 0.0, mid]
    right = np.r_[mid, min(duration_s, t[-1] + 0.5 * MAX_GAP_S) if duration_s - t[-1] > MAX_GAP_S else duration_s]
    big = np.flatnonzero(gaps > MAX_GAP_S)
    left[big + 1] = t[big + 1]
    right[big] = t[big]
    st = [left]; en = [right]; cl = [lab.astype(np.uint8)]; rs = [reason.astype(np.uint16)]
    gs, ge = t[big], t[big + 1]
    if t[0] > MAX_GAP_S:
        gs, ge = np.r_[0.0, gs], np.r_[left[0], ge]
    if duration_s - t[-1] > MAX_GAP_S:
        gs, ge = np.r_[gs, right[-1]], np.r_[ge, duration_s]
    st.append(gs); en.append(ge); cl.append(np.full(len(gs), 3, np.uint8)); rs.append(np.full(len(gs), R_NO_BEATS, np.uint16))
    s, e, c, r = (np.concatenate(v) for v in (st, en, cl, rs))
    o = np.argsort(s, kind="stable")
    s, e, c, r = s[o], e[o], c[o], r[o]
    # merge runs of equal class; reason = OR of members
    brk = np.r_[True, c[1:] != c[:-1]]
    idx = np.flatnonzero(brk)
    rr = np.bitwise_or.reduceat(r, idx) if len(r) else r
    ends = np.r_[idx[1:] - 1, len(c) - 1]
    return Segments(s[idx], e[ends], c[idx], rr.astype(np.uint16))


def per_second(t: np.ndarray, lab: np.ndarray, duration_s: float) -> np.ndarray:
    """Each second takes the worse label of the two beats around its centre; seconds in
    gaps > MAX_GAP_S (or before the first / after the last beat) are Bad (BUT QDB convention)."""
    n_sec = int(np.ceil(duration_s))
    out = np.full(n_sec, 3, dtype=np.uint8)
    if len(t) < 2:
        return out
    mid = np.arange(n_sec) + 0.5
    j = np.searchsorted(t, mid)
    ok = (j > 0) & (j < len(t))
    jj = j[ok]
    v = np.maximum(lab[jj], lab[jj - 1])
    v[(t[jj] - t[jj - 1]) > MAX_GAP_S] = 3
    out[ok] = v
    return out


def rr_events(t: np.ndarray) -> RREvents:
    rr = np.r_[np.nan, np.diff(t)]
    if len(t) < 3:
        return RREvents(rr, np.zeros(len(t), bool), np.zeros(len(t), bool))
    r = rr.copy()
    r[0] = r[1]
    med = median_filter(r, size=11, mode="nearest")
    dev = np.abs(r / med - 1) > 0.20
    implaus = (r < 0.25) | (r > 3.0)
    pause = r > MAX_GAP_S
    dev[0] = implaus[0] = pause[0] = False
    return RREvents(rr, dev | implaus, pause)


def summarise(t, lab, segs: Segments, ps: np.ndarray, flags: dict, duration_s: float) -> Summary:
    secs = {c: float((ps == c).sum()) for c in (1, 2, 3)}
    bad = segs.cls == 3
    dur = (segs.end - segs.start)
    if bad.any():
        k = np.argmax(np.where(bad, dur, -1))
        lb, lbs = float(dur[k]), float(segs.start[k])
    else:
        lb, lbs = 0.0, 0.0
    rr_next = np.r_[np.diff(t), 0.0] if len(t) else np.zeros(0)
    rr_ok = rr_next <= MAX_GAP_S
    usable = {name: float((rr_next * (f.astype(bool) & rr_ok)).sum() / 3600) for name, f in flags.items()}
    rr = np.diff(t)
    rr = rr[(rr > 0.25) & (rr < 3.0)]
    hr = float(60 / np.median(rr)) if len(rr) else float("nan")
    return Summary(duration_s, int(len(t)), secs, lb, lbs, usable, int((bad & (dur >= 30)).sum()), hr)


def derive(beats, duration_s: float, label_col: str = "quality") -> Results:
    t = beats["r_time_s"].to_numpy()
    lab = beats[label_col].to_numpy().astype(np.uint8)
    reason = beats["reason_codes"].to_numpy().astype(np.uint16) if "reason_codes" in beats else np.zeros(len(t), np.uint16)
    segs = beat_segments(t, lab, reason, duration_s)
    ps = per_second(t, lab, duration_s)
    flags = {k: beats[k].to_numpy() for k in ("rr_only_ok", "classify_ok", "qtc_ok") if k in beats}
    return Results(segs, ps, rr_events(t), summarise(t, lab, segs, ps, flags, duration_s))


def episodes(segs: Segments, cls: int, min_s: float) -> np.ndarray:
    """Indices of segments of a class lasting at least min_s."""
    return np.flatnonzero((segs.cls == cls) & ((segs.end - segs.start) >= min_s))


def worst_per_bin(segs: Segments, edges: np.ndarray) -> np.ndarray:
    """Worst class of the segments overlapping each bin [edges[i], edges[i+1]); 0 outside data."""
    out = np.zeros(len(edges) - 1, np.uint8)
    for c in (1, 2, 3):
        m = segs.cls >= c
        if not m.any():
            continue
        s, e = segs.start[m], segs.end[m]
        cnt = np.searchsorted(s, edges[1:], side="left") - np.searchsorted(np.sort(e), edges[:-1], side="right")
        out[cnt > 0] = c
    return out


def coverage_per_bin(segs: Segments, edges: np.ndarray, cls: int) -> np.ndarray:
    """Fraction of each bin [edges[i], edges[i+1]) covered by segments of class cls."""
    m = segs.cls == cls
    if not m.any():
        return np.zeros(len(edges) - 1)
    s, e = segs.start[m], segs.end[m]
    L = e - s
    cum = np.r_[0.0, np.cumsum(L)]

    def F(t):
        j = np.searchsorted(s, t, side="right") - 1
        jj = np.clip(j, 0, len(s) - 1)
        part = np.clip(t - s[jj], 0, L[jj])
        return np.where(j < 0, 0.0, cum[jj] + part)

    w = np.diff(edges)
    return (F(edges[1:]) - F(edges[:-1])) / np.where(w > 0, w, 1)


def display_codes(segs: Segments, edges: np.ndarray, bad_frac: float = 0.02) -> np.ndarray:
    """Colour code per display bin: Bad if more than bad_frac of the bin is Bad, otherwise the
    dominant of Good/Medium; 0 where there is no data. Equals the exact label for short bins."""
    fg, fm, fb = (coverage_per_bin(segs, edges, c) for c in (1, 2, 3))
    out = np.where(fm > fg, 2, 1).astype(np.uint8)
    out[(fg + fm + fb) <= 1e-9] = 0
    out[fb > bad_frac] = 3
    return out

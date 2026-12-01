"""Multi-resolution min/max envelopes of the harmonized signal for fast display.

The view never draws more values than it has pixels: for long windows it reads the
coarsest level that still gives at least two values per pixel.
"""
from __future__ import annotations

import numpy as np

FACTORS = (16, 128, 1024, 8192)


class Pyramid:
    def __init__(self, levels: dict[int, tuple[np.ndarray, np.ndarray]], gain: float):
        self.levels = levels       # factor -> (min int16, max int16)
        self.gain = gain

    @classmethod
    def build(cls, data: np.ndarray, gain: float, block: int = 8192 * 512, progress=None) -> "Pyramid":
        n = data.shape[0]
        mins = {f: [] for f in FACTORS}
        maxs = {f: [] for f in FACTORS}
        for s in range(0, n, block):
            x = np.asarray(data[s: s + block])
            lo = hi = x
            prev = 1
            for f in FACTORS:
                k = f // prev
                m = (len(lo) // k) * k
                rem_lo, rem_hi = lo[m:], hi[m:]
                nlo = lo[:m].reshape(-1, k).min(axis=1)
                nhi = hi[:m].reshape(-1, k).max(axis=1)
                if len(rem_lo):                       # last partial bin (only at the end of the data)
                    nlo = np.r_[nlo, rem_lo.min()]
                    nhi = np.r_[nhi, rem_hi.max()]
                mins[f].append(nlo.astype(np.int16))
                maxs[f].append(nhi.astype(np.int16))
                lo, hi, prev = nlo, nhi, f
            if callable(progress):
                progress(min(1.0, (s + block) / n))
        return cls({f: (np.concatenate(mins[f]), np.concatenate(maxs[f])) for f in FACTORS}, gain)

    def envelope(self, start: int, stop: int, max_points: int):
        """Return (sample positions, values in mV) of an interleaved min/max polyline for
        samples [start, stop), or None if raw samples should be drawn instead."""
        n = stop - start
        if n <= 2 * max_points:
            return None
        f = None
        for cand in FACTORS:
            if n / cand >= max_points:     # still >= 1 bin per pixel (2 values per pixel)
                f = cand
        if f is None:
            f = FACTORS[0]
        lo, hi = self.levels[f]
        a, b = max(0, start // f), min(len(lo), stop // f + 1)
        if b <= a:
            return np.zeros(0), np.zeros(0)
        mn, mx = lo[a:b].astype(np.float32), hi[a:b].astype(np.float32)
        # merge further on the fly to ~max_points bins
        k = max(1, (b - a) // max_points)
        if k > 1:
            m = ((b - a) // k) * k
            mn = mn[:m].reshape(-1, k).min(axis=1)
            mx = mx[:m].reshape(-1, k).max(axis=1)
        pos = (a + np.arange(len(mn)) * k) * f + f * k / 2
        x = np.repeat(pos, 2)
        y = np.empty(2 * len(mn), np.float32)
        y[0::2], y[1::2] = mn, mx
        return x, y / self.gain

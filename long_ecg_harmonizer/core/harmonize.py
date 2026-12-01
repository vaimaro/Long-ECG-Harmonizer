"""Harmonization of the selected lead to a common sampling rate (500 Hz), streamed in blocks
into a disk-backed int16 array, so that multi-day recordings do not have to fit in memory.

Samples at the converter limits of the source are stored as +/- CLIP_VALUE so that the
quality algorithm still detects amplifier clipping after resampling.
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from fractions import Fraction

import numpy as np
from scipy.signal import resample_poly

from ..ecgquality.io import Record
from ..export.schema import CLIP_VALUE, HARMONIZED_FS, SIGNAL_GAIN
from ..io.base import Reader


class Cancelled(Exception):
    pass


@dataclass
class HarmonizedSignal:
    data: np.ndarray            # int16 array (np.memmap or in-memory) at fs
    fs: float
    gain: float                 # adu per mV
    lead_name: str
    source_fs: float
    up: int
    down: int
    tmp_path: str | None = None

    @property
    def n_samples(self) -> int:
        return int(self.data.shape[0])

    @property
    def duration_s(self) -> float:
        return self.n_samples / self.fs

    def mv(self, start: int, stop: int) -> np.ndarray:
        start, stop = max(0, start), min(self.n_samples, stop)
        return np.asarray(self.data[start:stop], dtype=np.float32) / self.gain

    def record(self, name: str = "harmonized") -> Record:
        return Record(name, self.fs, self.n_samples, self.data, self.gain, 0.0, "mV")

    def release(self) -> None:
        if self.tmp_path:
            try:
                del self.data
                os.remove(self.tmp_path)
            except Exception:
                pass
            self.tmp_path = None


def ratio(fs_in: float, fs_out: float) -> tuple[int, int]:
    f = Fraction(fs_out / fs_in).limit_denominator(5000)
    return f.numerator, f.denominator


def harmonize(reader: Reader, lead: int, fs_out: float = HARMONIZED_FS, block_s: float = 600.0,
              progress=None, cancel=None, tmp_dir: str | None = None) -> HarmonizedSignal:
    info = reader.info.leads[lead]
    fs_in, n_in = info.fs, info.n_samples
    up, down = ratio(fs_in, fs_out)
    n_out = int(np.ceil(n_in * up / down))
    fd, tmp = tempfile.mkstemp(prefix="leh_", suffix=".i16", dir=tmp_dir)
    os.close(fd)
    out = np.memmap(tmp, dtype=np.int16, mode="w+", shape=(max(n_out, 1),))

    block = max(down, int(block_s * fs_in) // down * down)
    pad = 0 if (up == 1 and down == 1) else max(down, int(2 * fs_in) // down * down)
    offset = None
    for s in range(0, n_in, block):
        if cancel is not None and cancel():
            out.flush()
            del out
            os.remove(tmp)
            raise Cancelled()
        e = min(n_in, s + block)
        a, b = max(0, s - pad), min(n_in, e + pad)
        x, clip = reader.read(lead, a, b)
        x = x.astype(np.float64)
        if offset is None:
            offset = float(np.median(x[: int(10 * fs_in)])) if len(x) else 0.0
        o0 = s * up // down
        o1 = min(n_out, int(np.ceil(e * up / down)))
        if up == 1 and down == 1:
            y = x[s - a: e - a]
            c = clip[s - a: e - a]
        else:
            y_all = resample_poly(x - offset, up, down) + offset
            off = (s - a) * up // down
            y = y_all[off: off + (o1 - o0)]
            c = np.zeros(len(y), bool)
            idx = np.flatnonzero(clip[s - a: e - a])
            if len(idx):
                j = ((idx + s) * up // down) - o0
                c[np.clip(j, 0, len(c) - 1)] = True
        q = np.clip(np.round(y * SIGNAL_GAIN), -CLIP_VALUE + 1, CLIP_VALUE - 1).astype(np.int16)
        if c.any():
            q[c] = np.where(y[c] >= 0, CLIP_VALUE, -CLIP_VALUE)
        out[o0: o0 + len(q)] = q
        if callable(progress):
            progress(e / n_in)
    out.flush()
    return HarmonizedSignal(out, fs_out, SIGNAL_GAIN, info.name, fs_in, up, down, tmp)


def from_leh_dataset(ds, lead_name: str, source_fs: float) -> HarmonizedSignal:
    """Wrap the int16 signal of an LEH-1.0 file (already harmonized) without copying to RAM."""
    fd, tmp = tempfile.mkstemp(prefix="leh_", suffix=".i16")
    os.close(fd)
    n = ds.shape[0]
    out = np.memmap(tmp, dtype=np.int16, mode="w+", shape=(max(n, 1),))
    step = 500 * 3600
    for s in range(0, n, step):
        out[s: s + step] = ds[s: s + step]
    out.flush()
    return HarmonizedSignal(out, float(ds.attrs["fs"]), float(ds.attrs["gain"]), lead_name, source_fs, 1, 1, tmp)

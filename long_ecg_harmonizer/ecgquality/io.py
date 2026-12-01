"""Reading WFDB-format ECG (format 16) and BUT QDB quality annotations."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass
class Record:
    name: str
    fs: float
    n_samples: int
    adc: np.ndarray        # memory-mapped int16 samples (n_samples,) - single lead
    gain: float            # ADC units per physical unit
    baseline: float
    units: str

    def to_mv(self, a: np.ndarray) -> np.ndarray:
        """Convert ADC values to millivolts (float32)."""
        x = (a.astype(np.float32) - self.baseline) / self.gain
        if self.units.lower() == "uv":
            x /= 1000.0
        return x


def read_wfdb(hea_path: str | Path, lead: int = 0) -> Record:
    """Minimal WFDB header parser for single-file format-16 records (as in BUT QDB).

    The .dat file is memory-mapped, so 24-h recordings are not loaded into RAM.
    """
    hea_path = Path(hea_path)
    lines = [l.strip() for l in hea_path.read_text().splitlines() if l.strip() and not l.startswith("#")]
    name, nsig, fs, nsamp = lines[0].split()[:4]
    nsig, fs, nsamp = int(nsig), float(fs.split("/")[0]), int(nsamp)
    sig = lines[1 + lead].split()
    fname, fmt, gain_field = sig[0], sig[1], sig[2]
    if fmt != "16":
        raise NotImplementedError(f"Only WFDB format 16 is supported, got {fmt}")
    units = "mV"
    if "/" in gain_field:
        gain_field, units = gain_field.split("/")
    baseline = 0.0
    if "(" in gain_field:
        g, b = gain_field.split("(")
        gain, baseline = float(g), float(b.rstrip(")"))
    else:
        gain = float(gain_field)
    data = np.memmap(hea_path.with_name(fname), dtype="<i2", mode="r")
    data = data.reshape(-1, nsig)[:, lead]
    return Record(name, fs, nsamp, data, gain, baseline, units)


def read_butqdb_annotations(csv_path: str | Path) -> list[np.ndarray]:
    """Read a BUT QDB *_ANN.csv file.

    The file holds four column groups (start, end, class), sample indices 1-based and
    inclusive. Returns a list of four (n, 3) int arrays, one per column group.
    In BUT QDB the first three groups are individual annotators and the fourth is
    treated here as the consensus/reference annotation.
    """
    groups: list[list[tuple[int, int, int]]] = [[], [], [], []]
    for line in Path(csv_path).read_text().splitlines():
        parts = [p.strip().lstrip("#").replace("ECG", "") for p in line.split(",")]
        for g in range(4):
            v = parts[3 * g: 3 * g + 3]
            if len(v) == 3 and all(v):
                groups[g].append(tuple(int(float(x)) for x in v))
    return [np.asarray(g, dtype=np.int64) for g in groups]


def labels_at(samples: np.ndarray, segs: np.ndarray) -> np.ndarray:
    """Reference class (1/2/3) at 0-based sample positions; 0 where not annotated."""
    starts = segs[:, 0] - 1
    ends = segs[:, 1] - 1
    idx = np.searchsorted(starts, samples, side="right") - 1
    out = np.zeros(len(samples), dtype=np.int8)
    ok = (idx >= 0) & (samples <= ends[np.clip(idx, 0, None)])
    out[ok] = segs[idx[ok], 2]
    return out


def save_table(df, path, float_format: str = "%.5g") -> None:
    """Write a CSV(.gz) table; time columns keep millisecond precision (the generic
    float format would round e.g. 139140.123 s to 1.3914e+05)."""
    out = df.copy()
    for c in ("r_time_s", "t_start_s"):
        if c in out:
            out[c] = out[c].map("{:.3f}".format)
    out.to_csv(path, index=False, float_format=float_format)

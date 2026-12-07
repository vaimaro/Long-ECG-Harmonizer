"""Shared constants and helpers of the browser front end (no Qt imports)."""
from __future__ import annotations

import calendar
import json
import math
import os
import threading
import traceback
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from scipy.signal import butter, iirnotch, sosfiltfilt, tf2sos

from ..export.schema import REASON_BITS

RESOURCES = Path(__file__).resolve().parent.parent / "resources"

# Same palette as gui/style.py (not imported: that module needs Qt).
GOOD, MEDIUM, BAD, NONE = "#2f9e5b", "#e3a52b", "#d64545", "#c8ced8"
COLORS = {0: NONE, 1: GOOD, 2: MEDIUM, 3: BAD}
NAMES = {0: "–", 1: "Good", 2: "Medium", 3: "Bad"}
TEAL, TEAL_LIGHT, TEAL_DARK, MUTED = "#2d7a80", "#3ba0a8", "#1d383b", "#55777b"
BORDER, DISABLED = "#c8dde0", "#b8c2c4"

# Same slider grids and rendering limits as the desktop application.
GRID_H = [0.004, 0.006, 0.008, 0.010, 0.013, 0.016, 0.020, 0.025, 0.030]
GRID_C = [0.80, 0.85, 0.88, 0.90, 0.93, 0.95, 0.97]
GRID_B = [0.05, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50, 0.60]
WINDOWS = [("10 s", 10), ("20 s", 20), ("1 min", 60), ("5 min", 300), ("1 h", 3600), ("1 day", 86400), ("Full", None)]
EPISODE_FILTERS = [("Bad ≥ 10 s", 3, 10), ("Bad ≥ 30 s", 3, 30), ("Bad ≥ 5 min", 3, 300), ("Medium ≥ 1 min", 2, 60),
                   ("Medium ≥ 5 min", 2, 300), ("Pauses > 2 s (no beats)", 3, 2)]
RAW_LIMIT_S = 120.0
MARKER_LIMIT = 700
CHIP_LIMIT = 70
RR_POINTS_LIMIT = 4000
ENVELOPE_POINTS = 1600
SHADE_BINS = 800

EXTENSIONS = {".edf", ".bdf", ".rec", ".hea", ".h5", ".hdf5"}
SUPPORTED_TEXT = ".edf, .bdf, .rec, WFDB (.hea + .dat) or harmonized LEH-1.0 .h5"


# ---------------------------------------------------------------------- formatting
def fmt_hms(s: float) -> str:
    """h:mm:ss, as in the desktop application."""
    s = max(0, int(round(float(s))))
    h, r = divmod(s, 3600)
    m, sec = divmod(r, 60)
    return f"{h}:{m:02d}:{sec:02d}"


def fmt_dur(s: float) -> str:
    h, r = divmod(int(round(s)), 3600)
    m, sec = divmod(r, 60)
    return f"{h} h {m:02d} min" if h else f"{m} min {sec:02d} s"


def reasons_text(bits: int) -> str:
    names = [REASON_BITS[k].replace("_", " ") for k in sorted(REASON_BITS) if bits & (1 << k)]
    return ", ".join(names) if names else "–"


def clock(start: datetime | None, t: float, fmt: str = "%H:%M:%S") -> str:
    return (start + timedelta(seconds=float(t))).strftime(fmt) if start else fmt_hms(t)


def epoch_ms(dt: datetime | None):
    """Naive start time as milliseconds, read back in UTC by the tick formatter (no time-zone shift)."""
    if dt is None:
        return None
    return calendar.timegm(dt.timetuple()) * 1000 + dt.microsecond / 1000


# Same rules as the desktop TimeAxis: clock time if the start is known, otherwise elapsed time.
TIME_TICKS_JS = """
const sp = ticks.length > 1 ? Math.abs(ticks[1] - ticks[0]) : 1;
const p = (n) => String(n).padStart(2, '0');
if (start !== null) {
    const d = new Date(start + tick * 1000);
    let s;
    if (sp < 60) s = p(d.getUTCHours()) + ':' + p(d.getUTCMinutes()) + ':' + p(d.getUTCSeconds());
    else if (sp < 86400) s = p(d.getUTCHours()) + ':' + p(d.getUTCMinutes());
    else s = p(d.getUTCDate()) + '.' + p(d.getUTCMonth() + 1) + ' ' + p(d.getUTCHours()) + ':' + p(d.getUTCMinutes());
    if (sp < 1) s += '.' + (Math.round((((tick % 1) + 1) % 1) * 10) % 10);
    return s;
}
const v = Math.max(0, tick);
const h = Math.floor(v / 3600), m = Math.floor((v % 3600) / 60), sec = v % 60;
return sp < 1 ? h + ':' + p(m) + ':' + sec.toFixed(1).padStart(4, '0') : h + ':' + p(m) + ':' + p(Math.floor(sec));
"""


# ---------------------------------------------------------------------- signal display
_SOS: dict = {}


def display_filter(y: np.ndarray, fs: float, baseline: bool, notch: int) -> np.ndarray:
    """Display-only filters of the desktop ECG view: 0.5 Hz high-pass and mains notch."""
    y = y.astype(np.float64)
    if baseline:
        k = ("hp", fs)
        if k not in _SOS:
            _SOS[k] = butter(2, 0.5, "high", fs=fs, output="sos")
        y = sosfiltfilt(_SOS[k], y)
    if notch:
        k = ("notch", notch, fs)
        if k not in _SOS:
            _SOS[k] = tf2sos(*iirnotch(notch, 30, fs))
        y = sosfiltfilt(_SOS[k], y)
    return y.astype(np.float32)


def runs(codes: np.ndarray, edges: np.ndarray, skip=(0,)) -> dict:
    """Merge equal neighbouring bin codes into quads (left, right, color), leaving out `skip`."""
    if len(codes) == 0:
        return dict(left=[], right=[], color=[])
    brk = np.flatnonzero(np.r_[True, codes[1:] != codes[:-1]])
    ends = np.r_[brk[1:], len(codes)]
    keep = ~np.isin(codes[brk], skip)
    return dict(left=edges[brk][keep], right=edges[ends][keep],
                color=[COLORS[int(c)] for c in codes[brk][keep]])


# ---------------------------------------------------------------------- files and settings
def data_dir() -> Path:
    d = os.environ.get("LEH_DATA_DIR")
    if d:
        return Path(d)
    return Path("/data") if Path("/data").is_dir() else Path.cwd()


def find_recordings(root: Path, limit: int = 5000) -> list[dict]:
    """Recordings under root (WFDB records by their .hea file), newest first."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for f in filenames:
            p = Path(dirpath) / f
            if p.suffix.lower() in EXTENSIONS:
                try:
                    st = p.stat()
                except OSError:
                    continue
                size = st.st_size
                if p.suffix.lower() == ".hea":
                    dat = p.with_suffix(".dat")
                    size += dat.stat().st_size if dat.exists() else 0
                out.append(dict(file=str(p.relative_to(root)).replace("\\", "/"), size_mb=round(size / 1e6, 1),
                                modified=datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")))
                if len(out) >= limit:
                    break
    out.sort(key=lambda r: r["modified"], reverse=True)
    return out


def inside(root: Path, p: Path) -> bool:
    try:
        p.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


class Settings:
    """The desktop application's QSettings equivalent: recent files, kept in the config volume."""

    def __init__(self):
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        self.path = base / "KTU-BMII" / "LongECGHarmonizer-web.json"
        self._lock = threading.Lock()

    def load(self) -> dict:
        try:
            return json.loads(self.path.read_text())
        except Exception:  # noqa: BLE001
            return {}

    def recent(self) -> list[str]:
        return list(self.load().get("recent", []))[:10]

    def add_recent(self, rel: str) -> None:
        with self._lock:
            d = self.load()
            d["recent"] = [rel] + [x for x in d.get("recent", []) if x != rel][:9]
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(d, indent=1))
            except OSError:
                pass


SETTINGS = Settings()


# ---------------------------------------------------------------------- engine warm-up
WARM = threading.Event()


def warmup():
    """Compile the Numba kernels once (cached on disk afterwards) on a short synthetic signal."""
    try:
        from ..ecgquality.io import Record
        from ..ecgquality.pipeline import Config, run
        fs = 500.0
        t = np.arange(0, 120, 1 / fs)
        x = np.zeros_like(t)
        for r in np.arange(0.5, 120, 0.8):
            x += np.exp(-((t - r) / 0.012) ** 2)
        adc = (x * 500).astype(np.int16)
        run(Record("warmup", fs, len(adc), adc, 500.0, 0.0, "mV"), Config(adc_rail=32767))
    except Exception:  # noqa: BLE001 - only a speed-up
        traceback.print_exc()
    finally:
        WARM.set()


# ---------------------------------------------------------------------- about
def eu_flag_svg(height: int = 40) -> str:
    """EU emblem: 12 gold five-pointed stars in a circle on a blue field (3:2), as in the desktop About box."""
    h = float(height)
    w = 1.5 * h
    cx, cy, rc, rs = w / 2, h / 2, h / 3, h / 18
    stars = []
    for k in range(12):
        a = 2 * math.pi * k / 12
        sx, sy = cx + rc * math.sin(a), cy - rc * math.cos(a)
        pts = []
        for j in range(10):
            r = rs if j % 2 == 0 else rs * 0.382
            b = math.pi * j / 5
            pts.append(f"{sx + r * math.sin(b):.2f},{sy - r * math.cos(b):.2f}")
        stars.append(f"<polygon points='{' '.join(pts)}' fill='#FFCC00'/>")
    return (f"<svg xmlns='http://www.w3.org/2000/svg' width='{w:.0f}' height='{h:.0f}' viewBox='0 0 {w:.2f} {h:.2f}'>"
            f"<rect width='100%' height='100%' fill='#003399'/>{''.join(stars)}</svg>")

"""Linked plots: overview strip (whole recording), ECG trace, R-peak information subplot.

Rendering budget: never more values than pixels for long windows (min/max pyramid), raw
samples only for short windows, beat markers only when few beats are visible, quality
shading as one image strip rather than many rectangles.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui
from scipy.signal import butter, iirnotch, sosfiltfilt, tf2sos

from ..core.results import display_codes
from .style import ACCENT, BAD, COLORS, MUTED, TEAL_DARK, TEAL_LIGHT, TRACE, accent_rgba, rgba_table

RAW_LIMIT_S = 120.0       # draw raw samples up to this window length
MARKER_LIMIT = 700        # beat markers up to this number of visible beats
CHIP_LIMIT = 70           # G/M/B chips up to this number of visible beats
RR_POINTS_LIMIT = 4000    # RR scatter up to this number of beats, otherwise binned HR

pg.setConfigOptions(antialias=False, background="w", foreground=TEAL_DARK)


class TimeAxis(pg.AxisItem):
    """Seconds from recording start shown as clock time (if known) or elapsed time."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.start: datetime | None = None

    def tickStrings(self, values, scale, spacing):
        out = []
        for v in values:
            if self.start is not None:
                t = self.start + timedelta(seconds=float(v))
                fmt = "%H:%M:%S" if spacing < 60 else ("%H:%M" if spacing < 86400 else "%d.%m %H:%M")
                out.append(t.strftime(fmt) + (f".{int(round((v % 1) * 10))}" if spacing < 1 else ""))
            else:
                v = max(0.0, float(v))
                h, r = divmod(v, 3600)
                m, s = divmod(r, 60)
                out.append(f"{int(h)}:{int(m):02d}:{s:04.1f}" if spacing < 1 else f"{int(h)}:{int(m):02d}:{int(s):02d}")
        return out


def label_image(codes: np.ndarray, alpha: int) -> np.ndarray:
    lut = np.array(rgba_table(alpha), dtype=np.ubyte)
    return lut[codes][:, None, :]          # (width, 1, 4) -> drawn as a horizontal strip


class EcgView(pg.PlotWidget):
    hovered = QtCore.Signal(int)            # beat index under the mouse (-1 none)
    clicked_time = QtCore.Signal(float)

    def __init__(self, parent=None):
        self.axis = TimeAxis(orientation="bottom")
        super().__init__(parent, axisItems={"bottom": self.axis})
        self.setMouseEnabled(x=True, y=False)
        self.setMenuEnabled(False)
        self.hideButtons()
        self.showGrid(x=True, y=True, alpha=0.18)
        self.getAxis("left").setLabel("mV")
        self.getAxis("left").setWidth(48)
        vb = self.getViewBox()
        vb.setLimits(xMin=-5)
        self.shade = pg.ImageItem()
        self.shade.setZValue(-10)
        self.addItem(self.shade)
        self.curve = pg.PlotDataItem(pen=pg.mkPen(TRACE, width=1))
        self.curve.setZValue(5)
        self.addItem(self.curve)
        self.markers = pg.ScatterPlotItem(size=9, symbol="t", pen=pg.mkPen("w", width=0.6))
        self.markers.setZValue(10)
        self.addItem(self.markers)
        self.cursor = pg.InfiniteLine(angle=90, pen=pg.mkPen(ACCENT, width=1, style=QtCore.Qt.DashLine))
        self.cursor.setZValue(20)
        self.cursor.hide()
        self.addItem(self.cursor)
        self.chips: list[pg.TextItem] = []
        self.session = None
        self.opts = dict(shading=True, chips=True, baseline=True, notch=0)
        self._pending = False
        self._yfit_needed = True
        vb.sigXRangeChanged.connect(self.schedule)
        self.scene().sigMouseMoved.connect(self._mouse_moved)
        self.scene().sigMouseClicked.connect(self._mouse_clicked)
        self.last_draw_ms = 0.0
        self._raw_mode, self._raw_a = False, 0

    # ------------------------------------------------------------------ data
    def set_session(self, s):
        self.session = s
        self.axis.start = s.info.start_time if s else None
        self._yfit_needed = True
        self.schedule()

    def schedule(self, *a):
        if not self._pending:
            self._pending = True
            QtCore.QTimer.singleShot(0, self.redraw)

    def fit_y(self):
        self._yfit_needed = True
        self.schedule()

    # ------------------------------------------------------------------ drawing
    def redraw(self):
        self._pending = False
        s = self.session
        if s is None:
            self.curve.setData([], [])
            self.markers.setData([], [])
            self.shade.clear()
            return
        t0 = QtCore.QElapsedTimer()
        t0.start()
        (x0, x1), _ = self.viewRange()
        fs = s.fs
        a, b = max(0, int(x0 * fs) - 1), min(s.sig.n_samples, int(x1 * fs) + 2)
        width = max(200, int(self.width()))
        if b - a <= RAW_LIMIT_S * fs:
            pad = int(2 * fs) if (self.opts["baseline"] or self.opts["notch"]) else 0
            pa, pb = max(0, a - pad), min(s.sig.n_samples, b + pad)
            y = s.sig.mv(pa, pb)
            if len(y) > 30:
                y = self._display_filter(y, fs)
            y = y[a - pa: a - pa + (b - a)]
            x = (a + np.arange(len(y))) / fs
            self.curve.setData(x, y, connect="all")
            self._raw_mode, self._raw_a = True, a
        else:
            self._raw_mode = False
            env = s.pyramid.envelope(a, b, width)
            if env is None:
                y = s.sig.mv(a, b)
                x = (a + np.arange(len(y))) / fs
            else:
                x, y = env
                x = x / fs
            self.curve.setData(x, y, connect="all")
        if self._yfit_needed and len(y):
            lo, hi = np.percentile(y, [0.5, 99.5])
            span = max(hi - lo, 0.5)
            self.setYRange(lo - 0.15 * span, hi + 0.25 * span, padding=0)
            self._yfit_needed = False
        (_, _), (ylo, yhi) = self.viewRange()
        # quality shading
        if s.has_results() and self.opts["shading"]:
            nb = min(width, 2000)
            edges = np.linspace(x0, x1, nb + 1)
            codes = display_codes(s.results.segments, edges)
            codes[codes == 1] = 0
            self.shade.setImage(label_image(codes, 38), autoLevels=False)
            self.shade.setRect(QtCore.QRectF(x0, ylo, x1 - x0, yhi - ylo))
            self.shade.show()
        else:
            self.shade.hide()
        # beats
        for c in self.chips:
            c.hide()
        if s.has_results():
            t = s.beats.r_time_s.to_numpy()
            i0, i1 = np.searchsorted(t, x0), np.searchsorted(t, x1)
            nvis = i1 - i0
            if 0 < nvis <= MARKER_LIMIT:
                tt = t[i0:i1]
                q = s.beats.quality.to_numpy()[i0:i1]
                rs = s.beats.r_sample.to_numpy()[i0:i1]
                cy = self.curve.yData
                if self._raw_mode and cy is not None and len(cy):
                    w20 = int(0.04 * fs)
                    k = np.clip(rs - self._raw_a, w20, max(w20, len(cy) - w20 - 1))
                    win = cy[np.clip(k[:, None] + np.arange(-w20, w20 + 1)[None, :], 0, len(cy) - 1)]
                    ym = np.minimum(win.max(axis=1) + 0.06 * (yhi - ylo), yhi - 0.10 * (yhi - ylo))
                else:
                    ym = np.full(nvis, yhi - 0.10 * (yhi - ylo))
                brushes = [pg.mkBrush(COLORS[int(v)]) for v in q]
                self.markers.setData(tt, ym, brush=brushes, symbol="t")
                px_per_s = self.width() / max(x1 - x0, 1e-6)
                if self.opts["chips"] and nvis <= CHIP_LIMIT:
                    while len(self.chips) < nvis:
                        ti = pg.TextItem("", anchor=(0.5, 0), fill=pg.mkBrush(MUTED), color="w")
                        f = QtGui.QFont()
                        f.setPointSize(7)
                        f.setBold(True)
                        ti.setFont(f)
                        ti.setZValue(15)
                        self.addItem(ti)
                        self.chips.append(ti)
                    last = -1e9
                    for k in range(nvis):
                        c = self.chips[k]
                        if (tt[k] - last) * px_per_s < 16:     # skip overlapping chips
                            continue
                        last = tt[k]
                        c.setText("GMB"[int(q[k]) - 1] if 1 <= q[k] <= 3 else "?")
                        c.fill = pg.mkBrush(COLORS[int(q[k])])
                        c.setPos(tt[k], yhi)
                        c.show()
            else:
                self.markers.setData([], [])
        else:
            self.markers.setData([], [])
        self.last_draw_ms = t0.elapsed()

    def _display_filter(self, y: np.ndarray, fs: float) -> np.ndarray:
        y = y.astype(np.float64)
        if self.opts["baseline"]:
            y = sosfiltfilt(_sos_hp(fs), y)
        if self.opts["notch"]:
            y = sosfiltfilt(_sos_notch(self.opts["notch"], fs), y)
        return y.astype(np.float32)

    # ------------------------------------------------------------------ mouse
    def _mouse_moved(self, pos):
        s = self.session
        if s is None or not s.has_results() or not self.sceneBoundingRect().contains(pos):
            return
        x = self.getViewBox().mapSceneToView(pos).x()
        t = s.beats.r_time_s.to_numpy()
        if len(t) == 0:
            return
        i = int(np.clip(np.searchsorted(t, x), 1, len(t) - 1))
        i = i - 1 if abs(t[i - 1] - x) < abs(t[i] - x) else i
        (x0, x1), _ = self.viewRange()
        if abs(t[i] - x) <= max(0.6, 0.02 * (x1 - x0)):
            self.cursor.setPos(t[i])
            self.cursor.show()
            self.hovered.emit(i)

    def _mouse_clicked(self, ev):
        if ev.double():
            x = self.getViewBox().mapSceneToView(ev.scenePos()).x()
            self.clicked_time.emit(float(x))


_SOS = {}


def _sos_hp(fs):
    k = ("hp", fs)
    if k not in _SOS:
        _SOS[k] = butter(2, 0.5, "high", fs=fs, output="sos")
    return _SOS[k]


def _sos_notch(f0, fs):
    k = ("notch", f0, fs)
    if k not in _SOS:
        b, a = iirnotch(f0, 30, fs)
        _SOS[k] = tf2sos(b, a)
    return _SOS[k]


class RrView(pg.PlotWidget):
    """R-peak information: RR tachogram (short windows) or heart-rate trend with abnormal-RR
    burden (long windows). Abnormal intervals are shaded red."""

    def __init__(self, parent=None):
        self.axis = TimeAxis(orientation="bottom")
        super().__init__(parent, axisItems={"bottom": self.axis})
        self.setMouseEnabled(x=True, y=False)
        self.setMenuEnabled(False)
        self.hideButtons()
        self.showGrid(x=True, y=True, alpha=0.18)
        self.getAxis("left").setWidth(48)
        self.shade = pg.ImageItem()
        self.shade.setZValue(-10)
        self.addItem(self.shade)
        self.line = pg.PlotDataItem(pen=pg.mkPen(TEAL_LIGHT, width=1))
        self.addItem(self.line)
        self.points = pg.ScatterPlotItem(size=5, pen=None)
        self.addItem(self.points)
        self.session = None
        self._pending = False
        self.getViewBox().sigXRangeChanged.connect(self.schedule)
        self.legend_text = pg.TextItem("", anchor=(1, 0), color=MUTED)
        self.addItem(self.legend_text, ignoreBounds=True)

    def set_session(self, s):
        self.session = s
        self.axis.start = s.info.start_time if s else None
        self.schedule()

    def schedule(self, *a):
        if not self._pending:
            self._pending = True
            QtCore.QTimer.singleShot(0, self.redraw)

    def redraw(self):
        self._pending = False
        s = self.session
        if s is None or not s.has_results():
            self.line.setData([], [])
            self.points.setData([], [])
            self.shade.hide()
            return
        (x0, x1), _ = self.viewRange()
        t = s.beats.r_time_s.to_numpy()
        ev = s.results.rr
        i0, i1 = np.searchsorted(t, x0), np.searchsorted(t, x1)
        i0 = max(1, i0)
        width = max(200, int(self.width()))
        nb = min(width, 1500)
        edges = np.linspace(x0, x1, nb + 1)
        if i1 - i0 <= RR_POINTS_LIMIT:
            tt, rr = t[i0:i1], ev.rr[i0:i1]
            ab = ev.abnormal[i0:i1] | ev.pause[i0:i1]
            self.line.setData(tt, rr)
            self.points.setData(tt, rr, brush=[pg.mkBrush(BAD if v else TEAL_LIGHT) for v in ab],
                                size=[7 if v else 5 for v in ab])
            self.getAxis("left").setLabel("RR (s)")
            ymax = float(np.nanmax(np.r_[rr[np.isfinite(rr)], 1.2]) * 1.1) if len(rr) else 1.5
            self.setYRange(0.0, min(max(1.3, ymax), 3.5), padding=0)
            abn_t = tt[ab]
            self.legend_text.setText("RR interval · red = > 20 % from local median, < 0.25 s, > 3 s or pause > 2 s")
        else:
            j = np.clip(np.searchsorted(t[i0:i1], edges) + i0, i0, i1)
            rr = ev.rr.copy()
            rr[~np.isfinite(rr) | (rr < 0.25) | (rr > 3.0)] = np.nan
            cs = np.r_[0, np.nancumsum(rr[i0:i1])]
            cn = np.r_[0, np.cumsum(np.isfinite(rr[i0:i1]))]
            jj = j - i0
            ssum, cnt = np.diff(cs[jj]), np.diff(cn[jj])
            with np.errstate(invalid="ignore", divide="ignore"):
                hr = 60.0 / (ssum / cnt)
            xc = (edges[:-1] + edges[1:]) / 2
            self.line.setData(xc, hr, connect="finite")
            self.points.setData([], [])
            self.getAxis("left").setLabel("HR (bpm)")
            fin = hr[np.isfinite(hr)]
            if len(fin):
                lo, hi = np.percentile(fin, [1, 99])
                self.setYRange(max(20, lo - 10), hi + 15, padding=0)
            abn = ev.abnormal | ev.pause
            abn_t = t[i0:i1][abn[i0:i1]]
            self.legend_text.setText("heart rate (mean RR per pixel) · red = bins with abnormal RR intervals")
        # abnormal shading: opacity proportional to the share of abnormal RR intervals per bin
        (_, _), (ylo, yhi) = self.viewRange()
        cnt = np.histogram(abn_t, bins=edges)[0] if len(abn_t) else np.zeros(nb, int)
        tot = np.histogram(t[i0:i1], bins=edges)[0]
        frac = np.where(tot > 0, cnt / np.maximum(tot, 1), 0.0)
        img = np.zeros((nb, 1, 4), np.ubyte)
        img[:, 0, :3] = (214, 69, 69)
        img[:, 0, 3] = np.clip(frac * 3, 0, 1) * 70 if i1 - i0 > RR_POINTS_LIMIT else np.where(cnt > 0, 50, 0)
        self.shade.setImage(img, autoLevels=False)
        self.shade.setRect(QtCore.QRectF(x0, ylo, x1 - x0, yhi - ylo))
        self.shade.show()
        self.legend_text.setPos(x1, yhi)


class OverviewStrip(pg.PlotWidget):
    """Whole recording: worst label per pixel. The box shows the current view; click or drag
    to move the view."""

    navigate = QtCore.Signal(float, float)

    def __init__(self, parent=None):
        self.axis = TimeAxis(orientation="bottom")
        super().__init__(parent, axisItems={"bottom": self.axis})
        self.setFixedHeight(58)
        self.setMouseEnabled(x=False, y=False)
        self.setMenuEnabled(False)
        self.hideButtons()
        self.hideAxis("left")
        self.img = pg.ImageItem()
        self.addItem(self.img)
        self.region = pg.LinearRegionItem(brush=pg.mkBrush(*accent_rgba(50)), pen=pg.mkPen(TEAL_DARK, width=2))
        self.region.setZValue(10)
        self.addItem(self.region)
        self.region.sigRegionChanged.connect(self._region_moved)
        self.scene().sigMouseClicked.connect(self._clicked)
        self.session = None
        self._block = False

    def set_session(self, s):
        self.session = s
        self.axis.start = s.info.start_time if s else None
        self.refresh()

    def refresh(self):
        s = self.session
        if s is None:
            self.img.clear()
            return
        d = s.duration_s
        self.setXRange(0, d, padding=0)
        self.setYRange(0, 1, padding=0)
        self.region.setBounds((0, d))
        if s.has_results():
            edges = np.linspace(0, d, min(3000, max(300, self.width())) + 1)
            codes = display_codes(s.results.segments, edges)
        else:
            codes = np.zeros(400, np.uint8)
        lut = np.array(rgba_table(255), dtype=np.ubyte)
        lut[0] = (200, 206, 216, 255)
        self.img.setImage(lut[codes][:, None, :], autoLevels=False)
        self.img.setRect(QtCore.QRectF(0, 0, d, 1))

    def show_view(self, x0, x1):
        self._block = True
        self.region.setRegion((x0, x1))
        self._block = False

    def _region_moved(self):
        if not self._block:
            a, b = self.region.getRegion()
            self.navigate.emit(a, b)

    def _clicked(self, ev):
        if self.session is None:
            return
        x = self.getViewBox().mapSceneToView(ev.scenePos()).x()
        a, b = self.region.getRegion()
        w = b - a
        self.navigate.emit(x - w / 2, x + w / 2)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if getattr(self, "img", None) is not None and "session" in self.__dict__:
            self.refresh()

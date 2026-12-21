"""Linked Bokeh plots of the browser front end: overview strip, ECG trace, R-peak information and the
beat-template plot of the inspector. Same rendering budget as gui/views.py: raw samples only for short
windows, otherwise the session's min/max pyramid; beat markers only when few beats are visible."""
from __future__ import annotations

import time

import numpy as np
from bokeh.models import (ColumnDataSource, CustomJSTickFormatter, HoverTool, Range1d, RangeTool, Span)
from bokeh.plotting import figure

from ..core.results import display_codes
from ..export.schema import CLIP_VALUE
from .common import (BAD, BORDER, CHIP_LIMIT, COLORS, DISABLED, ENVELOPE_POINTS, MARKER_LIMIT, NAMES, NONE,
                     RAW_LIMIT_S, RR_POINTS_LIMIT, SHADE_BINS, TEAL, TEAL_DARK, TEAL_LIGHT, TIME_TICKS_JS, MUTED,
                     clock, display_filter, epoch_ms, reasons_text, runs)

GRID = "#e6eef0"


class Plots:
    def __init__(self):
        self.fmt = CustomJSTickFormatter(args=dict(start=None), code=TIME_TICKS_JS)
        self.xr = Range1d(0, 10, bounds=(0, 10), min_interval=0.5)
        self.last_draw_ms = 0.0
        self.fit_needed = True
        self.raw = False
        self.raw_a = 0
        self.y = np.zeros(0, np.float32)

        common = dict(sizing_mode="stretch_width", background_fill_color="white", border_fill_color="white",
                      outline_line_color=BORDER, min_border_left=56, min_border_right=12)

        # ---- ECG
        self.ecg_src = ColumnDataSource(dict(x=np.zeros(0), y=np.zeros(0, np.float32)))
        self.shade_src = ColumnDataSource(dict(left=[], right=[], color=[]))
        self.beat_src = ColumnDataSource(self._no_beats())
        self.chip_src = ColumnDataSource(dict(x=[], y=[], text=[], color=[]))
        ecg = figure(x_range=self.xr, y_range=Range1d(-1.0, 1.5), height=440, tools="xpan,xwheel_zoom",
                     active_drag="xpan", active_scroll="xwheel_zoom", toolbar_location=None, **common)
        ecg.quad(left="left", right="right", bottom=-1e5, top=1e5, color="color", alpha=0.18, line_alpha=0,
                 source=self.shade_src)
        ecg.line("x", "y", source=self.ecg_src, color=TEAL_DARK, line_width=1)
        beats = ecg.scatter("x", "y", source=self.beat_src, marker="inverted_triangle", size=10, color="color",
                            line_color="white", line_width=0.6)
        ecg.text("x", "y", text="text", source=self.chip_src, text_color="color", text_font_size="11px",
                 text_font_style="bold", text_align="center", text_baseline="top")
        ecg.add_tools(HoverTool(renderers=[beats], tooltips=[
            ("Beat", "@time"), ("Quality", "@quality"), ("HF noise", "@hf{0.0000}"),
            ("Template corr", "@corr{0.000}"), ("Baseline drift", "@drift{0.00}"), ("Reasons", "@reason")]))
        self.cursor = Span(location=0, dimension="height", line_color=TEAL, line_dash="dashed", line_width=1,
                           visible=False)
        ecg.add_layout(self.cursor)
        ecg.yaxis.axis_label = "mV"
        ecg.xaxis.formatter = self.fmt
        ecg.xgrid.grid_line_color = ecg.ygrid.grid_line_color = GRID
        self.ecg = ecg

        # ---- R-peak information
        self.rr_line = ColumnDataSource(dict(x=np.zeros(0), y=np.zeros(0)))
        self.rr_pts = ColumnDataSource(dict(x=np.zeros(0), y=np.zeros(0), color=[], size=[]))
        self.rr_shade = ColumnDataSource(dict(left=[], right=[], alpha=[]))
        rr = figure(x_range=self.xr, y_range=Range1d(0, 1.5), height=190, tools="xpan,xwheel_zoom",
                    active_drag="xpan", active_scroll="xwheel_zoom", toolbar_location=None, **common)
        rr.quad(left="left", right="right", bottom=-1e4, top=1e4, color=BAD, fill_alpha="alpha", line_alpha=0,
                source=self.rr_shade)
        rr.line("x", "y", source=self.rr_line, color=TEAL_LIGHT, line_width=1.2)
        rr.scatter("x", "y", source=self.rr_pts, size="size", color="color")
        rr.xaxis.formatter = self.fmt
        rr.yaxis.axis_label = "RR (s)"
        rr.xgrid.grid_line_color = rr.ygrid.grid_line_color = GRID
        rr.title.align = "right"
        rr.title.text_font_size = "11px"
        rr.title.text_font_style = "normal"
        rr.title.text_color = MUTED
        self.rr = rr

        # ---- overview: worst label per bin; drag the box or click to move the view
        self.ov_src = ColumnDataSource(dict(left=[0.0], right=[10.0], color=[NONE]))
        ov = figure(x_range=Range1d(0, 10), y_range=Range1d(0, 1), height=64, toolbar_location=None, tools="",
                    **common)
        ov.quad(left="left", right="right", bottom=0, top=1, color="color", line_alpha=0, source=self.ov_src)
        rt = RangeTool(x_range=self.xr)
        rt.overlay.fill_color = TEAL
        rt.overlay.fill_alpha = 0.25
        rt.overlay.line_color = TEAL_DARK
        rt.overlay.line_width = 2
        ov.add_tools(rt)
        ov.yaxis.visible = False
        ov.ygrid.grid_line_color = ov.xgrid.grid_line_color = None
        ov.xaxis.formatter = self.fmt
        self.ov = ov

        # ---- beat vs cluster template (inspector)
        self.tpl_t = ColumnDataSource(dict(x=np.zeros(0), y=np.zeros(0)))
        self.tpl_b = ColumnDataSource(dict(x=np.zeros(0), y=np.zeros(0)))
        tpl = figure(height=90, sizing_mode="stretch_width", toolbar_location=None, tools="",
                     background_fill_color="white", border_fill_color="white", outline_line_color=BORDER,
                     min_border=4)
        tpl.line("x", "y", source=self.tpl_t, color=DISABLED, line_width=2)
        self.tpl_line = tpl.line("x", "y", source=self.tpl_b, color=BAD, line_width=1.3)
        tpl.axis.visible = False
        tpl.grid.grid_line_color = None
        self.tpl = tpl

    @staticmethod
    def _no_beats():
        return dict(x=[], y=[], color=[], time=[], quality=[], hf=[], corr=[], drift=[], reason=[])

    # ------------------------------------------------------------------ session
    def set_session(self, s):
        self.fmt.args = dict(start=epoch_ms(s.info.start_time) if s else None)
        d = s.duration_s if s else 10.0
        self.xr.bounds = (0, d)
        self.ov.x_range.update(start=0, end=d)
        self.cursor.visible = False
        self.tpl_t.data = dict(x=np.zeros(0), y=np.zeros(0))
        self.tpl_b.data = dict(x=np.zeros(0), y=np.zeros(0))
        self.fit_needed = True

    def view(self) -> tuple[float, float]:
        return float(self.xr.start), float(self.xr.end)

    # ------------------------------------------------------------------ drawing
    def draw(self, s, opts: dict):
        t0 = time.perf_counter()
        self._draw_ecg(s, opts)
        self._draw_rr(s)
        self.last_draw_ms = 1000 * (time.perf_counter() - t0)

    def _draw_ecg(self, s, opts):
        x0, x1 = self.view()
        fs, n = s.fs, s.sig.n_samples
        a, b = max(0, int(x0 * fs) - 1), min(n, int(x1 * fs) + 2)
        self.raw = b - a <= RAW_LIMIT_S * fs
        if self.raw:
            filt = opts["baseline"] or opts["notch"]
            pad = int(2 * fs) if filt else 0
            pa, pb = max(0, a - pad), min(n, b + pad)
            y = s.sig.mv(pa, pb)
            if len(y) > 30 and filt:
                y = display_filter(y, fs, opts["baseline"], opts["notch"])
            y = y[a - pa: a - pa + (b - a)]
            x = (a + np.arange(len(y))) / fs
            self.raw_a = a
        else:
            env = s.pyramid.envelope(a, b, ENVELOPE_POINTS)
            if env is None:
                y = s.sig.mv(a, b)
                x = (a + np.arange(len(y))) / fs
            else:
                x, y = env
                x = x / fs
        self.y = np.asarray(y, np.float32)
        self.ecg_src.data = dict(x=np.asarray(x, np.float64), y=self.y)
        yr = self.ecg.y_range
        if self.fit_needed and len(y):
            # samples at the converter limits are stored at +/- CLIP_VALUE: leave them out of the fit
            fy = self.y[np.abs(self.y) < 0.98 * CLIP_VALUE / s.sig.gain]
            if len(fy):
                lo, hi = np.percentile(fy, [0.5, 99.5])
                span = max(float(hi - lo), 0.5)
                yr.update(start=float(lo - 0.15 * span), end=float(hi + 0.25 * span))
            self.fit_needed = False
        ylo, yhi = float(yr.start), float(yr.end)
        span = yhi - ylo

        # quality shading (Good left unshaded)
        if s.has_results() and opts["shading"]:
            edges = np.linspace(x0, x1, SHADE_BINS + 1)
            self.shade_src.data = runs(display_codes(s.results.segments, edges), edges, skip=(0, 1))
        else:
            self.shade_src.data = dict(left=[], right=[], color=[])

        # beat markers, chips and tooltips
        self.beat_src.data = self._no_beats()
        self.chip_src.data = dict(x=[], y=[], text=[], color=[])
        if not s.has_results():
            return
        bt = s.beats
        t = bt.r_time_s.to_numpy()
        i0, i1 = np.searchsorted(t, x0), np.searchsorted(t, x1)
        nvis = i1 - i0
        if not 0 < nvis <= MARKER_LIMIT:
            return
        tt = t[i0:i1]
        q = bt.quality.to_numpy()[i0:i1].astype(int)
        if self.raw and len(self.y):
            w20 = int(0.04 * fs)
            k = np.clip(bt.r_sample.to_numpy()[i0:i1] - self.raw_a, w20, max(w20, len(self.y) - w20 - 1))
            win = self.y[np.clip(k[:, None] + np.arange(-w20, w20 + 1)[None, :], 0, len(self.y) - 1)]
            ym = np.minimum(win.max(axis=1) + 0.06 * span, yhi - 0.10 * span)
        else:
            ym = np.full(nvis, yhi - 0.10 * span)

        def col(c):
            return bt[c].to_numpy()[i0:i1] if c in bt else np.full(nvis, np.nan)

        rc = bt.reason_codes.to_numpy()[i0:i1] if "reason_codes" in bt else np.zeros(nvis, int)
        st = s.info.start_time
        self.beat_src.data = dict(
            x=tt, y=ym, color=[COLORS.get(v, NONE) for v in q],
            time=[clock(st, v, "%H:%M:%S.%f")[:-3] if st else clock(None, v) for v in tt],
            quality=[NAMES.get(v, "?") for v in q], hf=col("hf_noise"), corr=col("corr_full"),
            drift=col("lf_drift"), reason=[reasons_text(int(v)) for v in rc])
        if opts["chips"] and nvis <= CHIP_LIMIT:
            keep, last, min_dt = [], -1e9, 16 * (x1 - x0) / 1000      # skip chips closer than ~16 px
            for k in range(nvis):
                if tt[k] - last >= min_dt:
                    keep.append(k)
                    last = tt[k]
            self.chip_src.data = dict(x=tt[keep], y=np.full(len(keep), yhi - 0.01 * span),
                                      text=["GMB"[v - 1] if 1 <= v <= 3 else "?" for v in q[keep]],
                                      color=[COLORS.get(v, NONE) for v in q[keep]])

    def _draw_rr(self, s):
        if not s.has_results() or len(s.beats) < 2:
            self.rr_line.data = dict(x=np.zeros(0), y=np.zeros(0))
            self.rr_pts.data = dict(x=np.zeros(0), y=np.zeros(0), color=[], size=[])
            self.rr_shade.data = dict(left=[], right=[], alpha=[])
            self.rr.title.text = ""
            return
        x0, x1 = self.view()
        t = s.beats.r_time_s.to_numpy()
        ev = s.results.rr
        i0, i1 = max(1, int(np.searchsorted(t, x0))), int(np.searchsorted(t, x1))
        nb = 1000
        edges = np.linspace(x0, x1, nb + 1)
        yr = self.rr.y_range
        abn = ev.abnormal | ev.pause
        if i1 - i0 <= RR_POINTS_LIMIT:
            tt, rr = t[i0:i1], ev.rr[i0:i1]
            ab = abn[i0:i1]
            self.rr_line.data = dict(x=tt, y=rr)
            self.rr_pts.data = dict(x=tt, y=rr, color=[BAD if v else TEAL_LIGHT for v in ab],
                                    size=[7 if v else 5 for v in ab])
            fin = rr[np.isfinite(rr)]
            ymax = float(np.max(np.r_[fin, 1.2]) * 1.1)
            yr.update(start=0.0, end=min(max(1.3, ymax), 3.5))
            self.rr.yaxis.axis_label = "RR (s)"
            self.rr.title.text = "RR interval · red = > 20 % from local median, < 0.25 s, > 3 s or pause > 2 s"
            binned = False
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
            self.rr_line.data = dict(x=(edges[:-1] + edges[1:]) / 2, y=hr)
            self.rr_pts.data = dict(x=np.zeros(0), y=np.zeros(0), color=[], size=[])
            fin = hr[np.isfinite(hr)]
            if len(fin):
                lo, hi = np.percentile(fin, [1, 99])
                yr.update(start=float(max(20, lo - 10)), end=float(hi + 15))
            self.rr.yaxis.axis_label = "HR (bpm)"
            self.rr.title.text = "heart rate (mean RR per bin) · red = bins with abnormal RR intervals"
            binned = True
        # abnormal shading: opacity proportional to the share of abnormal RR intervals per bin
        abn_t = t[i0:i1][abn[i0:i1]]
        cnt = np.histogram(abn_t, bins=edges)[0] if len(abn_t) else np.zeros(nb, int)
        tot = np.histogram(t[i0:i1], bins=edges)[0]
        frac = np.where(tot > 0, cnt / np.maximum(tot, 1), 0.0)
        alpha = np.clip(frac * 3, 0, 1) * 70 / 255 if binned else np.where(cnt > 0, 50 / 255, 0.0)
        nz = np.flatnonzero(alpha > 0)
        self.rr_shade.data = dict(left=edges[nz], right=edges[nz + 1], alpha=alpha[nz])

    def draw_overview(self, s):
        if s is None:
            return
        d = s.duration_s
        if s.has_results():
            edges = np.linspace(0, d, 1501)
            self.ov_src.data = runs(display_codes(s.results.segments, edges), edges, skip=())
        else:
            self.ov_src.data = dict(left=[0.0], right=[d], color=[NONE])

    def draw_template(self, s, i: int):
        """Beat (class colour) vs its cluster template (grey), both normalised, -250..+450 ms at 250 Hz."""
        b = s.beats.iloc[i]
        q = int(b.quality)
        fs = s.fs
        rs = int(b.r_sample)
        x = s.sig.mv(rs - int(0.25 * fs), rs + int(0.45 * fs))[::2]
        if len(x) > 5:
            x = x - np.median(x)
            x = x / (np.abs(x).max() + 1e-9)
            self.tpl_b.data = dict(x=np.arange(len(x)), y=x)
            self.tpl_line.glyph.line_color = COLORS.get(q, BAD)
        cl = int(b.get("cluster", -1))
        if cl in s.templates:
            tp = np.asarray(s.templates[cl][0], np.float64)
            tp = tp - np.median(tp)
            tp = tp / (np.abs(tp).max() + 1e-9)
            self.tpl_t.data = dict(x=np.arange(len(tp)), y=tp)
        else:
            self.tpl_t.data = dict(x=np.zeros(0), y=np.zeros(0))

    def nearest_beat(self, s, x: float) -> int:
        """Beat index nearest to time x if close enough (desktop: 0.6 s or 2 % of the window), else -1."""
        if s is None or not s.has_results() or len(s.beats) == 0:
            return -1
        t = s.beats.r_time_s.to_numpy()
        i = int(np.clip(np.searchsorted(t, x), 1, max(1, len(t) - 1)))
        if len(t) > 1 and abs(t[i - 1] - x) < abs(t[i] - x):
            i -= 1
        i = min(i, len(t) - 1)
        x0, x1 = self.view()
        return i if abs(t[i] - x) <= max(0.6, 0.02 * (x1 - x0)) else -1

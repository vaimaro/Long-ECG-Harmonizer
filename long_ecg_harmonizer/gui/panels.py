"""Left panel (settings and controls) and right panel (metadata and quality results)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from ..core.results import episodes
from ..core.session import TUNED_RULES
from ..export.schema import REASON_BITS
from .style import BAD, BORDER, CAPTION, COLORS, DISABLED, GOOD, MEDIUM, NAMES

# slider grids (index -> value); BUT QDB tuned values are part of the grids
GRID_H = [0.004, 0.006, 0.008, 0.010, 0.013, 0.016, 0.020, 0.025, 0.030]
GRID_C = [0.80, 0.85, 0.88, 0.90, 0.93, 0.95, 0.97]
GRID_B = [0.05, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50, 0.60]


def reasons_text(bits: int) -> str:
    names = [REASON_BITS[k].replace("_", " ") for k in sorted(REASON_BITS) if bits & (1 << k)]
    return ", ".join(names) if names else "–"


def fmt_hms(s: float) -> str:
    s = max(0, int(round(s)))
    h, r = divmod(s, 3600)
    m, sec = divmod(r, 60)
    return f"{h}:{m:02d}:{sec:02d}"


class GridSlider(QtWidgets.QWidget):
    changed = QtCore.Signal()

    def __init__(self, label, grid, value, fmt="{:.3f}"):
        super().__init__()
        self.grid, self.fmt = grid, fmt
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.name = QtWidgets.QLabel(label)
        self.name.setMinimumWidth(104)
        self.sl = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sl.setRange(0, len(grid) - 1)
        self.val = QtWidgets.QLabel()
        self.val.setMinimumWidth(40)
        lay.addWidget(self.name)
        lay.addWidget(self.sl, 1)
        lay.addWidget(self.val)
        self.set_value(value)
        self.sl.valueChanged.connect(self._moved)

    def set_value(self, v):
        i = int(np.argmin([abs(g - v) for g in self.grid]))
        self.sl.blockSignals(True)
        self.sl.setValue(i)
        self.sl.blockSignals(False)
        self.val.setText(self.fmt.format(self.grid[i]))

    def value(self):
        return self.grid[self.sl.value()]

    def _moved(self, i):
        self.val.setText(self.fmt.format(self.grid[i]))
        self.changed.emit()


class LeftPanel(QtWidgets.QWidget):
    open_requested = QtCore.Signal()
    lead_requested = QtCore.Signal()
    analyse_requested = QtCore.Signal()
    rules_changed = QtCore.Signal(dict, int)
    classifier_changed = QtCore.Signal(str)
    tw_changed = QtCore.Signal(bool)
    display_changed = QtCore.Signal(dict)
    bookmark_activated = QtCore.Signal(float)

    def __init__(self):
        super().__init__()
        self.setMinimumWidth(295)
        lay = QtWidgets.QVBoxLayout(self)
        # recording
        g = QtWidgets.QGroupBox("Recording")
        f = QtWidgets.QFormLayout(g)
        self.file = QtWidgets.QLabel("–")
        self.file.setWordWrap(True)
        self.fmt = QtWidgets.QLabel("–")
        self.lead = QtWidgets.QLabel("–")
        f.addRow("File", self.file)
        f.addRow("Format", self.fmt)
        f.addRow("Lead", self.lead)
        row = QtWidgets.QHBoxLayout()
        b1 = QtWidgets.QPushButton("Open…")
        b1.clicked.connect(self.open_requested)
        self.b_lead = QtWidgets.QPushButton("Change lead…")
        self.b_lead.setObjectName("secondary")
        self.b_lead.clicked.connect(self.lead_requested)
        self.b_lead.setEnabled(False)
        row.addWidget(b1)
        row.addWidget(self.b_lead)
        f.addRow(row)
        lay.addWidget(g)
        # analysis
        g = QtWidgets.QGroupBox("Analysis")
        v = QtWidgets.QVBoxLayout(g)
        f = QtWidgets.QFormLayout()
        self.classifier = QtWidgets.QComboBox()
        from ..core import lgbm
        self.classifier.addItems(["Rules (tuned)", "LightGBM (BUT QDB)"])
        if not lgbm.available():
            self.classifier.model().item(1).setEnabled(False)
            self.classifier.setItemText(1, "LightGBM (model or package missing)")
        else:
            m = lgbm.meta()
            self.classifier.setItemData(1, f"{m.get('name', '')}\ntrained on {m.get('n_train_beats', 0):,} beats; "
                                           f"{m.get('expected_performance', '')}", QtCore.Qt.ToolTipRole)
        self.classifier.setItemData(0, "Transparent rules; thresholds tuned on BUT QDB (leave-one-subject-out)",
                                    QtCore.Qt.ToolTipRole)
        self.classifier.currentIndexChanged.connect(self._classifier_changed)
        f.addRow("Classifier", self.classifier)
        self.smooth = QtWidgets.QSpinBox()
        self.smooth.setRange(1, 15)
        self.smooth.setSingleStep(2)
        self.smooth.setValue(5)
        self.smooth.setSuffix(" beats")
        f.addRow("Median smoothing", self.smooth)
        self.tw = QtWidgets.QCheckBox("T-wave rejection in R-peak detection")
        self.tw.setChecked(True)
        self.tw.setToolTip("Rejects detections within 450 ms of a beat whose slope is < 50 % of that beat's slope "
                           "(Pan & Tompkins T-wave rule). Off = original detector of paper v44 / app 0.4. "
                           "Changing it re-analyses the recording.")
        self.tw.toggled.connect(lambda v: self.tw_changed.emit(bool(v)))
        f.addRow(self.tw)
        v.addLayout(f)
        self.thr_cap = QtWidgets.QLabel("Good-quality thresholds (live relabel)")
        self.thr_cap.setStyleSheet(CAPTION)
        v.addWidget(self.thr_cap)
        self.s_h = GridSlider("HF noise θh ≤", GRID_H, TUNED_RULES["hf_noise_good"])
        self.s_c = GridSlider("Template corr θc ≥", GRID_C, TUNED_RULES["corr_full_good"], "{:.2f}")
        self.s_b = GridSlider("Baseline drift θb ≤", GRID_B, TUNED_RULES["lf_drift_good"], "{:.2f}")
        for s in (self.s_h, self.s_c, self.s_b):
            v.addWidget(s)
            s.changed.connect(self._emit_rules)
        self.smooth.valueChanged.connect(self._emit_rules)
        row = QtWidgets.QHBoxLayout()
        br = QtWidgets.QPushButton("Reset to BUT QDB")
        br.setObjectName("secondary")
        br.clicked.connect(self.reset_rules)
        self.b_an = QtWidgets.QPushButton("Re-analyse")
        self.b_an.clicked.connect(self.analyse_requested)
        self.b_an.setEnabled(False)
        row.addWidget(br)
        row.addWidget(self.b_an)
        v.addLayout(row)
        lay.addWidget(g)
        # display
        g = QtWidgets.QGroupBox("Display")
        v = QtWidgets.QVBoxLayout(g)
        self.c_shade = QtWidgets.QCheckBox("Quality shading")
        self.c_chips = QtWidgets.QCheckBox("Beat chips (G/M/B)")
        self.c_base = QtWidgets.QCheckBox("Baseline removal (display only)")
        for c in (self.c_shade, self.c_chips, self.c_base):
            c.setChecked(True)
            v.addWidget(c)
            c.toggled.connect(self._emit_display)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Mains notch"))
        self.notch = QtWidgets.QComboBox()
        self.notch.addItems(["off", "50 Hz", "60 Hz"])
        self.notch.setCurrentIndex(1)              # 50 Hz by default (European mains)
        self.notch.currentIndexChanged.connect(self._emit_display)
        row.addWidget(self.notch)
        v.addLayout(row)
        lay.addWidget(g)
        # bookmarks
        g = QtWidgets.QGroupBox("Bookmarks")
        v = QtWidgets.QVBoxLayout(g)
        self.bm = QtWidgets.QListWidget()
        self.bm.setMaximumHeight(140)
        self.bm.itemDoubleClicked.connect(lambda it: self.bookmark_activated.emit(it.data(QtCore.Qt.UserRole)))
        v.addWidget(self.bm)
        lay.addWidget(g)
        lay.addStretch(1)

    def classifier_key(self) -> str:
        return "lgbm" if self.classifier.currentIndex() == 1 else "rules"

    def _classifier_changed(self, i):
        rules = i == 0
        for w in (self.s_h, self.s_c, self.s_b):
            w.setEnabled(rules)
        self.thr_cap.setText("Good-quality thresholds (live relabel)" if rules
                             else "Thresholds apply to the rules only")
        self.classifier_changed.emit(self.classifier_key())

    def set_classifier(self, key: str):
        self.classifier.blockSignals(True)
        self.classifier.setCurrentIndex(1 if key == "lgbm" else 0)
        self.classifier.blockSignals(False)
        rules = key != "lgbm"
        for w in (self.s_h, self.s_c, self.s_b):
            w.setEnabled(rules)

    def reset_rules(self):
        self.s_h.set_value(TUNED_RULES["hf_noise_good"])
        self.s_c.set_value(TUNED_RULES["corr_full_good"])
        self.s_b.set_value(TUNED_RULES["lf_drift_good"])
        self.smooth.setValue(5)
        self._emit_rules()

    def set_rules(self, rules: dict, smoothing: int):
        self.s_h.set_value(rules.get("hf_noise_good", TUNED_RULES["hf_noise_good"]))
        self.s_c.set_value(rules.get("corr_full_good", TUNED_RULES["corr_full_good"]))
        self.s_b.set_value(rules.get("lf_drift_good", TUNED_RULES["lf_drift_good"]))
        self.smooth.blockSignals(True)
        self.smooth.setValue(smoothing)
        self.smooth.blockSignals(False)

    def rules(self) -> dict:
        return dict(hf_noise_good=self.s_h.value(), corr_full_good=self.s_c.value(), lf_drift_good=self.s_b.value())  # other rule options are kept by the session

    def _emit_rules(self):
        self.rules_changed.emit(self.rules(), self.smooth.value())

    def display_opts(self) -> dict:
        return dict(shading=self.c_shade.isChecked(), chips=self.c_chips.isChecked(),
                    baseline=self.c_base.isChecked(), notch=[0, 50, 60][self.notch.currentIndex()])

    def _emit_display(self, *a):
        self.display_changed.emit(self.display_opts())

    def set_session(self, s):
        self.file.setText(Path(s.info.path).name)
        self.fmt.setText(s.info.format)
        self.lead.setText(f"{s.lead.name} ({s.lead.fs:g} Hz → 500 Hz)")
        self.b_lead.setEnabled(s.info.format != "LEH-1.0")
        self.b_an.setEnabled(True)
        self.set_rules(s.rules, s.smoothing)
        self.set_classifier(s.classifier)
        self.tw.blockSignals(True)
        self.tw.setChecked(s.t_wave_rejection)
        self.tw.blockSignals(False)
        self.set_bookmarks(s)

    def set_bookmarks(self, s):
        self.bm.clear()
        for t, txt in sorted(s.bookmarks):
            it = QtWidgets.QListWidgetItem(f"{fmt_hms(t)}  {txt}")
            it.setData(QtCore.Qt.UserRole, float(t))
            self.bm.addItem(it)


class QualityBar(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(16)
        self.frac = (0, 0, 0)

    def set(self, g, m, b):
        tot = g + m + b
        self.frac = (g / tot, m / tot, b / tot) if tot else (0, 0, 0)
        self.update()

    def paintEvent(self, ev):
        p = QtGui.QPainter(self)
        x = 0.0
        w = self.width()
        for f, c in zip(self.frac, (GOOD, MEDIUM, BAD)):
            p.fillRect(QtCore.QRectF(x, 0, f * w, self.height()), QtGui.QColor(c))
            x += f * w
        if sum(self.frac) == 0:
            p.fillRect(self.rect(), QtGui.QColor(BORDER))


class RightPanel(QtWidgets.QWidget):
    episode_activated = QtCore.Signal(float, float)

    def __init__(self):
        super().__init__()
        self.setMinimumWidth(330)
        lay = QtWidgets.QVBoxLayout(self)
        # metadata
        g = QtWidgets.QGroupBox("Metadata")
        self.meta = QtWidgets.QFormLayout(g)
        self.meta_labels = {}
        for k in ("Subject ID", "Start", "Duration", "Source sampling", "Harmonized", "Device", "Leads in file"):
            l = QtWidgets.QLabel("–")
            l.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            self.meta.addRow(k, l)
            self.meta_labels[k] = l
        lay.addWidget(g)
        # quality summary
        g = QtWidgets.QGroupBox("Signal quality – whole recording")
        v = QtWidgets.QVBoxLayout(g)
        self.qbar = QualityBar()
        v.addWidget(self.qbar)
        f = QtWidgets.QFormLayout()
        self.q = {}
        for k in ("Good", "Medium", "Bad", "Beats", "Median HR", "Longest bad episode", "Analysis time"):
            l = QtWidgets.QLabel("–")
            f.addRow(self._dot(k) if k in ("Good", "Medium", "Bad") else k, l)
            self.q[k] = l
        v.addLayout(f)
        cap = QtWidgets.QLabel("Usable signal for downstream analysis")
        cap.setStyleSheet(CAPTION + ";margin-top:4px")
        v.addWidget(cap)
        f2 = QtWidgets.QFormLayout()
        for k, tip in (("Rhythm / HRV", "Good or Medium beats with plausible neighbours"),
                       ("Beat classification", "Good beats whose neighbours are at least Medium"),
                       ("QTc measurement", "Good beats with baseline drift ratio < 0.3")):
            l = QtWidgets.QLabel("–")
            l.setToolTip(tip)
            f2.addRow(k, l)
            self.q[k] = l
        v.addLayout(f2)
        lay.addWidget(g)
        # inspector
        g = QtWidgets.QGroupBox("Beat inspector")
        v = QtWidgets.QVBoxLayout(g)
        self.ins_head = QtWidgets.QLabel("Hover a beat in the ECG view")
        self.ins_head.setWordWrap(True)
        v.addWidget(self.ins_head)
        self.ins = QtWidgets.QTableWidget(0, 3)
        self.ins.setHorizontalHeaderLabels(["SQI", "Value", "Limit"])
        self.ins.verticalHeader().setVisible(False)
        self.ins.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.ins.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.ins.setMinimumHeight(250)
        v.addWidget(self.ins)
        self.tpl = pg.PlotWidget()
        self.tpl.setFixedHeight(90)
        self.tpl.hideAxis("left")
        self.tpl.hideAxis("bottom")
        self.tpl.setMouseEnabled(False, False)
        self.tpl.setMenuEnabled(False)
        self.tpl.hideButtons()
        self.tpl_t = self.tpl.plot(pen=pg.mkPen(DISABLED, width=2))
        self.tpl_b = self.tpl.plot(pen=pg.mkPen(BAD, width=1.3))
        v.addWidget(QtWidgets.QLabel("Beat (colour) vs. its cluster template (grey), normalised"))
        v.addWidget(self.tpl)
        lay.addWidget(g)
        # episodes
        g = QtWidgets.QGroupBox("Episodes")
        v = QtWidgets.QVBoxLayout(g)
        self.ep_filter = QtWidgets.QComboBox()
        self.ep_filter.addItems(["Bad ≥ 10 s", "Bad ≥ 30 s", "Bad ≥ 5 min", "Medium ≥ 1 min", "Medium ≥ 5 min",
                                 "Pauses > 2 s (no beats)"])
        self.ep_filter.currentIndexChanged.connect(self.fill_episodes)
        v.addWidget(self.ep_filter)
        self.ep = QtWidgets.QTableWidget(0, 4)
        self.ep.setHorizontalHeaderLabels(["Start", "Duration", "Class", "Main reason"])
        self.ep.verticalHeader().setVisible(False)
        self.ep.horizontalHeader().setSectionResizeMode(3, QtWidgets.QHeaderView.Stretch)
        self.ep.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.ep.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.ep.cellDoubleClicked.connect(self._ep_clicked)
        v.addWidget(self.ep, 1)
        self.ep_count = QtWidgets.QLabel("")
        v.addWidget(self.ep_count)
        lay.addWidget(g, 1)
        self.session = None

    def _dot(self, name):
        w = QtWidgets.QLabel(f'<span style="color:{ {"Good": GOOD, "Medium": MEDIUM, "Bad": BAD}[name]}">●</span> {name}')
        return w

    # ------------------------------------------------------------------
    def set_session(self, s):
        self.session = s
        i = s.info
        L = self.meta_labels
        L["Subject ID"].setText(i.subject_id or "–")
        L["Start"].setText(f"{i.start_time:%Y-%m-%d %H:%M:%S}" if i.start_time else "unknown")
        L["Duration"].setText(fmt_hms(s.duration_s))
        L["Source sampling"].setText(f"{s.sig.source_fs:g} Hz · lead {s.lead.name}")
        L["Harmonized"].setText(f"{s.fs:g} Hz, int16, {1000 / s.sig.gain:g} µV/LSB")
        L["Device"].setText(i.device or "–")
        L["Leads in file"].setText(", ".join(l.name for l in i.leads[:8]) + (" …" if len(i.leads) > 8 else ""))
        self.update_results()

    def update_results(self):
        s = self.session
        if s is None or not s.has_results():
            self.qbar.set(0, 0, 0)
            for l in self.q.values():
                l.setText("–")
            self.ep.setRowCount(0)
            return
        sm = s.results.summary
        g, m, b = sm.seconds[1], sm.seconds[2], sm.seconds[3]
        tot = max(g + m + b, 1)
        self.qbar.set(g, m, b)
        for k, v in (("Good", g), ("Medium", m), ("Bad", b)):
            self.q[k].setText(f"{100 * v / tot:.1f} %  ·  {fmt_hms(v)}")
        self.q["Beats"].setText(f"{sm.n_beats:,}".replace(",", " "))
        self.q["Median HR"].setText(f"{sm.mean_hr:.0f} bpm" if np.isfinite(sm.mean_hr) else "–")
        self.q["Longest bad episode"].setText(f"{fmt_hms(sm.longest_bad_s)} at {fmt_hms(sm.longest_bad_start_s)}"
                                              if sm.longest_bad_s else "none")
        at = s.timings.get("analysis_s")
        self.q["Analysis time"].setText("loaded from file" if s.loaded_from_leh else (f"{at:.1f} s" if at else "–"))
        u = sm.usable_h
        self.q["Rhythm / HRV"].setText(f"{u.get('rr_only_ok', 0):.1f} h")
        self.q["Beat classification"].setText(f"{u.get('classify_ok', 0):.1f} h")
        self.q["QTc measurement"].setText(f"{u.get('qtc_ok', 0):.1f} h")
        self.fill_episodes()

    def fill_episodes(self, *a):
        s = self.session
        if s is None or not s.has_results():
            return
        seg = s.results.segments
        k = self.ep_filter.currentIndex()
        cls, mn = [(3, 10), (3, 30), (3, 300), (2, 60), (2, 300), (3, 2)][k]
        idx = episodes(seg, cls, mn)
        if k == 5:
            from ..export.schema import R_NO_BEATS
            idx = idx[(seg.reason[idx] & R_NO_BEATS) > 0]
        shown = idx[:2000]
        self.ep.setRowCount(len(shown))
        start = s.info.start_time
        for r, i in enumerate(shown):
            t0, t1 = seg.start[i], seg.end[i]
            st = (start + _td(t0)).strftime("%H:%M:%S") if start else fmt_hms(t0)
            items = [st, fmt_hms(t1 - t0), NAMES[int(seg.cls[i])], reasons_text(int(seg.reason[i]))]
            for c, txt in enumerate(items):
                it = QtWidgets.QTableWidgetItem(txt)
                if c == 2:
                    it.setForeground(QtGui.QColor(COLORS[int(seg.cls[i])]))
                it.setData(QtCore.Qt.UserRole, (float(t0), float(t1)))
                self.ep.setItem(r, c, it)
        tot = float((seg.end[idx] - seg.start[idx]).sum())
        self.ep_count.setText(f"{len(idx)} episodes · total {fmt_hms(tot)} · double-click to open"
                              + (" (first 2000 listed)" if len(idx) > 2000 else ""))

    def _ep_clicked(self, row, col):
        it = self.ep.item(row, 0)
        if it:
            t0, t1 = it.data(QtCore.Qt.UserRole)
            self.episode_activated.emit(t0, t1)

    def show_beat(self, i: int):
        s = self.session
        if s is None or not s.has_results() or i < 0 or i >= len(s.beats):
            return
        b = s.beats.iloc[i]
        q = int(b.quality)
        start = s.info.start_time
        tt = (start + _td(b.r_time_s)).strftime("%H:%M:%S.%f")[:-3] if start else fmt_hms(b.r_time_s)
        self.ins_head.setText(f'<b>Beat #{i + 1:,}</b> · {tt} · '
                              f'<span style="background:{COLORS[q]};color:white;padding:1px 6px;border-radius:6px">'
                              f'&nbsp;{NAMES[q].upper()}&nbsp;</span> ({"LightGBM" if s.classifier == "lgbm" else "rules"})'
                              f'<br>{"Rule indicators" if s.classifier == "lgbm" else "Reasons"}: {reasons_text(int(b.reason_codes))}')
        r = {**s._rules_full()}
        rows = [("Local detector agreement aₖ", b.get("agree_local", np.nan), f"≥ {r['agree_bad']:.2f} (bad), ≥ {r['agree_good']:.2f} (good)"),
                ("Confirmed by both detectors", "yes" if b.get("confirmed", False) else "no", ""),
                ("HF noise ratio hₖ", b.get("hf_noise", np.nan), f"≤ {r['hf_noise_good']:.3f}"),
                ("Baseline drift ratio", b.get("lf_drift", np.nan), f"≤ {r['lf_drift_good']:.2f}"),
                ("QRS SNR", b.get("qrs_snr", np.nan), f"≥ {r['qrs_snr_min']:.1f}"),
                ("Template corr (full beat)", b.get("corr_full", np.nan), f"≥ {r['corr_full_good']:.2f}"),
                ("Template corr (QRS)", b.get("corr_qrs", np.nan), f"≥ {r['corr_qrs_good']:.2f}"),
                ("RR previous / next (s)", f"{b.get('rr_prev', np.nan):.3f} / {b.get('rr_next', np.nan):.3f}", f"{r['rr_min']}–{r['rr_max']}"),
                ("Cluster (members)", f"#{int(b.get('cluster', -1)) + 1} ({int(b.get('cluster_size', 0)):,})", "")]
        if s.classifier == "lgbm" and "p_good" in b:
            rows.insert(0, ("LightGBM P(Good / Medium / Bad)",
                            f"{b.p_good:.2f} / {b.p_medium:.2f} / {b.p_bad:.2f}", "argmax, 5-beat median"))
            if "quality_rules" in b:
                rows.insert(1, ("Rules label (for comparison)", NAMES[int(b.quality_rules)], ""))
        self.ins.setRowCount(len(rows))
        for k, (n, v, lim) in enumerate(rows):
            vs = (("–" if not np.isfinite(v) else f"{v:.3f}") if isinstance(v, (float, np.floating)) else str(v))
            for c, txt in enumerate((n, vs, lim)):
                self.ins.setItem(k, c, QtWidgets.QTableWidgetItem(txt))
        self.ins.resizeRowsToContents()
        # beat vs template (template of the band-passed 250 Hz beat, -250..+450 ms)
        cl = int(b.get("cluster", -1))
        fs = s.fs
        rs = int(b.r_sample)
        x = s.sig.mv(rs - int(0.25 * fs), rs + int(0.45 * fs))[::2]
        if len(x) > 5:
            x = x - np.median(x)
            x = x / (np.abs(x).max() + 1e-9)
            self.tpl_b.setData(np.arange(len(x)), x, pen=pg.mkPen(COLORS[q], width=1.3))
        if cl in s.templates:
            tp = s.templates[cl][0]
            tp = tp - np.median(tp)
            tp = tp / (np.abs(tp).max() + 1e-9)
            self.tpl_t.setData(np.arange(len(tp)), tp)
        else:
            self.tpl_t.setData([], [])


def _td(s):
    from datetime import timedelta
    return timedelta(seconds=float(s))

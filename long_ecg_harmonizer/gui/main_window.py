"""Main window: left settings panel, central linked plots, right results panel."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from .. import __version__
from ..core.session import Session, sha256_of, source_files
from ..export.hdf5_writer import write_leh
from ..export.validator import validate
from ..io import SUPPORTED, open_recording
from .dialogs import ExportDialog, LeadDialog
from .panels import LeftPanel, RightPanel, fmt_hms
from .style import STYLE, TEAL
from .views import EcgView, OverviewStrip, RrView
from .workers import Worker, warmup

LOGO_PATH = Path(__file__).resolve().parents[1] / "resources" / "cvdlink_logo.png"
WINDOWS = [("10 s", 10), ("20 s", 20), ("1 min", 60), ("5 min", 300), ("1 h", 3600), ("1 day", 86400), ("Full", None)]


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Long ECG Harmonizer {__version__}")
        self.resize(1600, 980)
        self.setStyleSheet(STYLE)
        self.setAcceptDrops(True)
        self.session: Session | None = None
        self.worker: Worker | None = None
        self.settings = QtCore.QSettings("KTU-BMII", "LongECGHarmonizer")

        # ---- central plots
        self.overview = OverviewStrip()
        self.ecg = EcgView()
        self.rr = RrView()
        self.rr.setXLink(self.ecg)
        self.rr.setFixedHeight(190)
        cw = QtWidgets.QWidget()
        cw.setObjectName("central")
        cw.setStyleSheet(f"QWidget#central {{ background: {TEAL}; }}")
        v = QtWidgets.QVBoxLayout(cw)
        v.setContentsMargins(6, 6, 6, 6)
        v.setSpacing(4)
        self.view_label = QtWidgets.QLabel("Open a recording (File ▸ Open, Ctrl+O, or drag a file onto the window).")
        self.view_label.setStyleSheet("color:white;font-weight:600;font-size:10pt")
        v.addWidget(self.view_label)
        v.addWidget(self.overview)
        v.addWidget(self.ecg, 1)
        cap = QtWidgets.QLabel("R-peak information")
        cap.setStyleSheet("color:white;font-weight:600")
        v.addWidget(cap)
        v.addWidget(self.rr)
        self.setCentralWidget(cw)

        # ---- docks
        self.left = LeftPanel()
        self.right = RightPanel()
        docks = []
        for w, title, area in ((self.left, "Settings and controls", QtCore.Qt.LeftDockWidgetArea),
                               (self.right, "Metadata and quality results", QtCore.Qt.RightDockWidgetArea)):
            d = QtWidgets.QDockWidget(title, self)
            sa = QtWidgets.QScrollArea()
            sa.setWidgetResizable(True)
            sa.setWidget(w)
            sa.setFrameShape(QtWidgets.QFrame.NoFrame)
            d.setWidget(sa)
            d.setFeatures(QtWidgets.QDockWidget.DockWidgetMovable | QtWidgets.QDockWidget.DockWidgetFloatable)
            self.addDockWidget(area, d)
            docks.append(d)
        # 0.7: initial dock widths (the styled widgets are slightly wider than in 0.6)
        self.resizeDocks(docks, [280, 320], QtCore.Qt.Horizontal)

        # ---- actions / toolbar / menu
        self._build_actions()
        # ---- status bar
        sb = self.statusBar()
        self.msg = QtWidgets.QLabel("Ready")
        self.prog = QtWidgets.QProgressBar()
        self.prog.setMaximumWidth(260)
        self.prog.setRange(0, 1000)
        self.prog.hide()
        self.b_cancel = QtWidgets.QPushButton("Cancel")
        self.b_cancel.setObjectName("danger")
        self.b_cancel.hide()
        self.b_cancel.clicked.connect(self._cancel)
        self.pos_label = QtWidgets.QLabel("")
        sb.addWidget(self.msg, 1)
        sb.addPermanentWidget(self.pos_label)
        sb.addPermanentWidget(self.prog)
        sb.addPermanentWidget(self.b_cancel)

        # ---- signals
        self.left.open_requested.connect(self.open_dialog)
        self.left.lead_requested.connect(self.change_lead)
        self.left.analyse_requested.connect(self.analyse)
        self.left.rules_changed.connect(self.relabel)
        self.left.classifier_changed.connect(self.change_classifier)
        self.left.tw_changed.connect(self.change_tw)
        self.left.display_changed.connect(self._display_changed)
        self.left.bookmark_activated.connect(lambda t: self.goto(t - 5, t + 5))
        self.right.episode_activated.connect(self._episode)
        self.ecg.hovered.connect(self.right.show_beat)
        self.ecg.clicked_time.connect(lambda t: self.goto(t - 5, t + 5))
        self.ecg.getViewBox().sigXRangeChanged.connect(self._range_changed)
        self.overview.navigate.connect(self.goto)
        self._display_changed(self.left.display_opts())

        # ---- engine warm-up (Numba compilation, cached on disk afterwards)
        self._warm = Worker(lambda worker: warmup(), "Preparing analysis engine", self)
        self._warm.done.connect(lambda _: self.msg.setText("Ready"))
        self._warm.failed.connect(lambda e: self.msg.setText("Engine warm-up failed (analysis will compile on first use)"))
        self.msg.setText("Preparing analysis engine (first start compiles the algorithm, ~20 s)…")
        self._warm.start()

    # ------------------------------------------------------------------ UI construction
    def _build_actions(self):
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        tb.setIconSize(QtCore.QSize(16, 16))
        m_file = self.menuBar().addMenu("&File")
        m_view = self.menuBar().addMenu("&View")
        m_nav = self.menuBar().addMenu("&Navigate")
        m_help = self.menuBar().addMenu("&Help")

        def act(text, slot, key=None, menu=None, toolbar=True, tip=None):
            a = QtGui.QAction(text, self)
            if key:
                a.setShortcut(QtGui.QKeySequence(key))
            a.triggered.connect(slot)
            if tip:
                a.setToolTip(tip)
            if menu is not None:
                menu.addAction(a)
            if toolbar:
                tb.addAction(a)
            return a

        self.a_open = act("Open…", self.open_dialog, "Ctrl+O", m_file)
        self.a_analyse = act("Analyse", self.analyse, "F5", m_file)
        self.a_export = act("Export HDF5…", self.export, "Ctrl+E", m_file)
        self.recent_menu = m_file.addMenu("Recent files")
        self._fill_recent()
        m_file.addSeparator()
        act("Quit", self.close, "Ctrl+Q", m_file, toolbar=False)
        tb.addSeparator()
        tb.addWidget(QtWidgets.QLabel(" Window "))
        self.win_group = QtGui.QActionGroup(self)
        self.win_actions = []
        for k, (name, sec) in enumerate(WINDOWS):
            a = QtGui.QAction(name, self)
            a.setCheckable(True)
            a.setShortcut(QtGui.QKeySequence(str(k + 1)))
            a.triggered.connect(lambda checked=False, s=sec: self.set_window(s))
            self.win_group.addAction(a)
            tb.addAction(a)
            m_view.addAction(a)
            self.win_actions.append(a)
        m_view.addSeparator()
        act("Fit amplitude", self.ecg.fit_y, "F", m_view, toolbar=False)
        tb.addSeparator()
        act("◀ Bad", lambda: self.jump_class(3, -1), "Ctrl+Left", m_nav, tip="Previous Bad episode")
        act("Bad ▶", lambda: self.jump_class(3, +1), "Ctrl+Right", m_nav, tip="Next Bad episode")
        act("◀ Medium", lambda: self.jump_class(2, -1), "Ctrl+Shift+Left", m_nav, toolbar=False)
        act("Medium ▶", lambda: self.jump_class(2, +1), "Ctrl+Shift+Right", m_nav, toolbar=False)
        act("◀ RR event", lambda: self.jump_rr(-1), "Alt+Left", m_nav, tip="Previous abnormal RR interval")
        act("RR event ▶", lambda: self.jump_rr(+1), "Alt+Right", m_nav, tip="Next abnormal RR interval")
        tb.addSeparator()
        act("Bookmark", self.add_bookmark, "Ctrl+B", m_nav, tip="Bookmark the centre of the view")
        # 0.7: CVDLINK logo in the upper right corner
        spacer = QtWidgets.QWidget()
        spacer.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
        spacer.setStyleSheet("background: transparent;")
        tb.addWidget(spacer)
        self.logo = self._logo_label(26)
        if self.logo is not None:
            tb.addWidget(self.logo)
        for key, fn in (("Left", lambda: self.scroll(-0.25)), ("Right", lambda: self.scroll(0.25)),
                        ("PgUp", lambda: self.scroll(-1)), ("PgDown", lambda: self.scroll(1)),
                        ("Home", lambda: self.goto_edge(0)), ("End", lambda: self.goto_edge(1)),
                        ("+", lambda: self.zoom(0.5)), ("-", lambda: self.zoom(2.0))):
            sc = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            sc.activated.connect(fn)
        act("About", self.about, None, m_help, toolbar=False)
        self._enable(False)

    def _logo_label(self, height: int):
        """CVDLINK logo on a white badge (the logo is dark green, so it needs a light background)."""
        pm = QtGui.QPixmap(str(LOGO_PATH))
        if pm.isNull():
            return None
        dpr = self.devicePixelRatioF()
        pm = pm.scaledToHeight(int(round(height * dpr)), QtCore.Qt.SmoothTransformation)
        pm.setDevicePixelRatio(dpr)
        lab = QtWidgets.QLabel()
        lab.setObjectName("logo")
        lab.setPixmap(pm)
        lab.setToolTip("CVDLINK")
        return lab

    def _enable(self, has_session: bool):
        for a in (self.a_analyse, self.a_export):
            a.setEnabled(has_session)

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in (self.settings.value("recent", []) or [])[:10]:
            a = self.recent_menu.addAction(p)
            a.triggered.connect(lambda checked=False, x=p: self.open_path(x))

    def _add_recent(self, p):
        r = [x for x in (self.settings.value("recent", []) or []) if x != p]
        self.settings.setValue("recent", [p] + r[:9])
        self._fill_recent()

    # ------------------------------------------------------------------ opening
    def open_dialog(self):
        start = self.settings.value("last_dir", "")
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open long ECG recording", start, SUPPORTED)
        if p:
            self.settings.setValue("last_dir", str(Path(p).parent))
            self.open_path(p)

    def open_path(self, path: str, lead_index: int | None = None):
        if self.worker is not None and self.worker.isRunning():
            return
        try:
            with open_recording(path) as r:
                info = r.info
                default = r.default_lead().index
        except Exception as e:  # noqa: BLE001
            QtWidgets.QMessageBox.critical(self, "Cannot open file", str(e))
            return
        if lead_index is None:
            if len(info.leads) == 1:
                lead_index = 0
            else:
                dlg = LeadDialog(info, default, self)
                if dlg.exec() != QtWidgets.QDialog.Accepted:
                    return
                lead_index = dlg.selected_index()
        self._add_recent(path)

        def job(worker):
            return Session.open(path, lead_index, progress=lambda f: worker.report(f), cancel=worker.is_cancelled)

        self._run(job, f"Reading and harmonizing {Path(path).name} to 500 Hz", self._opened)

    def change_lead(self):
        if self.session is not None:
            self.open_path(self.session.info.path)

    def _opened(self, s: Session):
        if self.session is not None:
            self.session.close()
        self.session = s
        self.left.set_session(s)
        for w in (self.overview, self.ecg, self.rr):
            w.set_session(s)
        self.right.set_session(s)
        self._enable(True)
        self.set_window(60, center=30)
        if s.has_results():
            self._results_ready()
            self.msg.setText(f"Loaded harmonized file with {len(s.beats):,} labelled beats.")
        else:
            self.analyse()

    # ------------------------------------------------------------------ analysis
    def analyse(self):
        s = self.session
        if s is None:
            return
        s.rules, s.smoothing = self.left.rules(), self.left.smooth.value()
        s.classifier = self.left.classifier_key()
        s.t_wave_rejection = self.left.tw.isChecked()

        def job(worker):
            s.analyse(progress=lambda f: worker.report(f), cancel=worker.is_cancelled)
            return s

        self._run(job, "Analysing beat quality", lambda _: self._results_ready())

    def _results_ready(self):
        s = self.session
        self.overview.refresh()
        self.ecg.schedule()
        self.rr.schedule()
        self.right.update_results()
        if not s.loaded_from_leh:
            self.msg.setText(f"Analysis complete: {len(s.beats):,} beats in {s.timings.get('analysis_s', 0):.1f} s "
                             f"(harmonization {s.timings.get('harmonize_s', 0):.1f} s).")

    def relabel(self, rules: dict, smoothing: int):
        s = self.session
        if s is None or not s.has_results():
            return
        t = QtCore.QElapsedTimer()
        t.start()
        s.relabel(rules, smoothing)
        self.overview.refresh()
        self.ecg.schedule()
        self.right.update_results()
        self.msg.setText(f"Relabelled {len(s.beats):,} beats in {t.elapsed()} ms "
                         f"(θh {rules['hf_noise_good']:.3f}, θc {rules['corr_full_good']:.2f}, θb {rules['lf_drift_good']:.2f}).")

    def change_tw(self, on: bool):
        s = self.session
        if s is None:
            return
        if s.loaded_from_leh and s.info.format == "LEH-1.0":
            self.msg.setText("T-wave rejection changed – re-analysing the harmonized signal.")
        self.analyse()

    def change_classifier(self, key: str):
        s = self.session
        if s is None or not s.has_results():
            return
        name = "LightGBM (BUT QDB model)" if key == "lgbm" else "rules"
        if key == "lgbm" and "w_flat" not in s.beats:
            QtWidgets.QMessageBox.warning(self, "LightGBM not possible",
                                          "The beat features needed by LightGBM are not in this file. Re-analyse the recording.")
            self.left.set_classifier(s.classifier)
            return

        def finished(_=None, ms=None):
            self.overview.refresh()
            self.ecg.schedule()
            self.right.update_results()
            self.msg.setText(f"Classifier: {name} – {len(s.beats):,} beats relabelled"
                             + (f" in {ms} ms." if ms is not None else "."))

        if key == "lgbm" and "p_good" not in s.beats:      # first use: ~2–3 s per 24 h, run in the background
            def job(worker):
                worker.report(0.3, "LightGBM: computing beat probabilities")
                s.relabel(classifier=key)
                return s
            self._run(job, "LightGBM: computing beat probabilities", finished)
            return
        t = QtCore.QElapsedTimer()
        t.start()
        s.relabel(classifier=key)
        finished(ms=t.elapsed())

    # ------------------------------------------------------------------ export
    def export(self):
        s = self.session
        if s is None or not s.has_results():
            return
        src = Path(s.info.path)
        dlg = ExportDialog(src.with_name(src.stem + "_harm.h5"), self)
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return
        path, opts = dlg.options()

        def job(worker):
            if not s.source_sha256:
                worker.report(0.0, "Computing source checksum")
                s.source_sha256 = ";".join(sha256_of(p) for p in source_files(s.info))
            out = write_leh(s, path, opts, progress=lambda f: worker.report(f, "Writing LEH-1.0 file"))
            return out, validate(str(out))

        def finished(res):
            out, problems = res
            if problems:
                QtWidgets.QMessageBox.warning(self, "Export finished with problems", "\n".join(problems))
            self.msg.setText(f"Exported {out.name} ({out.stat().st_size / 1e6:.1f} MB) – validated LEH-1.0."
                             if not problems else f"Exported {out.name} with validation problems.")

        self._run(job, "Exporting", finished)

    # ------------------------------------------------------------------ worker plumbing
    def _run(self, fn, stage, on_done):
        self.worker = Worker(fn, stage, self)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(on_done)
        self.worker.done.connect(self._idle)
        self.worker.failed.connect(self._failed)
        self.worker.cancelled.connect(lambda: (self._idle(), self.msg.setText("Cancelled.")))
        self.prog.setValue(0)
        self.prog.show()
        self.b_cancel.show()
        self.msg.setText(stage + "…")
        for a in (self.a_open, self.a_analyse, self.a_export):
            a.setEnabled(False)
        self.worker.start()

    def _progress(self, f, stage):
        self.prog.setValue(int(1000 * f))
        self.msg.setText(f"{stage}… {100 * f:.0f} %")

    def _idle(self, *a):
        self.prog.hide()
        self.b_cancel.hide()
        self.a_open.setEnabled(True)
        self._enable(self.session is not None)

    def _failed(self, err):
        self._idle()
        self.msg.setText("Error – see message.")
        QtWidgets.QMessageBox.critical(self, "Error", err[:4000])

    def _cancel(self):
        if self.worker is not None:
            self.worker.cancel()

    # ------------------------------------------------------------------ navigation
    def view(self):
        (x0, x1), _ = self.ecg.viewRange()
        return x0, x1

    def goto(self, x0, x1):
        if self.session is None:
            return
        d = self.session.duration_s
        w = x1 - x0
        if w >= d:
            x0, x1 = 0, d
        else:
            x0 = min(max(0.0, x0), d - w)
            x1 = x0 + w
        self.ecg.setXRange(x0, x1, padding=0)

    def set_window(self, sec, center=None):
        if self.session is None:
            return
        d = self.session.duration_s
        sec = d if sec is None else min(sec, d)
        if center is None:
            a, b = self.view()
            center = (a + b) / 2
        self.goto(center - sec / 2, center + sec / 2)
        self.ecg.fit_y()

    def scroll(self, frac):
        a, b = self.view()
        w = b - a
        self.goto(a + frac * w, b + frac * w)

    def zoom(self, factor):
        a, b = self.view()
        c, w = (a + b) / 2, (b - a) * factor
        self.goto(c - w / 2, c + w / 2)

    def goto_edge(self, end):
        a, b = self.view()
        w = b - a
        self.goto(self.session.duration_s - w if end else 0, (self.session.duration_s if end else w))

    def jump_class(self, cls, direction):
        s = self.session
        if s is None or not s.has_results():
            return
        seg = s.results.segments
        a, b = self.view()
        c = (a + b) / 2
        idx = np.flatnonzero(seg.cls == cls)
        if direction > 0:
            idx = idx[seg.start[idx] > c + 0.5]
            i = idx[0] if len(idx) else None
        else:
            idx = idx[seg.end[idx] < a - 0.5]
            i = idx[-1] if len(idx) else None
        if i is None:
            self.msg.setText(f"No further {'Bad' if cls == 3 else 'Medium'} episode in this direction.")
            return
        self._episode(seg.start[i], seg.end[i])

    def jump_rr(self, direction):
        s = self.session
        if s is None or not s.has_results():
            return
        t = s.beats.r_time_s.to_numpy()
        ev = s.results.rr
        idx = np.flatnonzero(ev.abnormal | ev.pause)
        a, b = self.view()
        c = (a + b) / 2
        sel = idx[t[idx] > c + 0.3] if direction > 0 else idx[t[idx] < c - 0.3]
        if not len(sel):
            self.msg.setText("No further abnormal RR interval in this direction.")
            return
        i = sel[0] if direction > 0 else sel[-1]
        w = min(b - a, 20)
        self.goto(t[i] - w / 2, t[i] + w / 2)
        self.ecg.fit_y()

    def _episode(self, t0, t1):
        dur = t1 - t0
        w = max(10.0, min(dur * 1.3 + 4, 3600))
        c = t0 + min(dur, w) / 2 if dur > w else (t0 + t1) / 2
        self.goto(c - w / 2, c + w / 2)
        self.ecg.fit_y()

    def add_bookmark(self):
        s = self.session
        if s is None:
            return
        a, b = self.view()
        c = (a + b) / 2
        text, ok = QtWidgets.QInputDialog.getText(self, "Bookmark", f"Note for {fmt_hms(c)}:")
        if ok:
            s.bookmarks.append((c, text))
            self.left.set_bookmarks(s)

    def _range_changed(self, *a):
        s = self.session
        if s is None:
            return
        x0, x1 = self.view()
        self.overview.show_view(x0, x1)
        w = x1 - x0
        for act, (name, sec) in zip(self.win_actions, WINDOWS):
            act.setChecked(bool((sec is not None and abs(sec - w) / sec < 0.02) or (sec is None and abs(w - s.duration_s) < 1)))
        st = s.info.start_time
        lab = lambda t: (st + __import__("datetime").timedelta(seconds=t)).strftime("%Y-%m-%d %H:%M:%S") if st else fmt_hms(t)
        self.view_label.setText(f"Lead {s.lead.name} · {lab(max(0, x0))} – {lab(min(x1, s.duration_s))} "
                                f"({fmt_hms(w) if w >= 60 else f'{w:.1f} s'}) · wheel = zoom, drag = pan, "
                                f"hover a beat for details, double-click = 10 s at that time")
        QtCore.QTimer.singleShot(30, lambda: self.pos_label.setText(f"redraw {self.ecg.last_draw_ms} ms "))

    def _display_changed(self, opts):
        self.ecg.opts.update(opts)
        self.ecg.schedule()

    # ------------------------------------------------------------------ misc
    def about(self):
        from .about import AboutDialog
        AboutDialog(self.left.classifier_key(), self).exec()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if urls:
            self.open_path(urls[0].toLocalFile())

    def closeEvent(self, e):
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(5000)
        if self._warm.isRunning():
            self._warm.wait(30000)
        if self.session is not None:
            self.session.close()
        super().closeEvent(e)

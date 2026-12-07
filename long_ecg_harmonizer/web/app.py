"""Browser front end with the features of the desktop application (gui/main_window.py, gui/panels.py,
gui/dialogs.py, gui/about.py), built with Panel/Bokeh on the same GUI-independent core.

Panel serves one App per browser tab. Long tasks (harmonization, analysis, LightGBM, export) run in a
background thread; a periodic server callback applies their progress and results, redraws the plots
after the visible range changed, and updates the beat inspector for the beat under the mouse.
"""
from __future__ import annotations

import threading
import time
import traceback
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import panel as pn
from bokeh.events import DoubleTap, MouseMove, Tap

from .. import __version__
from ..core import lgbm
from ..core.harmonize import Cancelled
from ..core.results import episodes
from ..core.session import TUNED_RULES, Session, sha256_of, source_files
from ..ecgquality import VERSION as ALG_VERSION
from ..export.hdf5_writer import ExportOptions, unique_path, write_leh
from ..export.schema import R_NO_BEATS, SCHEMA
from ..export.validator import validate
from ..io import open_recording
from .common import (BAD, BORDER, COLORS, EPISODE_FILTERS, GOOD, GRID_B, GRID_C, GRID_H, MEDIUM, MUTED, NAMES,
                     RESOURCES, SETTINGS, SUPPORTED_TEXT, TEAL, TEAL_DARK, WARM, WINDOWS, clock, data_dir,
                     eu_flag_svg, find_recordings, fmt_dur, fmt_hms, inside, reasons_text, warmup)
from .keys import HELP, KeyListener
from .plots import Plots

pn.extension("tabulator", notifications=True)

PROJECT_URL = "https://cvdlink-project.eu/"
REPO_URL = "https://github.com/vaimaro/Long-ECG-Harmonizer"
MAINTAINER = ("Emilis Vitkauskas", "emilis.vitkauskas@ktu.lt")
GRANT = "101137278"
WARMING = "Preparing analysis engine (first start compiles the algorithm, ~20 s)…"

CARD = {"background": "white", "border": f"1px solid {BORDER}", "border-radius": "6px", "padding": "4px 6px"}
RAW_CSS = """
#pn-Modal .pn-modal-content { width: min(860px, 94vw) !important; max-height: 90vh; overflow: auto; }
"""


def card_title(text: str) -> pn.pane.HTML:
    return pn.pane.HTML(f"<div style='font-weight:600;color:{TEAL};font-size:14px'>{text}</div>",
                        margin=(6, 10, 2, 10))


def card(title: str, *objs, **kw) -> pn.Column:
    return pn.Column(card_title(title), *objs, styles=CARD, sizing_mode="stretch_width", margin=(0, 0, 10, 0), **kw)


def table(items) -> str:
    """Two-column key/value table; an optional third item per row is a hover tooltip."""
    rows = []
    for it in items:
        k, v, tip = (tuple(it) + ("",))[:3]
        title = f' title="{tip}"' if tip else ""
        rows.append(f"<tr><td style='color:{MUTED};padding:1px 0;white-space:nowrap'{title}>{k}</td>"
                    f"<td style='text-align:right;padding:1px 0 1px 10px'>{v}</td></tr>")
    return f"<table style='width:100%;font-size:13px;border-collapse:collapse'>{''.join(rows)}</table>"


def dot(cls: int) -> str:
    return f"<span style='color:{COLORS[cls]}'>●</span> {NAMES[cls]}"


class App:
    def __init__(self):
        self.root = data_dir()
        self.session: Session | None = None
        self.job: dict | None = None
        self.dirty = False
        self.hover_x: float | None = None
        self._hover_done: float | None = None
        self._syncing = False
        self._win_active = -1
        self._pending_lead_path: Path | None = None
        self.plots = Plots()
        self._build_widgets()
        self._build_dialog_widgets()
        self.template = self._build_template()
        self._wire_plots()
        self._enable()
        self._say(WARMING if not WARM.is_set() else "Ready")

    # ================================================================== construction
    def _build_widgets(self):
        W = pn.widgets
        full = dict(sizing_mode="stretch_width")
        # ---- left: recording
        self.rec_info = pn.pane.HTML("", **full, margin=(0, 10))
        self.open_btn = W.Button(name="Open…", button_type="primary", **full)
        self.lead_btn = W.Button(name="Change lead…", button_type="primary", button_style="outline", **full)
        # ---- left: analysis
        clf_opts = {"Rules (tuned)": "rules", "LightGBM (BUT QDB)": "lgbm"}
        disabled = [] if lgbm.available() else ["lgbm"]
        m = lgbm.meta() if lgbm.available() else {}
        self.classifier = W.Select(
            name="Classifier", options=clf_opts, value="rules", disabled_options=disabled, **full,
            description=("Rules: transparent rules; thresholds tuned on BUT QDB (leave-one-subject-out). "
                         + (f"LightGBM: {m.get('name', '')}, trained on {m.get('n_train_beats', 0):,} beats; "
                            f"{m.get('expected_performance', '')}" if m else "LightGBM: model or package missing.")))
        self.smoothing = W.IntInput(name="Median smoothing (beats)", start=1, end=15, step=2, value=5, **full)
        self.t_wave = W.Checkbox(name="T-wave rejection in R-peak detection", value=True)
        self.t_wave_tip = W.TooltipIcon(value=(
            "Rejects detections within 450 ms of a beat whose slope is < 50 % of that beat's slope "
            "(Pan & Tompkins T-wave rule). Off = original detector of paper v44 / app 0.4. "
            "Changing it re-analyses the recording."))
        self.thr_caption = pn.pane.Markdown("Good-quality thresholds (live relabel)", margin=(4, 10, 0, 10),
                                            styles={"color": MUTED, "font-weight": "600"})
        self.th_h = W.DiscreteSlider(name="HF noise θh ≤", options=GRID_H, value=TUNED_RULES["hf_noise_good"], **full)
        self.th_c = W.DiscreteSlider(name="Template corr θc ≥", options=GRID_C, value=TUNED_RULES["corr_full_good"],
                                     **full)
        self.th_b = W.DiscreteSlider(name="Baseline drift θb ≤", options=GRID_B, value=TUNED_RULES["lf_drift_good"],
                                     **full)
        self.reset_btn = W.Button(name="Reset to BUT QDB", button_type="primary", button_style="outline", **full)
        self.reanalyse_btn = W.Button(name="Re-analyse", button_type="primary", **full)
        # ---- left: display
        self.shading = W.Checkbox(name="Quality shading", value=True)
        self.chips = W.Checkbox(name="Beat chips (G/M/B)", value=True)
        self.baseline = W.Checkbox(name="Baseline removal (display only)", value=True)
        self.notch = W.Select(name="Mains notch", options={"off": 0, "50 Hz": 50, "60 Hz": 60}, value=50, **full)
        # ---- left: bookmarks
        self.bookmarks = W.Tabulator(self._no_bookmarks(), hidden_columns=["t"],
                                     show_index=False, disabled=True, height=150, layout="fit_columns",
                                     selectable=False, theme="simple", widths={"time": 76}, **full,
                                     titles={"time": "Time", "note": "Note"})
        self.bm_hint = pn.pane.Markdown("Click a bookmark to go there. Add one with **Bookmark** (Ctrl+B).",
                                        styles={"color": MUTED, "font-size": "12px"}, margin=(0, 10))

        # ---- toolbar
        tb = dict(button_type="primary", button_style="outline", height=32, margin=(4, 2), align="center")
        self.tb_open = W.Button(name="Open…", width=72, **{**tb, "button_style": "solid"})
        self.tb_analyse = W.Button(name="Analyse", width=78, **{**tb, "button_style": "solid"})
        self.tb_export = W.Button(name="Export HDF5…", width=116, **{**tb, "button_style": "solid"})
        self.win_btns = [W.Button(name=n, width=58, **tb) for n, _ in WINDOWS]
        self.nav_btns = {k: W.Button(name=n, width=w, **tb, description=d) for k, n, w, d in (
            ("bad-", "◀ Bad", 70, "Previous Bad episode (Ctrl+←)"), ("bad+", "Bad ▶", 70, "Next Bad episode (Ctrl+→)"),
            ("rr-", "◀ RR event", 96, "Previous abnormal RR interval (Alt+←)"),
            ("rr+", "RR event ▶", 96, "Next abnormal RR interval (Alt+→)"))}
        self.bm_btn = W.Button(name="Bookmark", width=92, **tb, description="Bookmark the centre of the view (Ctrl+B)")

        # ---- header menus
        mb = dict(button_type="primary", button_style="solid", margin=(0, 2), align="center", width=96)
        self.m_file = W.MenuButton(name="File", **mb)
        self.m_view = W.MenuButton(name="View", items=[(n, f"win{k}") for k, (n, _) in enumerate(WINDOWS)]
                                   + [None, ("Fit amplitude   F", "fit")], **mb)
        self.m_nav = W.MenuButton(name="Navigate", items=[
            ("◀ Bad   Ctrl+←", "bad-"), ("Bad ▶   Ctrl+→", "bad+"), ("◀ Medium   Ctrl+Shift+←", "medium-"),
            ("Medium ▶   Ctrl+Shift+→", "medium+"), ("◀ RR event   Alt+←", "rr-"), ("RR event ▶   Alt+→", "rr+"),
            None, ("Bookmark   Ctrl+B", "bookmark")], **mb)
        self.m_help = W.MenuButton(name="Help", items=[("Keyboard shortcuts", "keys"), ("About", "about")], **mb)
        self._fill_recent()

        # ---- status bar
        self.status = pn.pane.Markdown("", sizing_mode="stretch_width", margin=(0, 10), align="center",
                                       styles={"color": TEAL_DARK})
        self.pos_label = pn.pane.Markdown("", margin=(0, 10), align="center", styles={"color": MUTED})
        self.progress = pn.indicators.Progress(value=0, max=1000, visible=False, width=240, align="center",
                                               bar_color="primary")
        self.cancel_btn = W.Button(name="Cancel", button_type="danger", button_style="outline", visible=False,
                                   width=90, align="center")
        self.view_label = pn.pane.Markdown(
            "Open a recording (File ▸ Open, Ctrl+O, or drag files onto the Open dialog).",
            styles={"color": MUTED}, margin=(0, 10), sizing_mode="stretch_width")

        # ---- right panel
        self.meta = pn.pane.HTML("", **full, margin=(0, 10, 6, 10))
        self.quality = pn.pane.HTML("", **full, margin=(0, 10, 6, 10))
        self.ins_head = pn.pane.HTML("Hover a beat in the ECG view", **full, margin=(0, 10),
                                     styles={"font-size": "13px"})
        self.ins_table = pn.pane.HTML("", **full, margin=(0, 10))
        self.tpl_caption = pn.pane.HTML("Beat (colour) vs. its cluster template (grey), normalised", margin=(4, 10, 0, 10),
                                        styles={"color": MUTED, "font-size": "12px"})
        self.ep_filter = W.Select(options={n: k for k, (n, _, _) in enumerate(EPISODE_FILTERS)}, value=0,
                                  **full, margin=(0, 10))
        self.ep_table = W.Tabulator(self._no_episodes(), hidden_columns=["t0", "t1"], show_index=False,
                                    disabled=True, height=260, layout="fit_columns", selectable=False,
                                    theme="simple", formatters={"Class": {"type": "html"}},
                                    widths={"Start": 72, "Duration": 70, "Class": 64}, **full, margin=(4, 10),
                                    configuration={"columnDefaults": {"headerSort": False}})
        self.ep_count = pn.pane.HTML("", styles={"color": MUTED, "font-size": "12px"}, margin=(0, 10, 6, 10))

        # ---- wiring
        self.open_btn.on_click(lambda e: self.open_dialog())
        self.tb_open.on_click(lambda e: self.open_dialog())
        self.lead_btn.on_click(lambda e: self.change_lead())
        self.tb_analyse.on_click(lambda e: self.analyse())
        self.reanalyse_btn.on_click(lambda e: self.analyse())
        self.tb_export.on_click(lambda e: self.export_dialog())
        self.cancel_btn.on_click(lambda e: self.job and self.job.update(cancel=True))
        for w in (self.th_h, self.th_c, self.th_b, self.smoothing):
            w.param.watch(self._rules_changed, "value")
        self.reset_btn.on_click(lambda e: self.reset_rules())
        self.classifier.param.watch(self._classifier_changed, "value")
        self.t_wave.param.watch(self._t_wave_changed, "value")
        for w in (self.shading, self.chips, self.baseline, self.notch):
            w.param.watch(lambda e: self._mark_dirty(), "value")
        for k, (b, (_, sec)) in enumerate(zip(self.win_btns, WINDOWS)):
            b.on_click(lambda e, sec=sec: self.set_window(sec))
        for k, b in self.nav_btns.items():
            b.on_click(lambda e, k=k: self.shortcut(k))
        self.bm_btn.on_click(lambda e: self.bookmark_dialog())
        for m in (self.m_file, self.m_view, self.m_nav, self.m_help):
            m.on_click(lambda e: self.shortcut(e.new))
        self.ep_filter.param.watch(lambda e: self.fill_episodes(), "value")
        self.ep_table.on_click(self._episode_clicked)
        self.bookmarks.on_click(self._bookmark_clicked)

    def _build_dialog_widgets(self):
        W = pn.widgets
        self.modal_body = pn.Column(sizing_mode="stretch_width")
        # open dialog
        self.files = W.Tabulator(pd.DataFrame(find_recordings(self.root) or [], columns=["file", "size_mb", "modified"]),
                                 show_index=False, disabled=True, selectable=1, height=260, layout="fit_columns",
                                 theme="simple", sizing_mode="stretch_width",
                                 titles={"file": "File", "size_mb": "MB", "modified": "Modified"},
                                 widths={"size_mb": 70, "modified": 140},
                                 header_filters={"file": {"type": "input", "func": "like", "placeholder": "filter"}})
        self.files.param.watch(lambda e: self._file_selected(), "selection")
        self.refresh_btn = W.Button(name="Refresh list", button_type="primary", button_style="outline", width=120)
        self.refresh_btn.on_click(lambda e: self._refresh_files())
        self.dropper = W.FileDropper(multiple=True, max_file_size="2000MB", max_total_file_size="4000MB",
                                     chunk_size=8_000_000,
                                     sizing_mode="stretch_width", height=110,
                                     layout="compact")
        self.dropper.param.watch(self._uploaded, "value")
        self.lead_head = pn.pane.HTML("", sizing_mode="stretch_width")
        self.leads = W.Tabulator(pd.DataFrame(columns=["Lead", "Sampling", "Duration", "Unit", "Type"]),
                                 show_index=False, disabled=True, selectable=1, height=170, layout="fit_columns",
                                 theme="simple", sizing_mode="stretch_width")
        self.open_go = W.Button(name="Open and analyse", button_type="primary", width=170)
        self.open_go.on_click(lambda e: self._open_from_dialog())
        self.dlg_cancel = W.Button(name="Cancel", button_type="primary", button_style="outline", width=100)
        self.dlg_cancel.on_click(lambda e: self.template.close_modal())
        # export dialog
        self.ex_path = W.TextInput(name="Output file (in the data folder)", sizing_mode="stretch_width")
        self.ex_sqi = W.Checkbox(name="Beat SQIs (26 features; needed to re-tune thresholds after reopening)",
                                 value=True)
        self.ex_pyr = W.Checkbox(name="Display pyramid (fast reopening)", value=True)
        self.ex_pseudo = W.Checkbox(name="Pseudonymise subject ID and source file name", value=True)
        self.ex_shift = W.IntInput(name="Shift dates by (days)", value=0, start=-36500, end=36500, width=200)
        self.ex_go = W.Button(name="Export", button_type="primary", width=120)
        self.ex_go.on_click(lambda e: self._export_from_dialog())
        # bookmark dialog
        self.bm_note = W.TextInput(name="Note", sizing_mode="stretch_width")
        self.bm_go = W.Button(name="OK", button_type="primary", width=100)
        self.bm_go.on_click(lambda e: self._bookmark_from_dialog())

    def _build_template(self):
        side = [
            card("Recording", self.rec_info, pn.Row(self.open_btn, self.lead_btn, sizing_mode="stretch_width")),
            card("Analysis", self.classifier, self.smoothing, pn.Row(self.t_wave, self.t_wave_tip),
                 self.thr_caption, self.th_h, self.th_c, self.th_b,
                 pn.Row(self.reset_btn, self.reanalyse_btn, sizing_mode="stretch_width")),
            card("Display", self.shading, self.chips, self.baseline, self.notch),
            card("Bookmarks", self.bookmarks, self.bm_hint),
        ]
        statusbar = pn.Row(self.status, self.pos_label, self.progress, self.cancel_btn, sizing_mode="stretch_width",
                           styles={"background": "#eaf3f4", "border-radius": "6px"}, margin=(0, 5, 6, 5))
        sep = dict(margin=(0, 4, 0, 10), align="center", styles={"color": MUTED, "font-weight": "600"})
        toolbar = pn.Column(
            pn.Row(self.tb_open, self.tb_analyse, self.tb_export, pn.pane.Markdown("Window", **sep), *self.win_btns),
            pn.Row(pn.pane.Markdown("Jump", **{**sep, "margin": (0, 4, 0, 4)}), *self.nav_btns.values(),
                   pn.Spacer(width=12), self.bm_btn),
            sizing_mode="stretch_width", margin=(0, 0, 4, 0))
        self.keys = KeyListener(self.shortcut)
        plots = pn.Column(
            statusbar, toolbar, self.view_label,
            pn.pane.Bokeh(self.plots.ov, sizing_mode="stretch_width"),
            pn.pane.Bokeh(self.plots.ecg, sizing_mode="stretch_width"),
            pn.pane.Markdown("**R-peak information**", margin=(0, 10)),
            pn.pane.Bokeh(self.plots.rr, sizing_mode="stretch_width"),
            self.keys, sizing_mode="stretch_width")
        right = pn.Column(
            card("Metadata", self.meta),
            card("Signal quality – whole recording", self.quality),
            card("Beat inspector", self.ins_head, self.ins_table, self.tpl_caption,
                 pn.pane.Bokeh(self.plots.tpl, sizing_mode="stretch_width", margin=(0, 10, 8, 10))),
            card("Episodes", self.ep_filter, self.ep_table, self.ep_count),
            width=340)
        logo = pn.pane.HTML("<a href='https://cvdlink-project.eu/' target='_blank' title='CVDLINK'>"
                            "<img src='/resources/cvdlink_logo.png' style='height:28px;display:block;"
                            "background:white;border-radius:6px;padding:3px 8px'></a>", align="center",
                            margin=(0, 12))
        header = pn.Row(self.m_file, self.m_view, self.m_nav, self.m_help, pn.HSpacer(), logo,
                        sizing_mode="stretch_width", align="center")
        tmpl = pn.template.FastListTemplate(
            title=f"Long ECG Harmonizer {__version__}", sidebar=side, sidebar_width=330,
            main=[pn.Row(plots, right, sizing_mode="stretch_width")], header=[header],
            modal=[self.modal_body], header_background=TEAL, accent_base_color=TEAL, theme_toggle=False,
            favicon="/resources/lotus_icon.png", logo="/resources/lotus_icon.png", main_layout=None,
            raw_css=[RAW_CSS])
        self._update_left()
        self._update_right()
        return tmpl

    def _wire_plots(self):
        p = self.plots
        p.xr.on_change("start", lambda a, o, n: self._mark_dirty())
        p.xr.on_change("end", lambda a, o, n: self._mark_dirty())
        p.ecg.on_event(MouseMove, lambda e: setattr(self, "hover_x", e.x))
        p.ecg.on_event(DoubleTap, lambda e: self.goto(e.x - 5, e.x + 5))
        p.ov.on_event(Tap, self._overview_clicked)

    # ================================================================== small helpers
    def _say(self, text: str, error: bool = False):
        self.status.object = text
        if error and pn.state.notifications is not None:
            pn.state.notifications.error(text.split("\n")[0][:300], duration=10000)

    def _warn(self, text: str):
        self._say(text)
        if pn.state.notifications is not None:
            pn.state.notifications.warning(text, duration=8000)

    def _mark_dirty(self):
        self.dirty = True

    def _busy(self) -> bool:
        return self.job is not None

    def _enable(self):
        busy, s = self._busy(), self.session
        has = s is not None
        res = has and s.has_results()
        for w in (self.open_btn, self.tb_open, self.open_go):
            w.disabled = busy
        for w in (self.tb_analyse, self.reanalyse_btn):
            w.disabled = busy or not has
        self.tb_export.disabled = self.ex_go.disabled = busy or not res
        self.lead_btn.disabled = busy or not has or s.info.format == "LEH-1.0"
        self.classifier.disabled = self.t_wave.disabled = self.smoothing.disabled = busy
        rules = self.classifier.value == "rules"
        for w in (self.th_h, self.th_c, self.th_b):
            w.disabled = busy or not rules
        self.cancel_btn.visible = self.progress.visible = busy
        for b in self.win_btns + list(self.nav_btns.values()) + [self.bm_btn]:
            b.disabled = not has

    def _fill_recent(self):
        recent = SETTINGS.recent()
        items = [("Open…   Ctrl+O", "open"), ("Analyse   F5", "analyse"), ("Export HDF5…   Ctrl+E", "export")]
        if recent:
            items += [None] + [(f"Recent: {r}", f"recent:{r}") for r in recent]
        self.m_file.items = items

    # ================================================================== background jobs
    def _run(self, stage: str, fn, on_done):
        if self._busy():
            return
        job = dict(f=0.0, stage=stage, result=None, error=None, cancel=False, done=False, on_done=on_done)

        def report(f, st=None):
            job["f"] = float(f)
            if st:
                job["stage"] = st

        def target():
            try:
                job["result"] = fn(report, lambda: job["cancel"])
            except Cancelled:
                job["cancel"] = True
            except Exception as ex:  # noqa: BLE001
                traceback.print_exc()
                job["error"] = f"{type(ex).__name__}: {ex}"
            finally:
                job["done"] = True

        self.job = job
        self.progress.value = 0
        self._say(stage + "…")
        self._enable()
        threading.Thread(target=target, daemon=True).start()

    def tick(self):
        """Periodic server callback (every 120 ms)."""
        job = self.job
        if job is not None:
            self.progress.value = int(1000 * min(1.0, job["f"]))
            if not job["done"]:
                self.status.object = f"{job['stage']}… {100 * job['f']:.0f} %"
            else:
                self.job = None
                self._enable()
                if job["cancel"]:
                    self._say("Cancelled.")
                elif job["error"]:
                    self._say("Error: " + job["error"], error=True)
                else:
                    try:
                        job["on_done"](job["result"])
                    except Exception as ex:  # noqa: BLE001
                        traceback.print_exc()
                        self._say(f"Error: {type(ex).__name__}: {ex}", error=True)
                self._enable()
        elif self.status.object == WARMING and WARM.is_set():
            self._say("Ready")
        if self.dirty and self.session is not None:
            self.dirty = False
            try:
                self.plots.draw(self.session, self._display_opts())
                self._range_changed()
            except Exception:  # noqa: BLE001 - never stop the periodic callback
                traceback.print_exc()
        if self.hover_x is not None and self.hover_x != self._hover_done:
            self._hover_done = self.hover_x
            i = self.plots.nearest_beat(self.session, self.hover_x)
            if i >= 0:
                try:
                    self.show_beat(i)
                except Exception:  # noqa: BLE001
                    traceback.print_exc()

    def _display_opts(self) -> dict:
        return dict(shading=self.shading.value, chips=self.chips.value, baseline=self.baseline.value,
                    notch=int(self.notch.value or 0))

    # ================================================================== shortcuts and menus
    def shortcut(self, action: str):
        if action is None:
            return
        if action.startswith("recent:"):
            self.open_path(action[7:])
            return
        if action.startswith("win"):
            self.set_window(WINDOWS[int(action[3:])][1])
            return
        nav = {"bad-": lambda: self.jump_class(3, -1), "bad+": lambda: self.jump_class(3, 1),
               "medium-": lambda: self.jump_class(2, -1), "medium+": lambda: self.jump_class(2, 1),
               "rr-": lambda: self.jump_rr(-1), "rr+": lambda: self.jump_rr(1),
               "left": lambda: self.scroll(-0.25), "right": lambda: self.scroll(0.25),
               "pgup": lambda: self.scroll(-1), "pgdown": lambda: self.scroll(1),
               "home": lambda: self.goto_edge(0), "end": lambda: self.goto_edge(1),
               "zoomin": lambda: self.zoom(0.5), "zoomout": lambda: self.zoom(2.0), "fit": self.fit_y,
               "open": self.open_dialog, "analyse": self.analyse, "export": self.export_dialog,
               "bookmark": self.bookmark_dialog, "about": self.about_dialog, "keys": self.keys_dialog}
        fn = nav.get(action)
        if fn is not None:
            fn()

    # ================================================================== opening
    def _dialog(self, title: str, *objs):
        head = pn.pane.HTML(f"<div style='font-size:17px;font-weight:600;color:{TEAL_DARK}'>{title}</div>",
                            margin=(0, 5, 8, 5))
        self.modal_body.objects = [head, *objs]
        self.template.open_modal()

    def _refresh_files(self, select: str | None = None):
        rows = find_recordings(self.root)
        df = pd.DataFrame(rows, columns=["file", "size_mb", "modified"])
        self.files.value = df
        if select is not None and select in set(df.file):
            self.files.selection = [int(np.flatnonzero(df.file.to_numpy() == select)[0])]

    def open_dialog(self):
        if self._busy():
            return
        self._refresh_files(select=self._current_rel())
        self._file_selected()
        empty = len(self.files.value) == 0
        self._dialog(
            "Open long ECG recording",
            pn.pane.HTML(f"<span style='color:{MUTED}'>Recordings in the data folder ({SUPPORTED_TEXT}). "
                         "Select one, then a lead. To add files, drop them below (WFDB: drop the .hea and "
                         "the .dat together); they are copied to <b>uploads/</b> in the data folder.</span>"
                         + ("<br><b>No recordings found yet.</b>" if empty else "")),
            self.files, pn.Row(self.refresh_btn), self.dropper,
            self.lead_head, self.leads,
            pn.Row(pn.HSpacer(), self.dlg_cancel, self.open_go))

    def change_lead(self):
        s = self.session
        if s is None or self._busy():
            return
        self._pending_lead_path = Path(s.info.path)
        self._fill_leads(self._pending_lead_path, select=s.lead.index)
        self._dialog("Select ECG lead", self.lead_head, self.leads, pn.Row(pn.HSpacer(), self.dlg_cancel, self.open_go))

    def _current_rel(self) -> str | None:
        if self.session is None:
            return None
        try:
            return str(Path(self.session.info.path).relative_to(self.root)).replace("\\", "/")
        except ValueError:
            return None

    def _file_selected(self):
        sel = self.files.selection
        df = self.files.value
        self._pending_lead_path = None
        if not sel or len(df) == 0 or sel[0] >= len(df):
            self.lead_head.object = f"<span style='color:{MUTED}'>Select a recording above.</span>"
            self.leads.value = pd.DataFrame(columns=["Lead", "Sampling", "Duration", "Unit", "Type"])
            self.open_go.disabled = True
            return
        self._pending_lead_path = self.root / df.file.iloc[sel[0]]
        self._fill_leads(self._pending_lead_path)

    def _fill_leads(self, path: Path, select: int | None = None):
        try:
            with open_recording(path) as r:
                info = r.info
                default = r.default_lead().index if select is None else select
        except Exception as ex:  # noqa: BLE001
            self.lead_head.object = f"<span style='color:{BAD}'>Cannot open {path.name}: {ex}</span>"
            self.leads.value = pd.DataFrame(columns=["Lead", "Sampling", "Duration", "Unit", "Type"])
            self.open_go.disabled = True
            return
        self.lead_head.object = (
            f"<b>{path.name}</b> &nbsp;·&nbsp; {info.format}"
            + (f" &nbsp;·&nbsp; start {info.start_time:%Y-%m-%d %H:%M:%S}" if info.start_time else "")
            + f"<br><span style='color:{MUTED}'>Select the ECG lead to analyse. It is resampled to 500 Hz "
              "for analysis and export.</span>")
        self.leads.value = pd.DataFrame([dict(Lead=l.name, Sampling=f"{l.fs:g} Hz", Duration=fmt_dur(l.duration_s),
                                              Unit=l.unit, Type="ECG" if l.is_ecg else "other") for l in info.leads])
        self.leads.selection = [int(default)]
        self.open_go.disabled = self._busy()

    def _uploaded(self, e):
        files = e.new or {}
        if not files:
            return
        up = self.root / "uploads"
        try:
            up.mkdir(parents=True, exist_ok=True)
            first = None
            for name, data in files.items():
                p = up / Path(name).name
                p.write_bytes(data if isinstance(data, (bytes, bytearray)) else str(data).encode())
                if first is None or p.suffix.lower() == ".hea":
                    first = p
        except OSError as ex:
            self._say(f"Upload failed: {ex}", error=True)
            return
        if first is not None and first.suffix.lower() == ".dat":
            first = first.with_suffix(".hea")
        rel = str(first.relative_to(self.root)).replace("\\", "/") if first else None
        self._refresh_files(select=rel)
        self._file_selected()
        self._say(f"Uploaded {len(files)} file(s) to uploads/.")

    def _open_from_dialog(self):
        path = self._pending_lead_path
        sel = self.leads.selection
        if path is None or not sel:
            return
        self.template.close_modal()
        self.open_path(str(path.relative_to(self.root)).replace("\\", "/") if inside(self.root, path) else str(path),
                       int(sel[0]))

    def open_path(self, rel: str, lead_index: int | None = None):
        if self._busy():
            return
        path = self.root / rel
        if not inside(self.root, path) or not path.exists():
            self._warn(f"Cannot open {rel}: not found in the data folder.")
            return
        try:
            with open_recording(path) as r:
                info = r.info
                default = r.default_lead().index
        except Exception as ex:  # noqa: BLE001
            self._say(f"Cannot open file: {ex}", error=True)
            return
        if lead_index is None:
            if len(info.leads) == 1:
                lead_index = 0
            else:                                   # several leads: ask, as the desktop lead dialog does
                self._pending_lead_path = path
                self._fill_leads(path, select=default)
                self._dialog("Select ECG lead", self.lead_head, self.leads,
                             pn.Row(pn.HSpacer(), self.dlg_cancel, self.open_go))
                return
        SETTINGS.add_recent(rel)
        self._fill_recent()

        def job(report, cancel):
            return Session.open(str(path), lead_index, progress=report, cancel=cancel)

        self._run(f"Reading and harmonizing {path.name} to 500 Hz", job, self._opened)

    def _opened(self, s: Session):
        if self.session is not None:
            self.session.close()
        self.session = s
        self.plots.set_session(s)
        self._sync_controls()
        self._update_left()
        self._update_right()
        self._fill_bookmarks()
        self.ins_head.object = "Hover a beat in the ECG view"
        self.ins_table.object = ""
        self._enable()
        self.set_window(60, center=30)
        self.plots.draw_overview(s)
        if s.has_results():
            self._results_ready()
            self._say(f"Loaded harmonized file with {len(s.beats):,} labelled beats.")
        else:
            self.analyse(_after_open=True)

    def _sync_controls(self):
        s = self.session
        self._syncing = True
        try:
            self.th_h.value = min(GRID_H, key=lambda v: abs(v - s.rules.get("hf_noise_good", TUNED_RULES["hf_noise_good"])))
            self.th_c.value = min(GRID_C, key=lambda v: abs(v - s.rules.get("corr_full_good", TUNED_RULES["corr_full_good"])))
            self.th_b.value = min(GRID_B, key=lambda v: abs(v - s.rules.get("lf_drift_good", TUNED_RULES["lf_drift_good"])))
            self.smoothing.value = int(s.smoothing)
            self.classifier.value = s.classifier
            self.t_wave.value = bool(s.t_wave_rejection)
            self._thr_caption()
        finally:
            self._syncing = False

    # ================================================================== analysis
    def analyse(self, _after_open: bool = False):
        s = self.session
        if s is None or self._busy():
            return
        s.rules = {**s.rules, **self._rules()}
        s.smoothing = int(self.smoothing.value)
        s.classifier = self.classifier.value
        s.t_wave_rejection = bool(self.t_wave.value)

        def job(report, cancel):
            s.analyse(progress=report, cancel=cancel)
            return s

        self._run("Analysing beat quality", job, lambda _: self._results_ready())

    def _results_ready(self):
        s = self.session
        self.plots.draw_overview(s)
        self.dirty = True
        self._update_right()
        self._enable()
        if not s.loaded_from_leh:
            self._say(f"Analysis complete: {len(s.beats):,} beats in {s.timings.get('analysis_s', 0):.1f} s "
                      f"(harmonization {s.timings.get('harmonize_s', 0):.1f} s).")

    def _rules(self) -> dict:
        return dict(hf_noise_good=self.th_h.value, corr_full_good=self.th_c.value, lf_drift_good=self.th_b.value)

    def _rules_changed(self, *e):
        s = self.session
        if self._syncing or s is None or not s.has_results() or self._busy():
            return
        t0 = time.perf_counter()
        r = self._rules()
        s.relabel(r, int(self.smoothing.value))
        ms = 1000 * (time.perf_counter() - t0)
        self.plots.draw_overview(s)
        self.dirty = True
        self._update_right()
        self._say(f"Relabelled {len(s.beats):,} beats in {ms:.0f} ms "
                  f"(θh {r['hf_noise_good']:.3f}, θc {r['corr_full_good']:.2f}, θb {r['lf_drift_good']:.2f}).")

    def reset_rules(self):
        self._syncing = True
        self.th_h.value, self.th_c.value = TUNED_RULES["hf_noise_good"], TUNED_RULES["corr_full_good"]
        self.th_b.value, self.smoothing.value = TUNED_RULES["lf_drift_good"], 5
        self._syncing = False
        self._rules_changed()

    def _thr_caption(self):
        rules = self.classifier.value == "rules"
        self.thr_caption.object = ("Good-quality thresholds (live relabel)" if rules
                                   else "Thresholds apply to the rules only")
        self._enable()

    def _classifier_changed(self, e):
        self._thr_caption()
        s = self.session
        if self._syncing or s is None or not s.has_results():
            return
        key = e.new
        name = "LightGBM (BUT QDB model)" if key == "lgbm" else "rules"
        if key == "lgbm" and "w_flat" not in s.beats:
            self._warn("LightGBM not possible: the beat features needed by LightGBM are not in this file. "
                       "Re-analyse the recording.")
            self._syncing = True
            self.classifier.value = s.classifier
            self._syncing = False
            self._thr_caption()
            return

        def finished(_=None, ms=None):
            self.plots.draw_overview(s)
            self.dirty = True
            self._update_right()
            self._say(f"Classifier: {name} – {len(s.beats):,} beats relabelled"
                      + (f" in {ms:.0f} ms." if ms is not None else "."))

        if key == "lgbm" and "p_good" not in s.beats:      # first use: ~2–3 s per 24 h, in the background
            def job(report, cancel):
                report(0.3, "LightGBM: computing beat probabilities")
                s.relabel(classifier=key)
                return s
            self._run("LightGBM: computing beat probabilities", job, finished)
            return
        t0 = time.perf_counter()
        s.relabel(classifier=key)
        finished(ms=1000 * (time.perf_counter() - t0))

    def _t_wave_changed(self, e):
        s = self.session
        if self._syncing or s is None:
            return
        if s.loaded_from_leh and s.info.format == "LEH-1.0":
            self._say("T-wave rejection changed – re-analysing the harmonized signal.")
        self.analyse()

    # ================================================================== export
    def export_dialog(self):
        s = self.session
        if s is None or not s.has_results() or self._busy():
            return
        src = Path(s.info.path)
        out = unique_path(src.with_name(src.stem + "_harm.h5"))
        try:
            self.ex_path.value = str(out.relative_to(self.root)).replace("\\", "/")
        except ValueError:
            self.ex_path.value = out.name
        self._dialog(
            "Export harmonized HDF5 (LEH-1.0)", self.ex_path,
            pn.pane.HTML(f"<span style='color:{MUTED}'>The file always contains the 500 Hz signal of the selected "
                         "lead, the beat table with quality labels and reason codes, quality segments, per-second "
                         "quality, bookmarks and provenance. It is written to the data folder on your computer."
                         "</span>", sizing_mode="stretch_width"),
            self.ex_sqi, self.ex_pyr, self.ex_pseudo, self.ex_shift,
            pn.Row(pn.HSpacer(), self.dlg_cancel, self.ex_go))

    def _export_from_dialog(self):
        s = self.session
        rel = (self.ex_path.value or "").strip()
        if not rel.lower().endswith((".h5", ".hdf5")):
            rel += ".h5"
        path = self.root / rel
        if not inside(self.root, path):
            self._warn("The output file must be inside the data folder.")
            return
        if path.exists():
            self._warn(f"{rel} already exists; choose another name (existing files are never overwritten).")
            return
        self.template.close_modal()
        opts = ExportOptions(pseudonymise=bool(self.ex_pseudo.value), date_shift_days=int(self.ex_shift.value or 0),
                             include_sqi=bool(self.ex_sqi.value), include_pyramid=bool(self.ex_pyr.value))

        def job(report, cancel):
            path.parent.mkdir(parents=True, exist_ok=True)
            if not s.source_sha256:
                report(0.0, "Computing source checksum")
                s.source_sha256 = ";".join(sha256_of(p) for p in source_files(s.info))
            out = write_leh(s, path, opts, progress=lambda f: report(f, "Writing LEH-1.0 file"))
            return out, validate(str(out))

        def finished(res):
            out, problems = res
            if problems:
                self._warn("Export finished with problems: " + "; ".join(problems))
            else:
                self._say(f"Exported {rel} ({out.stat().st_size / 1e6:.1f} MB) – validated LEH-1.0.")

        self._run("Exporting", job, finished)

    # ================================================================== bookmarks
    def bookmark_dialog(self):
        if self.session is None:
            return
        a, b = self.plots.view()
        c = (a + b) / 2
        self._bm_time = c
        self.bm_note.value = ""
        self.bm_note.name = f"Note for {fmt_hms(c)}"
        self._dialog("Bookmark", self.bm_note, pn.Row(pn.HSpacer(), self.dlg_cancel, self.bm_go))

    def _bookmark_from_dialog(self):
        s = self.session
        if s is None:
            return
        s.bookmarks.append((float(self._bm_time), self.bm_note.value or ""))
        self.template.close_modal()
        self._fill_bookmarks()
        self._say(f"Bookmark added at {fmt_hms(self._bm_time)} (exported with the LEH-1.0 file).")

    def _fill_bookmarks(self):
        s = self.session
        bm = sorted(s.bookmarks) if s is not None else []
        df = pd.DataFrame(dict(time=[fmt_hms(t) for t, _ in bm], note=[str(x) for _, x in bm],
                               t=[float(t) for t, _ in bm]))
        self.bookmarks.value = df if len(df) else self._no_bookmarks()

    def _bookmark_clicked(self, e):
        df = self.bookmarks.value
        if e.row is not None and e.row < len(df):
            t = float(df.t.iloc[e.row])
            self.goto(t - 5, t + 5)

    # ================================================================== navigation
    def goto(self, x0: float, x1: float):
        if self.session is None:
            return
        d = self.session.duration_s
        w = x1 - x0
        if w >= d:
            x0, x1 = 0.0, d
        else:
            x0 = min(max(0.0, x0), d - w)
            x1 = x0 + w
        self.plots.xr.update(start=float(x0), end=float(x1))
        self.dirty = True

    def fit_y(self):
        self.plots.fit_needed = True
        self.dirty = True

    def set_window(self, sec, center=None):
        if self.session is None:
            return
        d = self.session.duration_s
        sec = d if sec is None else min(sec, d)
        if center is None:
            a, b = self.plots.view()
            center = (a + b) / 2
        self.goto(center - sec / 2, center + sec / 2)
        self.fit_y()

    def scroll(self, frac):
        if self.session is None:
            return
        a, b = self.plots.view()
        w = b - a
        self.goto(a + frac * w, b + frac * w)

    def zoom(self, factor):
        if self.session is None:
            return
        a, b = self.plots.view()
        c, w = (a + b) / 2, (b - a) * factor
        self.goto(c - w / 2, c + w / 2)

    def goto_edge(self, end):
        if self.session is None:
            return
        a, b = self.plots.view()
        w, d = b - a, self.session.duration_s
        self.goto(d - w if end else 0, d if end else w)

    def jump_class(self, cls, direction):
        s = self.session
        if s is None or not s.has_results():
            return
        seg = s.results.segments
        a, b = self.plots.view()
        c = (a + b) / 2
        idx = np.flatnonzero(seg.cls == cls)
        if direction > 0:
            idx = idx[seg.start[idx] > c + 0.5]
            i = idx[0] if len(idx) else None
        else:
            idx = idx[seg.end[idx] < a - 0.5]
            i = idx[-1] if len(idx) else None
        if i is None:
            self._say(f"No further {'Bad' if cls == 3 else 'Medium'} episode in this direction.")
            return
        self._episode(float(seg.start[i]), float(seg.end[i]))

    def jump_rr(self, direction):
        s = self.session
        if s is None or not s.has_results():
            return
        t = s.beats.r_time_s.to_numpy()
        ev = s.results.rr
        idx = np.flatnonzero(ev.abnormal | ev.pause)
        a, b = self.plots.view()
        c = (a + b) / 2
        sel = idx[t[idx] > c + 0.3] if direction > 0 else idx[t[idx] < c - 0.3]
        if not len(sel):
            self._say("No further abnormal RR interval in this direction.")
            return
        i = sel[0] if direction > 0 else sel[-1]
        w = min(b - a, 20)
        self.goto(t[i] - w / 2, t[i] + w / 2)
        self.fit_y()

    def _episode(self, t0, t1):
        dur = t1 - t0
        w = max(10.0, min(dur * 1.3 + 4, 3600))
        c = t0 + min(dur, w) / 2 if dur > w else (t0 + t1) / 2
        self.goto(c - w / 2, c + w / 2)
        self.fit_y()

    def _overview_clicked(self, e):
        if self.session is None or e.x is None:
            return
        a, b = self.plots.view()
        w = b - a
        self.goto(e.x - w / 2, e.x + w / 2)

    def _range_changed(self):
        s = self.session
        x0, x1 = self.plots.view()
        w = x1 - x0
        active = -1
        for k, (_, sec) in enumerate(WINDOWS):
            if (sec is not None and abs(sec - w) / sec < 0.02) or (sec is None and abs(w - s.duration_s) < 1):
                active = k
        if active != self._win_active:
            for k, b in enumerate(self.win_btns):
                b.button_style = "solid" if k == active else "outline"
            self._win_active = active
        st = s.info.start_time

        def lab(t):
            return (st + timedelta(seconds=t)).strftime("%Y-%m-%d %H:%M:%S") if st else fmt_hms(t)

        self.view_label.object = (f"Lead {s.lead.name} · {lab(max(0, x0))} – {lab(min(x1, s.duration_s))} "
                                  f"({fmt_hms(w) if w >= 60 else f'{w:.1f} s'}) · wheel = zoom, drag = pan, "
                                  "hover a beat for details, double-click = 10 s at that time")
        self.pos_label.object = f"redraw {self.plots.last_draw_ms:.0f} ms"

    # ================================================================== panels
    def _update_left(self):
        s = self.session
        if s is None:
            self.rec_info.object = table([("File", "–"), ("Format", "–"), ("Lead", "–")])
            return
        self.rec_info.object = table([("File", Path(s.info.path).name), ("Format", s.info.format),
                                      ("Lead", f"{s.lead.name} ({s.lead.fs:g} Hz → 500 Hz)")])

    def _update_right(self):
        s = self.session
        if s is None:
            self.meta.object = table([(k, "–") for k in ("Subject ID", "Start", "Duration", "Source sampling",
                                                         "Harmonized", "Device", "Leads in file")])
        else:
            i = s.info
            leads = ", ".join(l.name for l in i.leads[:8]) + (" …" if len(i.leads) > 8 else "")
            self.meta.object = table([
                ("Subject ID", i.subject_id or "–"),
                ("Start", f"{i.start_time:%Y-%m-%d %H:%M:%S}" if i.start_time else "unknown"),
                ("Duration", fmt_hms(s.duration_s)),
                ("Source sampling", f"{s.sig.source_fs:g} Hz · lead {s.lead.name}"),
                ("Harmonized", f"{s.fs:g} Hz, int16, {1000 / s.sig.gain:g} µV/LSB"),
                ("Device", i.device or "–"), ("Leads in file", leads)])
        bar_bg = f"<div style='height:16px;border-radius:3px;background:{BORDER};margin:2px 0 8px 0'></div>"
        if s is None or not s.has_results():
            self.quality.object = bar_bg + table(
                [(dot(1), "–"), (dot(2), "–"), (dot(3), "–"), ("Beats", "–"), ("Median HR", "–"),
                 ("Longest bad episode", "–"), ("Analysis time", "–")]) + self._usable_html(None)
            self.ep_table.value = self._no_episodes()
            self.ep_count.object = ""
            return
        sm = s.results.summary
        g, m, b = sm.seconds[1], sm.seconds[2], sm.seconds[3]
        tot = max(g + m + b, 1)
        bar = "".join(f"<div style='width:{100 * v / tot:.3f}%;background:{c}'></div>"
                      for v, c in ((g, GOOD), (m, MEDIUM), (b, BAD)))
        at = s.timings.get("analysis_s")
        self.quality.object = (
            f"<div style='display:flex;height:16px;border-radius:3px;overflow:hidden;margin:2px 0 8px 0'>{bar}</div>"
            + table([(dot(1), f"{100 * g / tot:.1f} %  ·  {fmt_hms(g)}"),
                     (dot(2), f"{100 * m / tot:.1f} %  ·  {fmt_hms(m)}"),
                     (dot(3), f"{100 * b / tot:.1f} %  ·  {fmt_hms(b)}"),
                     ("Beats", f"{sm.n_beats:,}".replace(",", " ")),
                     ("Median HR", f"{sm.mean_hr:.0f} bpm" if np.isfinite(sm.mean_hr) else "–"),
                     ("Longest bad episode", f"{fmt_hms(sm.longest_bad_s)} at {fmt_hms(sm.longest_bad_start_s)}"
                      if sm.longest_bad_s else "none"),
                     ("Analysis time", "loaded from file" if s.loaded_from_leh else (f"{at:.1f} s" if at else "–"))])
            + self._usable_html(sm.usable_h))
        self.fill_episodes()

    @staticmethod
    def _usable_html(u) -> str:
        cap = (f"<div style='color:{MUTED};font-weight:600;margin:8px 0 2px 0;font-size:13px'>"
               "Usable signal for downstream analysis</div>")
        rows = [("Rhythm / HRV", "rr_only_ok", "Good or Medium beats with plausible neighbours"),
                ("Beat classification", "classify_ok", "Good beats whose neighbours are at least Medium"),
                ("QTc measurement", "qtc_ok", "Good beats with baseline drift ratio < 0.3")]
        return cap + table([(n, f"{u.get(k, 0):.1f} h" if u is not None else "–", tip) for n, k, tip in rows])

    @staticmethod
    def _no_episodes():
        # text columns must start as text: Tabulator keeps the column types of the first table it gets
        return pd.DataFrame({"Start": pd.Series(dtype=str), "Duration": pd.Series(dtype=str),
                             "Class": pd.Series(dtype=str), "Main reason": pd.Series(dtype=str),
                             "t0": pd.Series(dtype=float), "t1": pd.Series(dtype=float)})

    @staticmethod
    def _no_bookmarks():
        return pd.DataFrame({"time": pd.Series(dtype=str), "note": pd.Series(dtype=str), "t": pd.Series(dtype=float)})

    def fill_episodes(self):
        s = self.session
        if s is None or not s.has_results():
            return
        seg = s.results.segments
        k = int(self.ep_filter.value)
        _, cls, mn = EPISODE_FILTERS[k]
        idx = episodes(seg, cls, mn)
        if k == 5:
            idx = idx[(seg.reason[idx] & R_NO_BEATS) > 0]
        shown = idx[:2000]
        st = s.info.start_time
        self.ep_table.value = pd.DataFrame({
            "Start": [clock(st, seg.start[i]) for i in shown],
            "Duration": [fmt_hms(seg.end[i] - seg.start[i]) for i in shown],
            "Class": [f"<span style='color:{COLORS[int(seg.cls[i])]};font-weight:600'>{NAMES[int(seg.cls[i])]}</span>"
                      for i in shown],
            "Main reason": [reasons_text(int(seg.reason[i])) for i in shown],
            "t0": [float(seg.start[i]) for i in shown], "t1": [float(seg.end[i]) for i in shown]})
        tot = float((seg.end[idx] - seg.start[idx]).sum())
        self.ep_count.object = (f"{len(idx)} episodes · total {fmt_hms(tot)} · click to open"
                                + (" (first 2000 listed)" if len(idx) > 2000 else ""))

    def _episode_clicked(self, e):
        df = self.ep_table.value
        if e.row is not None and e.row < len(df):
            self._episode(float(df.t0.iloc[e.row]), float(df.t1.iloc[e.row]))

    def show_beat(self, i: int):
        s = self.session
        if s is None or not s.has_results() or i < 0 or i >= len(s.beats):
            return
        self.plots.cursor.location = float(s.beats.r_time_s.iloc[i])
        self.plots.cursor.visible = True
        b = s.beats.iloc[i]
        q = int(b.quality)
        st = s.info.start_time
        tt = clock(st, b.r_time_s, "%H:%M:%S.%f")[:-3] if st else fmt_hms(b.r_time_s)
        lg = s.classifier == "lgbm"
        self.ins_head.object = (
            f"<b>Beat #{i + 1:,}</b> · {tt} · <span style='background:{COLORS[q]};color:white;padding:1px 8px;"
            f"border-radius:6px;font-weight:600'>{NAMES[q].upper()}</span> ({'LightGBM' if lg else 'rules'})"
            f"<br>{'Rule indicators' if lg else 'Reasons'}: {reasons_text(int(b.reason_codes))}")
        r = s._rules_full()
        rows = [("Local detector agreement aₖ", b.get("agree_local", np.nan),
                 f"≥ {r['agree_bad']:.2f} (bad), ≥ {r['agree_good']:.2f} (good)"),
                ("Confirmed by both detectors", "yes" if b.get("confirmed", False) else "no", ""),
                ("HF noise ratio hₖ", b.get("hf_noise", np.nan), f"≤ {r['hf_noise_good']:.3f}"),
                ("Baseline drift ratio", b.get("lf_drift", np.nan), f"≤ {r['lf_drift_good']:.2f}"),
                ("QRS SNR", b.get("qrs_snr", np.nan), f"≥ {r['qrs_snr_min']:.1f}"),
                ("Template corr (full beat)", b.get("corr_full", np.nan), f"≥ {r['corr_full_good']:.2f}"),
                ("Template corr (QRS)", b.get("corr_qrs", np.nan), f"≥ {r['corr_qrs_good']:.2f}"),
                ("RR previous / next (s)", f"{b.get('rr_prev', np.nan):.3f} / {b.get('rr_next', np.nan):.3f}",
                 f"{r['rr_min']}–{r['rr_max']}"),
                ("Cluster (members)", f"#{int(b.get('cluster', -1)) + 1} ({int(b.get('cluster_size', 0)):,})", "")]
        if lg and "p_good" in b:
            rows.insert(0, ("LightGBM P(Good / Medium / Bad)", f"{b.p_good:.2f} / {b.p_medium:.2f} / {b.p_bad:.2f}",
                            "argmax, 5-beat median"))
            if "quality_rules" in b:
                rows.insert(1, ("Rules label (for comparison)", NAMES[int(b.quality_rules)], ""))

        def val(v):
            if isinstance(v, (float, np.floating)):
                return "–" if not np.isfinite(v) else f"{v:.3f}"
            return str(v)

        th = f"style='text-align:left;color:{MUTED};font-weight:600;border-bottom:1px solid {BORDER};padding:3px 4px'"
        cell = "padding:3px 4px;border-bottom:1px solid #eef4f5"
        self.ins_table.object = (
            f"<table style='width:100%;font-size:12px;border-collapse:collapse;margin-top:6px'>"
            f"<tr><th {th}>SQI</th><th {th}>Value</th><th {th}>Limit</th></tr>"
            + "".join(f"<tr><td style='{cell}'>{n}</td><td style='{cell}'>{val(v)}</td>"
                      f"<td style='{cell};color:{MUTED}'>{lim}</td></tr>" for n, v, lim in rows) + "</table>")
        self.plots.draw_template(s, i)

    # ================================================================== about and help
    def about_dialog(self):
        clf = {"rules": "transparent rules (tuned)", "lgbm": "LightGBM (BUT QDB)"}.get(self.classifier.value, "–")
        head = (f"<div style='display:flex;align-items:center;gap:14px;background:{TEAL};color:white;"
                f"padding:14px 18px;border-radius:6px'><img src='/resources/lotus_icon.png' height='64'>"
                f"<div><div style='font-size:20px;font-weight:600'>Long-term ECG Harmoniser</div>"
                f"<div>Version {__version__}</div></div></div>")
        body = f"""
<div style='color:{TEAL_DARK};font-size:14px;line-height:1.45'>
<p>A tool for long-term ECG recordings. It reads EDF/EDF+/BDF, WFDB and LEH-1.0 HDF5 files,
resamples the selected lead to 500&nbsp;Hz, detects R peaks and labels every heartbeat as
<b>Good</b>, <b>Moderate</b> or <b>Bad</b> from signal quality indices, using transparent rules or a
LightGBM classifier. Results are shown with summary statistics and exported as a harmonised HDF5 file
({SCHEMA}) with the ECG signal, R-peak locations, beat quality labels and metadata. Thresholds,
classifier, smoothing and T-wave rejection are configurable.</p>
<p style='color:{MUTED}'>Algorithm: {ALG_VERSION} &nbsp;·&nbsp; Classifier: {clf} &nbsp;·&nbsp;
Output schema: {SCHEMA}<br>Validated on the Brno University of Technology ECG Quality Database (BUT QDB).</p>
<p>Developed at the Biomedical Engineering Institute, Kaunas University of Technology, Lithuania.<br>
Maintainer: {MAINTAINER[0]} · <a style='color:{TEAL}' href='mailto:{MAINTAINER[1]}'>{MAINTAINER[1]}</a><br>
Source code: <a style='color:{TEAL}' href='{REPO_URL}' target='_blank'>{REPO_URL.replace('https://', '')}</a></p>
<p><i>For research use only. Not a medical device; not intended for diagnosis or clinical
decision-making.</i></p>
<p style='color:{MUTED};font-size:12px'>Open source, MIT licence. Uses Panel and Bokeh (BSD), NumPy, SciPy,
pandas, Numba, LightGBM, h5py, pyEDFlib and WFDB.</p>
<div style='border:1px solid {BORDER};border-radius:6px;padding:12px 14px'>
<div style='display:flex;align-items:center;gap:12px'>
<a href='{PROJECT_URL}' target='_blank'><img src='/resources/cvdlink_logo.png' height='44'></a>
<div style='flex:1'></div>{eu_flag_svg(40)}
<div style='font-weight:600;color:#003399'>Funded by<br>the European Union</div></div>
<p>The development of the tool was supported by the CVDLINK project
(<a style='color:{TEAL}' href='{PROJECT_URL}' target='_blank'>{PROJECT_URL.replace('https://', '').rstrip('/')}</a>).
This project was awarded funding by the European Union's Horizon Europe Research and Innovation programme
under grant agreement No&nbsp;{GRANT}.</p>
<p style='color:{MUTED};font-size:12px'>Funded by the European Union. Views and opinions expressed are however
those of the author(s) only and do not necessarily reflect those of the European Union or the granting
authority. Neither the European Union nor the granting authority can be held responsible for them.</p>
</div></div>"""
        close = pn.widgets.Button(name="Close", button_type="primary", width=100)
        close.on_click(lambda e: self.template.close_modal())
        self._dialog("About", pn.pane.HTML(head, sizing_mode="stretch_width"),
                     pn.pane.HTML(body, sizing_mode="stretch_width"), pn.Row(pn.HSpacer(), close))

    def keys_dialog(self):
        rows = "".join(f"<tr><td style='padding:3px 16px 3px 0;white-space:nowrap'><b>{k}</b></td><td>{v}</td></tr>"
                       for k, v in HELP)
        close = pn.widgets.Button(name="Close", button_type="primary", width=100)
        close.on_click(lambda e: self.template.close_modal())
        self._dialog("Keyboard shortcuts", pn.pane.HTML(
            f"<table style='font-size:14px;color:{TEAL_DARK}'>{rows}</table>"), pn.Row(pn.HSpacer(), close))

    def close(self):
        if self.job is not None:
            self.job["cancel"] = True
        if self.session is not None:
            self.session.close()
            self.session = None


def create_app():
    app = App()
    pn.state.add_periodic_callback(app.tick, period=120)
    pn.state.on_session_destroyed(lambda ctx: app.close())
    return app.template


__all__ = ["create_app", "warmup", "RESOURCES"]

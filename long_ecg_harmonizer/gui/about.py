"""About dialog (0.7): application description, intended use, CVDLINK / EU funding acknowledgement."""
from __future__ import annotations

import math
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from .. import __version__
from ..ecgquality import VERSION as ALG_VERSION
from ..export.schema import SCHEMA
from .style import BORDER, CARD, MUTED, TEAL, TEAL_DARK

RES = Path(__file__).resolve().parents[1] / "resources"
PROJECT_URL = "https://cvdlink-project.eu/"
REPO_URL = "https://github.com/vaimaro/Long-ECG-Harmonizer"
MAINTAINER = ("Emilis Vitkauskas", "emilis.vitkauskas@ktu.lt")
GRANT = "101137278"


def _pixmap(name: str, height: int, dpr: float) -> QtGui.QPixmap | None:
    pm = QtGui.QPixmap(str(RES / name))
    if pm.isNull():
        return None
    pm = pm.scaledToHeight(int(round(height * dpr)), QtCore.Qt.SmoothTransformation)
    pm.setDevicePixelRatio(dpr)
    return pm


def eu_flag(height: int, dpr: float) -> QtGui.QPixmap:
    """EU emblem: 12 gold five-pointed stars in a circle on a blue field (proportions 3:2)."""
    h = height * dpr
    w = 1.5 * h
    pm = QtGui.QPixmap(int(round(w)), int(round(h)))
    pm.fill(QtGui.QColor("#003399"))
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(QtGui.QColor("#FFCC00"))
    cx, cy, rc = w / 2, h / 2, h / 3          # circle radius = 1/3 of the height
    rs = h / 18                               # star outer radius (star diameter = 1/9 of the height)
    for k in range(12):
        a = 2 * math.pi * k / 12
        sx, sy = cx + rc * math.sin(a), cy - rc * math.cos(a)
        pts = []
        for j in range(10):
            r = rs if j % 2 == 0 else rs * 0.382
            b = math.pi * j / 5
            pts.append(QtCore.QPointF(sx + r * math.sin(b), sy - r * math.cos(b)))
        p.drawPolygon(QtGui.QPolygonF(pts))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


class AboutDialog(QtWidgets.QDialog):
    def __init__(self, classifier: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("About Long-term ECG Harmoniser")
        self.setMinimumWidth(620)
        self.resize(660, 600)
        pal = self.palette()
        pal.setColor(QtGui.QPalette.Link, QtGui.QColor(TEAL))
        self.setPalette(pal)
        dpr = self.devicePixelRatioF()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 10)
        lay.setSpacing(0)

        # ---- teal header: lotus icon, name, version
        head = QtWidgets.QFrame()
        head.setObjectName("aboutHead")
        head.setStyleSheet(f"QFrame#aboutHead {{ background: {TEAL}; }} QLabel {{ color: white; }}")
        hl = QtWidgets.QHBoxLayout(head)
        hl.setContentsMargins(18, 14, 18, 14)
        icon = QtWidgets.QLabel()
        pm = _pixmap("lotus_icon.png", 64, dpr)
        if pm is not None:
            icon.setPixmap(pm)
        hl.addWidget(icon)
        title = QtWidgets.QLabel(f'<div style="font-size:15pt;font-weight:600">Long-term ECG Harmoniser</div>'
                                 f'<div style="font-size:10pt">Version {__version__}</div>')
        hl.addWidget(title, 1)
        lay.addWidget(head)

        # ---- body text
        clf = {"rules": "transparent rules (tuned)", "lgbm": "LightGBM (BUT QDB)"}.get(classifier, classifier or "–")
        body = QtWidgets.QLabel()
        body.setWordWrap(True)
        body.setTextFormat(QtCore.Qt.RichText)
        body.setOpenExternalLinks(True)
        body.setTextInteractionFlags(QtCore.Qt.TextBrowserInteraction)
        body.setStyleSheet(f"color:{TEAL_DARK}")
        body.setText(f"""
<p>A tool for long-term ECG recordings. It reads EDF/EDF+/BDF, WFDB and LEH-1.0 HDF5 files,
resamples the selected lead to 500&nbsp;Hz, detects R peaks and labels every heartbeat as
<b>Good</b>, <b>Moderate</b> or <b>Bad</b> from signal quality indices, using transparent rules or a
LightGBM classifier. Results are shown with summary statistics and exported as a harmonised HDF5 file
({SCHEMA}) with the ECG signal, R-peak locations, beat quality labels and metadata. Thresholds,
classifier, smoothing and T-wave rejection are configurable.</p>
<p style="color:{MUTED}">Algorithm: {ALG_VERSION} &nbsp;·&nbsp; Classifier: {clf} &nbsp;·&nbsp;
Output schema: {SCHEMA}<br>Validated on the Brno University of Technology ECG Quality Database (BUT QDB).</p>
<p>Developed at the Biomedical Engineering Institute, Kaunas University of Technology, Lithuania.<br>
Maintainer: {MAINTAINER[0]} · <a style="color:{TEAL}" href="mailto:{MAINTAINER[1]}">{MAINTAINER[1]}</a><br>
Source code: <a style="color:{TEAL}" href="{REPO_URL}">{REPO_URL.replace('https://', '')}</a></p>
<p><i>For research use only. Not a medical device; not intended for diagnosis or clinical
decision-making.</i></p>
<p style="color:{MUTED};font-size:8pt">Open source, MIT licence. Uses Qt for Python (PySide6, LGPL&nbsp;v3),
pyqtgraph, NumPy, SciPy, pandas, Numba, LightGBM, h5py, pyEDFlib and WFDB.</p>
""")
        sa = QtWidgets.QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QtWidgets.QFrame.NoFrame)
        inner = QtWidgets.QWidget()
        inner.setStyleSheet(f"background:{CARD}")
        il = QtWidgets.QVBoxLayout(inner)
        il.setContentsMargins(18, 12, 18, 12)
        il.addWidget(body)

        # ---- funding card: CVDLINK logo, EU emblem, acknowledgement
        card = QtWidgets.QFrame()
        card.setObjectName("fundCard")
        card.setStyleSheet(f"QFrame#fundCard {{ border: 1px solid {BORDER}; border-radius: 6px; background: {CARD}; }}")
        cl = QtWidgets.QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        logos = QtWidgets.QHBoxLayout()
        cv = QtWidgets.QLabel()
        pm = _pixmap("cvdlink_logo.png", 44, dpr)
        if pm is not None:
            cv.setPixmap(pm)
            cv.setToolTip(PROJECT_URL)
            cv.setCursor(QtCore.Qt.PointingHandCursor)
            cv.mousePressEvent = lambda e: QtGui.QDesktopServices.openUrl(QtCore.QUrl(PROJECT_URL))
        logos.addWidget(cv)
        logos.addStretch(1)
        eu = QtWidgets.QLabel()
        eu.setPixmap(eu_flag(40, dpr))
        logos.addWidget(eu)
        eut = QtWidgets.QLabel('<span style="font-size:10pt;font-weight:600;color:#003399">Funded by<br>'
                               'the European Union</span>')
        logos.addWidget(eut)
        cl.addLayout(logos)
        fund = QtWidgets.QLabel()
        fund.setWordWrap(True)
        fund.setOpenExternalLinks(True)
        fund.setTextInteractionFlags(QtCore.Qt.TextBrowserInteraction)
        fund.setStyleSheet(f"color:{TEAL_DARK}")
        fund.setText(f"""
<p>The development of the tool was supported by the CVDLINK project
(<a style="color:{TEAL}" href="{PROJECT_URL}">{PROJECT_URL.replace('https://', '').rstrip('/')}</a>).
This project was awarded funding by the European Union's Horizon Europe Research and Innovation programme
under grant agreement No&nbsp;{GRANT}.</p>
<p style="color:{MUTED};font-size:8pt">Funded by the European Union. Views and opinions expressed are however
those of the author(s) only and do not necessarily reflect those of the European Union or the granting
authority. Neither the European Union nor the granting authority can be held responsible for them.</p>
""")
        cl.addWidget(fund)
        il.addWidget(card)
        il.addStretch(1)
        sa.setWidget(inner)
        lay.addWidget(sa, 1)

        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.button(QtWidgets.QDialogButtonBox.Close).setObjectName("primary")
        bb.setContentsMargins(18, 8, 18, 0)
        lay.addWidget(bb)

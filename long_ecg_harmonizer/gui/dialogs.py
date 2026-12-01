"""Dialogs: lead selection after opening a file, export options."""
from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from ..export.hdf5_writer import ExportOptions, unique_path
from ..io.base import SourceInfo
from .style import DISABLED


def _fmt_dur(s: float) -> str:
    h, r = divmod(int(round(s)), 3600)
    m, sec = divmod(r, 60)
    return f"{h} h {m:02d} min" if h else f"{m} min {sec:02d} s"


class LeadDialog(QtWidgets.QDialog):
    """Shown after opening a file: the user selects the single ECG lead to analyse."""

    def __init__(self, info: SourceInfo, default_index: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Select ECG lead")
        self.setMinimumWidth(560)
        lay = QtWidgets.QVBoxLayout(self)
        head = QtWidgets.QLabel(
            f"<b>{Path(info.path).name}</b> &nbsp;·&nbsp; {info.format}"
            + (f" &nbsp;·&nbsp; start {info.start_time:%Y-%m-%d %H:%M:%S}" if info.start_time else "")
            + "<br>Select the ECG lead to analyse. It is resampled to 500 Hz for analysis and export.")
        head.setWordWrap(True)
        lay.addWidget(head)
        self.table = QtWidgets.QTableWidget(len(info.leads), 5)
        self.table.setHorizontalHeaderLabels(["Lead", "Sampling", "Duration", "Unit", "Type"])
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        for r, l in enumerate(info.leads):
            vals = [l.name, f"{l.fs:g} Hz", _fmt_dur(l.duration_s), l.unit, "ECG" if l.is_ecg else "other"]
            for c, v in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(v)
                if not l.is_ecg:
                    it.setForeground(QtGui.QColor(DISABLED))
                self.table.setItem(r, c, it)
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.table.selectRow(default_index)
        self.table.doubleClicked.connect(self.accept)
        lay.addWidget(self.table)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.Ok).setText("Open and analyse")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def selected_index(self) -> int:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else 0


class ExportDialog(QtWidgets.QDialog):
    def __init__(self, suggested: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export harmonized HDF5 (LEH-1.0)")
        self.setMinimumWidth(520)
        lay = QtWidgets.QFormLayout(self)
        row = QtWidgets.QHBoxLayout()
        self.path = QtWidgets.QLineEdit(str(unique_path(suggested)))
        b = QtWidgets.QPushButton("Browse…")
        b.clicked.connect(self._browse)
        row.addWidget(self.path)
        row.addWidget(b)
        lay.addRow("Output file", row)
        info = QtWidgets.QLabel("The file always contains the 500 Hz signal of the selected lead, the beat table "
                                "with quality labels and reason codes, quality segments, per-second quality, "
                                "bookmarks and provenance.")
        info.setWordWrap(True)
        lay.addRow(info)
        self.sqi = QtWidgets.QCheckBox("Beat SQIs (26 features; needed to re-tune thresholds after reopening)")
        self.sqi.setChecked(True)
        self.pyr = QtWidgets.QCheckBox("Display pyramid (fast reopening)")
        self.pyr.setChecked(True)
        self.pseudo = QtWidgets.QCheckBox("Pseudonymise subject ID and source file name")
        self.pseudo.setChecked(True)
        self.shift = QtWidgets.QSpinBox()
        self.shift.setRange(-36500, 36500)
        self.shift.setSuffix(" days")
        lay.addRow(self.sqi)
        lay.addRow(self.pyr)
        lay.addRow(self.pseudo)
        lay.addRow("Shift dates by", self.shift)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        bb.button(QtWidgets.QDialogButtonBox.Ok).setText("Export")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addRow(bb)

    def _browse(self):
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export LEH-1.0", self.path.text(), "HDF5 (*.h5)")
        if p:
            self.path.setText(p)

    def options(self) -> tuple[Path, ExportOptions]:
        return Path(self.path.text()), ExportOptions(pseudonymise=self.pseudo.isChecked(),
                                                     date_shift_days=self.shift.value(),
                                                     include_sqi=self.sqi.isChecked(),
                                                     include_pyramid=self.pyr.isChecked())

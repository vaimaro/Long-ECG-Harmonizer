"""Background execution of long tasks (reading, analysis, export) so that the GUI never blocks."""
from __future__ import annotations

import traceback

from PySide6 import QtCore


class Worker(QtCore.QThread):
    progress = QtCore.Signal(float, str)      # fraction 0..1, stage text
    done = QtCore.Signal(object)
    failed = QtCore.Signal(str)
    cancelled = QtCore.Signal()

    def __init__(self, fn, stage: str = "", parent=None, **kwargs):
        super().__init__(parent)
        self.fn, self.stage, self.kwargs = fn, stage, kwargs
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def is_cancelled(self) -> bool:
        return self._cancel

    def report(self, f: float, stage: str | None = None):
        self.progress.emit(float(f), stage or self.stage)

    def run(self):
        from ..core.harmonize import Cancelled
        try:
            res = self.fn(worker=self, **self.kwargs)
            if self._cancel:
                self.cancelled.emit()
            else:
                self.done.emit(res)
        except Cancelled:
            self.cancelled.emit()
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}\n\n{traceback.format_exc()}")


def warmup(worker=None):
    """Compile the Numba kernels once (cached on disk afterwards) on a short synthetic signal."""
    import numpy as np

    from ..ecgquality.io import Record
    from ..ecgquality.pipeline import Config, run
    fs = 500.0
    t = np.arange(0, 120, 1 / fs)
    x = np.zeros_like(t)
    for r in np.arange(0.5, 120, 0.8):
        x += np.exp(-((t - r) / 0.012) ** 2)
    adc = (x * 500).astype(np.int16)
    run(Record("warmup", fs, len(adc), adc, 500.0, 0.0, "mV"), Config(adc_rail=32767))
    return True

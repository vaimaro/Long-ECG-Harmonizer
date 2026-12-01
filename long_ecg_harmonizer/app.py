"""Desktop application entry point."""
from __future__ import annotations

import os
import sys
import tempfile


def main(argv=None):
    argv = sys.argv if argv is None else argv
    os.environ.setdefault("NUMBA_CACHE_DIR", os.path.join(tempfile.gettempdir(), "leh_numba_cache"))
    from pathlib import Path

    from PySide6 import QtGui, QtWidgets

    from .gui.main_window import MainWindow
    if sys.platform == "win32":  # own taskbar entry, so Windows shows the app icon instead of Python's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KTU-BMII.LongECGHarmonizer")
        except Exception:
            pass
    app = QtWidgets.QApplication(argv)
    app.setApplicationName("Long ECG Harmonizer")
    app.setOrganizationName("KTU-BMII")
    res = Path(__file__).resolve().parent / "resources"   # 0.7: lotus icon (harmony)
    icon = QtGui.QIcon(str(res / "lotus_icon.ico")) if (res / "lotus_icon.ico").exists() else QtGui.QIcon()
    if (res / "lotus_icon.png").exists():
        icon.addFile(str(res / "lotus_icon.png"))
    app.setWindowIcon(icon)
    w = MainWindow()
    w.show()
    files = [a for a in argv[1:] if not a.startswith("-")]
    if files:
        w.open_path(files[0])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

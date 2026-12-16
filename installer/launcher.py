"""PyInstaller entry point for the Windows program (see build_exe.bat).

From source, start the application with:  python -m long_ecg_harmonizer [file]
"""
import sys

from long_ecg_harmonizer.app import main

if __name__ == "__main__":
    sys.exit(main())

"""Start script (also the PyInstaller entry point)."""
import sys

from long_ecg_harmonizer.app import main

if __name__ == "__main__":
    sys.exit(main())

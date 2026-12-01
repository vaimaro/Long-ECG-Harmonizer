@echo off
REM Builds a standalone Windows program: dist\LongECGHarmonizer\LongECGHarmonizer.exe (no Python needed to run it).
REM The package is added as source files so that Numba can cache the compiled algorithm.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv || python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt
)
.venv\Scripts\python -m pip install pyinstaller
.venv\Scripts\pyinstaller --noconfirm --windowed --name LongECGHarmonizer --icon long_ecg_harmonizer\resources\lotus_icon.ico ^
  --exclude-module long_ecg_harmonizer --add-data "long_ecg_harmonizer;long_ecg_harmonizer" ^
  --hidden-import numba --hidden-import scipy.signal --hidden-import scipy.ndimage --hidden-import pandas ^
  --hidden-import h5py --hidden-import pyedflib --hidden-import wfdb --hidden-import pyqtgraph ^
  --collect-submodules numba --collect-submodules llvmlite --collect-submodules pyqtgraph ^
  --hidden-import lightgbm --collect-all lightgbm ^
  run_harmonizer.py
if errorlevel 1 (echo Build failed & pause & exit /b 1)
echo Done: dist\LongECGHarmonizer\LongECGHarmonizer.exe
pause

@echo off
REM Builds a standalone Windows program: dist\LongECGHarmonizer\LongECGHarmonizer.exe (no Python needed to run it).
REM The package is added as source files so that Numba can cache the compiled algorithm.
REM Work from the repository root; ROOT has no trailing backslash.
cd /d "%~dp0.."
set "ROOT=%CD%"
if not exist .venv\Scripts\python.exe (
  py -3.12 -m venv .venv || "%LocalAppData%\Programs\Python\Python312\python.exe" -m venv .venv || py -3.11 -m venv .venv || py -3.10 -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt
)
.venv\Scripts\python -m pip install pyinstaller
REM Absolute paths: with --specpath, PyInstaller resolves relative paths from the build folder.
.venv\Scripts\python -m PyInstaller --noconfirm --windowed --name LongECGHarmonizer ^
  --distpath "%ROOT%\dist" --workpath "%ROOT%\build" --specpath "%ROOT%\build" ^
  --icon "%ROOT%\long_ecg_harmonizer\resources\lotus_icon.ico" ^
  --exclude-module long_ecg_harmonizer --add-data "%ROOT%\long_ecg_harmonizer;long_ecg_harmonizer" ^
  --hidden-import numba --hidden-import scipy.signal --hidden-import scipy.ndimage --hidden-import pandas ^
  --hidden-import h5py --hidden-import pyedflib --hidden-import wfdb --hidden-import pyqtgraph ^
  --collect-submodules numba --collect-submodules llvmlite --collect-submodules pyqtgraph ^
  --hidden-import lightgbm --collect-all lightgbm ^
  "%ROOT%\installer\launcher.py"
if errorlevel 1 (
  echo Build failed
  if /i not "%~1"=="nopause" pause
  exit /b 1
)
echo Done: dist\LongECGHarmonizer\LongECGHarmonizer.exe
if /i not "%~1"=="nopause" pause

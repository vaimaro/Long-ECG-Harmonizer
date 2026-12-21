@echo off
REM Long ECG Harmonizer: the first run creates a Python environment (.venv) and installs the packages.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Creating Python environment, this takes a few minutes the first time...
  py -3.12 -m venv .venv || "%LocalAppData%\Programs\Python\Python312\python.exe" -m venv .venv || py -3.11 -m venv .venv || py -3.10 -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt
)
start "" .venv\Scripts\pythonw.exe -m long_ecg_harmonizer %*

@echo off
REM Headless use, e.g.:  harmonize_cli.bat harmonize D:\data\cohort --out D:\data\harmonized
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe call run_harmonizer.bat
.venv\Scripts\python -m long_ecg_harmonizer.cli %*

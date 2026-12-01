# Long-ECG-Harmonizer

The standalone long ECG signal harmonizer app.

## What it is

The Long ECG Harmoniser is a comprehensive ECG signal processing application that provides quality assessment, visualization, and format conversion for electrocardiogram data. The application features a user-friendly GUI interface. This tool is implemented as a standalone desktop application in Python. It accepts long ECG recordings in .edf, .gdf, HDF5, or WFDB format and exports a harmonized HDF5 file containing the original ECG signal, R peak locations, signal quality annotations and collected metadata.

## Status

`experimental`  <!-- one of: experimental | prototype | stable | archived | data-only -->

## Usage

### 1. Download the repository

Clone the repository using Git:

```bash
git clone https://github.com/vaimaro/Long-ECG-Harmonizer.git
```

Alternatively, download the repository as a ZIP file from GitHub and extract it.

### 2. Run the application

Windows, with Python 3.10-3.12 installed: double-click `run_harmonizer.bat`. The first start creates `.venv` and installs the packages (a few minutes); the first analysis also compiles the algorithm (about 20 s, cached afterwards).

Standalone .exe: run `build_exe.bat` once; it produces `dist\LongECGHarmonizer\LongECGHarmonizer.exe` (copy the whole folder to computers without Python).

Any OS: `pip install -r requirements.txt`, then python `run_harmonizer.py [file]`.

### 4. Test the application with the included file

- **Input:** 
    - .edf, .gdf, .dat/.hea or .h5 files containing ECG signals
- **Output:** 
    - An .h5 file with the original ECG signal
    - R peak indexes 
    - Signal quality class annotations (1='good', 2='moderate', 3='bad') for each beat
    - Signal metadata

## Maintainer

Emilis Vitkauskas · emilis.vitkauskas@ktu.lt

## How to cite

Once this repo is archived to Zenodo, add the DOI here (citation metadata lives in `.zenodo.json`).

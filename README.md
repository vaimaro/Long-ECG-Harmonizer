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

### 3. Run the application in Docker

No Python needed, only [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine on Linux). The Docker version is a web application with the same features as the desktop application, opened in your browser. It is built with [Panel](https://panel.holoviz.org) on the same analysis code.

- Windows: double-click `leh-docker.bat`, or run `leh-docker.bat D:\path\to\recordings`.
- Linux/macOS: `./leh-docker.sh [path/to/recordings]`.
- Compose: `docker compose up leh-web`, then open <http://localhost:5006>.

The first start builds the image (a few minutes). Recordings in the recordings folder (default `./data`) are listed in **File ▸ Open**. You can also drop files into the Open dialog; they are copied to `uploads/` in that folder. Exported LEH-1.0 files are written to the same folder. The application keeps running after you close the browser tab; stop it with `leh-docker.bat --stop` (or `./leh-docker.sh --stop`). After you update the code, run the launcher with `--rebuild`.

The application is reachable only from your own computer (`localhost`). Set `LEH_PORT` to use another port than 5006. **Help ▸ Keyboard shortcuts** lists the same shortcuts as the desktop application.

On a Linux desktop, `./leh-docker.sh --x11` runs the original Qt desktop window from a container instead.

Headless batch harmonization (no GUI): put recordings in `./data/in` and run `docker compose run --rm leh`. Results are written to `./data/out`.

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

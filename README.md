# Long-ECG-Harmonizer

The standalone long ECG signal harmonizer app.

## What it is

The Long ECG Harmoniser is a comprehensive ECG signal processing application that provides quality assessment, visualization, and format conversion for electrocardiogram data. The application features a user-friendly GUI interface. This tool is implemented as a standalone desktop application in Python. It accepts long ECG recordings in .edf, .gdf, HDF5, or WFDB format and exports a harmonized HDF5 file containing the original ECG signal, R peak locations, signal quality annotations and collected metadata.

## Status

`experimental`  <!-- one of: experimental | prototype | stable | archived | data-only -->

## Usage

### Windows: install with the setup wizard (no Python needed)

1. Download `LongECGHarmonizer-<version>-x64.msi` from the [latest release](https://github.com/vaimaro/Long-ECG-Harmonizer/releases/latest).
2. Double-click it and follow the wizard (administrator rights are needed).

The program is installed to `C:\Program Files\Long ECG Harmonizer`, with shortcuts on the desktop and in the Start Menu. Uninstall it from *Settings ▸ Apps ▸ Installed apps*. A newer version installs over the older one.

The program is not code-signed. Windows may warn you the first time; on computers where Microsoft Defender blocks new, unknown programs, it can be blocked for a few days after a new release.

To run from source code or on other operating systems, follow the steps below.

### 1. Download the repository

Clone the repository using Git:

```bash
git clone https://github.com/vaimaro/Long-ECG-Harmonizer.git
```

Alternatively, download the repository as a ZIP file from GitHub and extract it.

### 2. Run the application

Windows, with Python 3.10-3.12 installed: double-click `run_harmonizer.bat`. The first start creates `.venv` and installs the packages (a few minutes); the first analysis also compiles the algorithm (about 20 s, cached afterwards).

Standalone .exe: run `installer\build_exe.bat` once; it produces `dist\LongECGHarmonizer\LongECGHarmonizer.exe` (copy the whole folder to computers without Python).

Windows installer (.msi): install [WiX Toolset](https://wixtoolset.org) 6 once (`winget install --id WiXToolset.WiXCLI --version 6.0.2.0 --exact`), then run `installer\build_installer.bat`. It builds the .exe and wraps it into `LongECGHarmonizer-<version>-x64.msi` in the repository folder. To publish it, attach the .msi to a GitHub release (it is too large to commit to the repository).

Any OS: `pip install -r requirements.txt`, then `python -m long_ecg_harmonizer [file]`.

### 3. Run the application in Docker

No Python needed, only [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine on Linux). The Docker version is a web application with the same features as the desktop application, opened in your browser. It is built with [Panel](https://panel.holoviz.org) on the same analysis code.

- Windows: double-click `docker\leh-docker.bat`, or run `docker\leh-docker.bat D:\path\to\recordings`.
- Linux/macOS: `./docker/leh-docker.sh [path/to/recordings]`.
- Compose: `docker compose up leh-web`, then open <http://localhost:5006>.

The first start builds the image (a few minutes). Recordings in the recordings folder (default `./data`) are listed in **File ▸ Open**. You can also drop files into the Open dialog; they are copied to `uploads/` in that folder. Exported LEH-1.0 files are written to the same folder. The application keeps running after you close the browser tab; stop it with `docker\leh-docker.bat --stop` (or `./docker/leh-docker.sh --stop`). After you update the code, run the launcher with `--rebuild`.

The application is reachable only from your own computer (`localhost`). Set `LEH_PORT` to use another port than 5006. **Help ▸ Keyboard shortcuts** lists the same shortcuts as the desktop application.

On a Linux desktop, `./docker/leh-docker.sh --x11` runs the original Qt desktop window from a container instead.

Headless batch harmonization (no GUI): put recordings in `./data/in` and run `docker compose run --rm leh`. Results are written to `./data/out`.

### 4. Run as an API (pipeline step)

The API takes one recording, runs the harmonization, SQI calculation and quality classification in a background worker, and returns the LEH-1.0 HDF5 file for the next step. It is built with [FastAPI](https://fastapi.tiangolo.com) and [Dramatiq](https://dramatiq.io), with Redis as the job queue.

Start it with [Docker](https://www.docker.com/products/docker-desktop/), from the repository folder: `docker compose -f docker/api.compose.yml up --build -d`. The API is then at <http://localhost:8000>, with interactive documentation at <http://localhost:8000/docs>. Set `LEH_API_KEY` (for example in a `docker/.env` file) to require a key; the other settings are listed at the top of `docker/api.compose.yml`. Run more jobs at the same time with `docker compose -f docker/api.compose.yml up -d --scale worker=3`, and stop it with `docker compose -f docker/api.compose.yml down`.

| Request | What it does |
|---|---|
| `POST /jobs` | Upload the recording as multipart form field `files`: one `.h5`/`.hdf5`, `.edf`, `.bdf` or `.rec` file, or the `.hea` and `.dat` files of one WFDB record. Optional form fields: `lead` (name or index; default lead II or the first ECG lead), `classifier` (`rules` or `lgbm`), `include_sqi` (default `true`). Returns the job with its `id` (status 202). Files that cannot be read are rejected at once (422). |
| `GET /jobs/{id}` | `state` (`queued`, `running`, `done`, `failed`), `progress` (0-1), and when done a `summary` (beats, hours Good/Medium/Bad) and any `validation_problems`; when failed, the `error`. |
| `GET /jobs/{id}/result` | The LEH-1.0 file, when the state is `done` (409 before). |
| `DELETE /jobs/{id}` | Removes the job and its files, once it is done or failed. |

```sh
curl -H "X-API-Key: $LEH_API_KEY" -F files=@S-0001.h5 -F classifier=rules http://localhost:8000/jobs
curl -H "X-API-Key: $LEH_API_KEY" http://localhost:8000/jobs/<id>
curl -H "X-API-Key: $LEH_API_KEY" -o S-0001_harm.h5 http://localhost:8000/jobs/<id>/result
```

The input is treated as already anonymised: its subject ID and dates are written to the output unchanged, so the next steps can link the files. HDF5 input can be an LEH-1.0 file or another layout: every numeric dataset with a sampling-rate attribute (`fs`, `sampling_rate`, `sample_rate`, `sampling_frequency` or `sfreq`) is read as a signal; the details (lead names, scaling, units) are in `long_ecg_harmonizer/io/hdf5_generic.py`.

Without Docker: `pip install -r docker/requirements-api.txt`, start Redis, then run `uvicorn long_ecg_harmonizer.api.app:app` and, in a second terminal, `dramatiq long_ecg_harmonizer.api.tasks --processes 2 --threads 1 --queues leh` with the environment variable `dramatiq_queue_prefetch=1` (so each process takes one job at a time). Tests: `pip install -r requirements-dev.txt`, then `pytest`.

### 5. Test the application with the included file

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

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

### 3. Run as an API (pipeline step)

The API takes one recording, runs the harmonization, SQI calculation and quality classification in a background worker, and returns the LEH-1.0 HDF5 file for the next step. It is built with [FastAPI](https://fastapi.tiangolo.com) and [Dramatiq](https://dramatiq.io), with Redis as the job queue.

Start it with [Docker](https://www.docker.com/products/docker-desktop/): `docker compose up --build -d`. The API is then at <http://localhost:8000>, with interactive documentation at <http://localhost:8000/docs>. Set `LEH_API_KEY` (for example in a `.env` file) to require a key; the other settings are listed at the top of `docker-compose.yml`. Run more jobs at the same time with `docker compose up -d --scale worker=3`.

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

Without Docker: `pip install -r requirements-api.txt`, start Redis, then run `uvicorn long_ecg_harmonizer.api.app:app` and, in a second terminal, `dramatiq long_ecg_harmonizer.api.tasks --processes 2 --threads 1 --queues leh` with the environment variable `dramatiq_queue_prefetch=1` (so each process takes one job at a time). Tests: `pip install -r requirements-dev.txt`, then `pytest`.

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

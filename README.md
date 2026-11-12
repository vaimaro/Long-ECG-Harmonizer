# Long-ECG-Harmonizer

The Long ECG Harmoniser is a comprehensive ECG signal processing application that provides quality assessment, visualization, and format conversion for electrocardiogram data. The application features a user-friendly GUI interface.

## What it is

This tool is implemented as a standalone desktop application in Python. It accepts long ECG recordings in .edf, .gdf, HDF5, or WFDB format and exports a harmonized HDF5 file containing the original ECG signal, R peak locations, signal quality annotations and collected metadata.

## Status

`experimental`  <!-- one of: experimental | prototype | stable | archived | data-only -->

## Usage

### 1. Download the repository

Clone the repository using Git:

```bash
git clone https://github.com/vaimaro/Long-ECG-Harmonizer.git
```

Alternatively, download the repository as a ZIP file from GitHub and extract it.

### 2. Run the installer

Run `install.exe` and follow the steps for complete installation

### 3. Run the Long-ECG-Harmonizer application

Open the application using the icon on the desktop:

![Software Icon](lotus_icon.png)

### 4. Test the application with the included file

- **Input:** .edf, .gdf, .dat/.hea or .h5 files containing ECG signals
- **Output:** 
    - An .h5 file with the original ECG signal
    - R peak locations 
    - Signal quality class annotations (1='good', 2='moderate', 3='bad') for each beat
    - Signal metadata

## Maintainer

Emilis Vitkauskas · emilis.vitkauskas@ktu.lt

## How to cite

Once this repo is archived to Zenodo, add the DOI here (citation metadata lives in `.zenodo.json`).

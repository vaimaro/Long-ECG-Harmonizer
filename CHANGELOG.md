# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); each released
version corresponds to a GitHub release that is archived to Zenodo.

## [Unreleased]
### Added
- HTTP API (FastAPI) with a background worker (Dramatiq, Redis): upload a recording, get back the
  LEH-1.0 file with the signal, beat-level SQIs and quality classes.
  Runs with `docker compose -f docker/api.compose.yml up`.
- HDF5 recordings in other layouts than LEH-1.0 can be opened (numeric datasets with a sampling-rate attribute).
- Tests (`pytest`) for the API and the HDF5 reader.

### Changed
- The command-line interface and the API share one processing function (`core/process.py`).
- An unknown lead in batch mode now skips that file instead of stopping the whole batch.

## [0.7.0] - 2026-12-01
### Added
- First shareable version of this project.

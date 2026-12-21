"""Input readers. open_recording() picks the reader from the file extension."""
from __future__ import annotations

from pathlib import Path

from .base import LeadInfo, Reader, SourceInfo  # noqa: F401

SUPPORTED = "ECG recordings (*.edf *.EDF *.bdf *.BDF *.rec *.hea *.dat *.h5 *.hdf5);;EDF/BDF (*.edf *.bdf *.rec);;WFDB (*.hea *.dat);;HDF5, LEH-1.0 or other layouts (*.h5 *.hdf5)"


def open_recording(path: str | Path) -> Reader:
    p = Path(path)
    ext = p.suffix.lower()
    if ext in (".edf", ".bdf", ".rec"):
        from .edf import EdfReader
        return EdfReader(str(p))
    if ext in (".hea", ".dat"):
        if not p.with_suffix(".hea").exists():
            raise ValueError(f"WFDB header not found: {p.with_suffix('.hea').name} must be next to the .dat file.")
        from .wfdb_reader import WfdbReader
        return WfdbReader(str(p.with_suffix(".hea")))
    if ext in (".h5", ".hdf5"):
        from .leh import LehReader, NotLehFile
        try:
            return LehReader(str(p))
        except NotLehFile:
            from .hdf5_generic import Hdf5Reader
            return Hdf5Reader(str(p))
    raise ValueError(f"Unsupported file type: {p.suffix}. Supported: .edf, .bdf, WFDB (.hea/.dat), HDF5 (.h5)")

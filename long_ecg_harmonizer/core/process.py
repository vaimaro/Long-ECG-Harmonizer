"""One recording from input file to validated LEH-1.0 file, without a user interface.
Used by the command-line interface and by the API worker, so both produce the same files."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..export.hdf5_writer import ExportOptions, write_leh
from ..export.validator import validate
from ..io import open_recording
from .session import Session, sha256_of, source_files


@dataclass
class ProcessOptions:
    lead: str | None = None              # lead name or index; None = lead II or the first ECG lead
    classifier: str = "rules"            # "rules" or "lgbm"
    t_wave_rejection: bool = True        # R-peak detector option (since 0.5)
    include_sqi: bool = True             # write /beats/sqi (the features behind each label)
    pseudonymise: bool = True
    date_shift_days: int = 0


@dataclass
class ProcessResult:
    output: Path
    summary: dict
    problems: list[str] = field(default_factory=list)   # validation problems; empty = valid LEH-1.0


def pick_lead(path: str, lead: str | None) -> int:
    """Index of the requested lead (name, case-insensitive, or index); ValueError if it is not found."""
    with open_recording(path) as r:
        if lead is None or str(lead).strip() == "":
            return r.default_lead().index
        lead = str(lead).strip()
        if lead.isdigit():
            if int(lead) >= len(r.info.leads):
                raise ValueError(f"Lead index {lead} out of range: the recording has {len(r.info.leads)} signals.")
            return int(lead)
        for l in r.info.leads:
            if l.name.strip().lower() == lead.lower():
                return l.index
        raise ValueError(f"Lead {lead!r} not found. Leads: {[l.name for l in r.info.leads]}")


def process_recording(path: str | Path, out_path: str | Path, opts: ProcessOptions | None = None,
                      progress=None, cancel=None) -> ProcessResult:
    """Read the lead, harmonize it to 500 Hz, compute the SQIs and quality classes, write and validate
    the LEH-1.0 file. progress: optional callable(fraction 0..1). An LEH-1.0 input that already has
    results is relabelled with the requested classifier instead of analysed again."""
    opts = opts or ProcessOptions()
    if opts.classifier not in ("rules", "lgbm"):
        raise ValueError(f"Unknown classifier {opts.classifier!r}: use 'rules' or 'lgbm'.")
    path = str(path)

    def part(a: float, b: float):
        return (lambda f: progress(a + (b - a) * f)) if callable(progress) else None

    idx = pick_lead(path, opts.lead)
    s = Session.open(path, idx, progress=part(0.0, 0.3), cancel=cancel)
    try:
        s.classifier = opts.classifier
        loaded_tw = s.t_wave_rejection
        s.t_wave_rejection = opts.t_wave_rejection
        if s.has_results() and s.t_wave_rejection != loaded_tw:
            s.beats = None                      # detector option changed: analyse again
        if not s.has_results():
            s.analyse(progress=part(0.3, 0.9), cancel=cancel)
        else:
            s.relabel(classifier=opts.classifier)
        s.source_sha256 = ";".join(sha256_of(p) for p in source_files(s.info))
        out = write_leh(s, out_path, ExportOptions(pseudonymise=opts.pseudonymise,
                                                   date_shift_days=opts.date_shift_days,
                                                   include_sqi=opts.include_sqi),
                        progress=part(0.9, 0.99))
        sm = s.results.summary
        summary = dict(lead=s.lead.name, classifier=s.classifier, duration_h=round(s.duration_s / 3600, 4),
                       n_beats=int(sm.n_beats),
                       hours_good=round(sm.seconds[1] / 3600, 4), hours_medium=round(sm.seconds[2] / 3600, 4),
                       hours_bad=round(sm.seconds[3] / 3600, 4))
    finally:
        s.close()
    problems = validate(str(out))
    if callable(progress):
        progress(1.0)
    return ProcessResult(out, summary, problems)

"""Headless harmonization (same code path as the GUI).

  python -m long_ecg_harmonizer.cli list   <file>
  python -m long_ecg_harmonizer.cli harmonize <file|folder> [--lead NAME|INDEX] [--out DIR]
                                    [--classifier rules|lgbm] [--no-pseudonymise] [--date-shift DAYS] [--no-sqi]
  python -m long_ecg_harmonizer.cli validate <file.h5>
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .core.process import ProcessOptions, process_recording
from .export.validator import validate
from .io import open_recording

EXTS = (".edf", ".bdf", ".rec", ".hea", ".h5", ".hdf5")


def harmonize_file(path: str, args) -> Path:
    t0 = time.perf_counter()
    out_dir = Path(args.out) if args.out else Path(path).parent
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = ProcessOptions(lead=args.lead, classifier=args.classifier,
                          t_wave_rejection=not args.no_t_wave_rejection, include_sqi=not args.no_sqi,
                          pseudonymise=not args.no_pseudonymise, date_shift_days=args.date_shift)
    r = process_recording(path, out_dir / f"{Path(path).stem}_harm.h5", opts)
    sm = r.summary
    print(f"{Path(path).name}: [{sm['classifier']}] lead {sm['lead']}, {sm['duration_h']:.2f} h, {sm['n_beats']} beats, "
          f"G/M/B {sm['hours_good']:.2f}/{sm['hours_medium']:.2f}/{sm['hours_bad']:.2f} h "
          f"-> {r.output.name} ({time.perf_counter() - t0:.1f} s)")
    if r.problems:
        print("  VALIDATION PROBLEMS:\n   " + "\n   ".join(r.problems))
    return r.output


def main(argv=None):
    ap = argparse.ArgumentParser(prog="leh", description="Long ECG Harmonizer (headless)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("list", help="list the leads of a recording")
    a.add_argument("file")
    h = sub.add_parser("harmonize", help="analyse and export LEH-1.0 file(s)")
    h.add_argument("input")
    h.add_argument("--lead", default=None, help="lead name or index (default: lead II or first ECG lead)")
    h.add_argument("--out", default=None, help="output folder (default: next to the input)")
    h.add_argument("--no-pseudonymise", action="store_true")
    h.add_argument("--date-shift", type=int, default=0)
    h.add_argument("--no-sqi", action="store_true")
    h.add_argument("--no-t-wave-rejection", action="store_true",
                   help="original R-peak detector without T-wave rejection (paper v44 / app 0.4)")
    h.add_argument("--classifier", choices=["rules", "lgbm"], default="rules",
                   help="rules (default, transparent) or lgbm (LightGBM model trained on BUT QDB)")
    v = sub.add_parser("validate", help="validate an LEH-1.0 file")
    v.add_argument("file")
    args = ap.parse_args(argv)

    if args.cmd == "list":
        with open_recording(args.file) as r:
            i = r.info
            print(f"{i.format}  start {i.start_time}  subject {i.subject_id!r}")
            for l in i.leads:
                print(f"  [{l.index}] {l.name:12s} {l.fs:g} Hz  {l.duration_s / 3600:.2f} h  {l.unit}  {'ECG' if l.is_ecg else ''}")
    elif args.cmd == "harmonize":
        p = Path(args.input)
        files = [str(p)] if p.is_file() else sorted(str(f) for f in p.rglob("*") if f.suffix.lower() in EXTS
                                                     and not f.name.endswith("_harm.h5"))
        for f in files:
            try:
                harmonize_file(f, args)
            except Exception as e:  # keep going in batch mode
                print(f"{Path(f).name}: FAILED - {e}", file=sys.stderr)
    elif args.cmd == "validate":
        problems = validate(args.file)
        print("valid LEH-1.0 file" if not problems else "\n".join(problems))
        sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()

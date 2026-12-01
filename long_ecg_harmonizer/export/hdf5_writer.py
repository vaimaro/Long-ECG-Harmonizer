"""Writer for harmonized LEH-1.0 files. The harmonized file always contains the 500 Hz signal
and all quality annotations (team decision, November 2026)."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import h5py
import numpy as np

from .. import __version__
from .schema import BEAT_COLUMNS, CLIP_VALUE, SCHEMA


@dataclass
class ExportOptions:
    pseudonymise: bool = True
    date_shift_days: int = 0             # 0 = keep dates
    include_sqi: bool = True
    include_pyramid: bool = True
    compression: int = 4                 # gzip level


def unique_path(path: str | Path) -> Path:
    """Never overwrite: add _1, _2, ... if the file exists."""
    p = Path(path)
    if not p.exists():
        return p
    k = 1
    while (q := p.with_name(f"{p.stem}_{k}{p.suffix}")).exists():
        k += 1
    return q


def pseudonym(subject: str, source_name: str) -> str:
    base = subject or source_name
    return "S-" + hashlib.sha256(base.encode("utf8")).hexdigest()[:10].upper()


def _cols(g: h5py.Group, cols: dict, data: dict, comp: int):
    for name, dtype in cols.items():
        v = np.asarray(data[name]).astype(dtype)
        g.create_dataset(name, data=v, compression="gzip" if comp and len(v) > 1000 else None,
                         compression_opts=comp if comp and len(v) > 1000 else None)


def _str_ds(g: h5py.Group, name: str, items: list[str]):
    g.create_dataset(name, data=np.array(items, dtype=object), dtype=h5py.string_dtype("utf-8"))


def write_leh(session, path: str | Path, opts: ExportOptions | None = None, progress=None) -> Path:
    opts = opts or ExportOptions()
    s = session
    if not s.has_results():
        raise ValueError("Analyse the recording before exporting.")
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    sig = s.sig
    with h5py.File(tmp, "w") as f:
        f.attrs.update(schema=SCHEMA, tool="Long ECG Harmonizer", tool_version=__version__,
                       created_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        # ---- metadata
        m = f.create_group("metadata")
        start = s.info.start_time
        if start is not None and opts.date_shift_days:
            start = start + timedelta(days=opts.date_shift_days)
        src_name = Path(s.info.path).name
        subj = pseudonym(s.info.subject_id, src_name) if opts.pseudonymise else (s.info.subject_id or "")
        m.attrs.update(subject_id=subj, pseudonymised=bool(opts.pseudonymise), device=s.info.device or "",
                       start_time=start.isoformat() if start else "", date_shift_days=int(opts.date_shift_days),
                       source_file=src_name if not opts.pseudonymise else subj + Path(src_name).suffix,
                       source_format=s.info.format, source_sha256=s.source_sha256 or "",
                       source_lead=s.lead.name, source_fs=float(sig.source_fs), duration_s=float(sig.duration_s))
        # ---- signal (streamed)
        g = f.create_group("signal")
        n = sig.n_samples
        chunk = int(sig.fs * 60)
        ds = g.create_dataset("ECG", shape=(n,), dtype="int16", chunks=(min(chunk, max(n, 1)),),
                              compression="gzip", compression_opts=opts.compression, shuffle=True)
        step = chunk * 60
        for a in range(0, n, step):
            ds[a: a + step] = sig.data[a: a + step]
            if callable(progress):
                progress(0.8 * min(1.0, (a + step) / n))
        ds.attrs.update(fs=float(sig.fs), gain=float(sig.gain), baseline=0.0, unit="mV", lead_name=s.lead.name,
                        clip_value=int(CLIP_VALUE), source_fs=float(sig.source_fs))
        # ---- beats
        b = s.beats
        bg = f.create_group("beats")
        data = {"r_sample": b.r_sample.to_numpy(), "r_time_s": b.r_time_s.to_numpy(),
                "label": b.quality.to_numpy(), "label_algorithm": b.quality.to_numpy(),
                "reason": b.reason_codes.to_numpy(),
                "cluster": b["cluster"].to_numpy() if "cluster" in b else np.full(len(b), -1),
                "confirmed": b.confirmed.to_numpy(), "classify_ok": b.classify_ok.to_numpy(),
                "rr_only_ok": b.rr_only_ok.to_numpy(), "qtc_ok": b.qtc_ok.to_numpy()}
        _cols(bg, BEAT_COLUMNS, data, opts.compression)
        if opts.include_sqi:
            from ..core.session import SQI_COLUMNS
            sg = bg.create_group("sqi")
            for c in SQI_COLUMNS:
                if c in b:
                    sg.create_dataset(c, data=b[c].to_numpy().astype(np.float32), compression="gzip",
                                      compression_opts=opts.compression)
        if all(c in b for c in ("p_good", "p_medium", "p_bad")):
            pg_ = bg.create_group("proba")
            for c in ("p_good", "p_medium", "p_bad"):
                pg_.create_dataset(c, data=b[c].to_numpy().astype(np.float32), compression="gzip",
                                   compression_opts=opts.compression)
        # ---- quality
        r = s.results
        q = f.create_group("quality")
        sgm = q.create_group("segments")
        _cols(sgm, {"start_s": "float64", "end_s": "float64", "class": "uint8", "reason": "uint16"},
              {"start_s": r.segments.start, "end_s": r.segments.end, "class": r.segments.cls,
               "reason": r.segments.reason}, opts.compression)
        ps = q.create_dataset("per_second", data=r.per_second.astype(np.uint8), compression="gzip")
        ps.attrs["convention"] = ("worse label of the two beats around the centre of each second; "
                                  "seconds in gaps > 2 s without beats are Bad")
        sm = r.summary
        q.attrs.update(hours_good=sm.seconds[1] / 3600, hours_medium=sm.seconds[2] / 3600,
                       hours_bad=sm.seconds[3] / 3600, n_beats=sm.n_beats, longest_bad_s=sm.longest_bad_s,
                       usable_hours_rr=sm.usable_h.get("rr_only_ok", 0.0),
                       usable_hours_beat_classification=sm.usable_h.get("classify_ok", 0.0),
                       usable_hours_qtc=sm.usable_h.get("qtc_ok", 0.0), median_hr_bpm=sm.mean_hr)
        # ---- annotations
        a = f.create_group("annotations")
        bm = a.create_group("bookmarks")
        bm.create_dataset("time_s", data=np.array([t for t, _ in s.bookmarks], dtype=np.float64))
        _str_ds(bm, "text", [x for _, x in s.bookmarks])
        ed = a.create_group("edits")
        for c, dt in (("start_s", "float64"), ("end_s", "float64"), ("label", "uint8")):
            ed.create_dataset(c, data=np.zeros(0, dt))
        _str_ds(ed, "time_utc", [])
        ev = a.create_group("source_events")
        evs = s.info.events or []
        ev.create_dataset("onset_s", data=np.array([e[0] for e in evs], dtype=np.float64))
        ev.create_dataset("duration_s", data=np.array([e[1] for e in evs], dtype=np.float64))
        _str_ds(ev, "text", [e[2] for e in evs])
        # ---- display pyramid
        if opts.include_pyramid and s.pyramid is not None:
            pg = f.create_group("display_pyramid")
            for fac, (lo, hi) in s.pyramid.levels.items():
                for nm, v in (("min", lo), ("max", hi)):
                    d = pg.create_dataset(f"{fac}_{nm}", data=v, compression="gzip")
                    d.attrs["factor"] = int(fac)
        # ---- provenance
        pv = f.create_group("provenance")
        pv.attrs.update(**{k: (v if v is not None else "") for k, v in s.provenance().items()})
        if callable(progress):
            progress(1.0)
    final = unique_path(path)
    tmp.replace(final)
    return final

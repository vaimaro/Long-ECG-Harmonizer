"""Train the LightGBM quality model shipped with the Long ECG Harmonizer.

Recipe = experiment results_butqdb_v4_excl13h (KTU, Nov 2026):
  * BUT QDB beat features from results_butqdb_v2/features (26 features, classify.FEATURES)
  * reference = consensus annotation (ref_cons); beats with ref 0 (not annotated) are not used
  * the 13-h signal-loss interval at the start of record 105001 (samples < 47 323 379) is excluded
  * LGBMClassifier(n_estimators=300, learning_rate=0.05, num_leaves=31, min_child_samples=50,
    subsample=0.8, subsample_freq=1, colsample_bytree=0.8, class_weight="balanced", random_state=0)
  * at most 400 000 training beats, all Bad beats kept, rest sampled with numpy default_rng(0)
  * predicted class = argmax of probabilities, followed by a 5-beat median filter

  python tools/train_lgbm_model.py <features folder> [--verify-loso] [--variant tw --name lgbm_butqdb_v5tw]

Features: results_butqdb_v2/features (*_beats.csv.gz, original detector) or a folder with
<record>_<variant>.parquet files (e.g. produced with the T-wave-rejecting detector, app 0.5).

--verify-loso first re-runs the v4 leave-one-subject-out evaluation and checks the pooled beat-level
kappa (0.6642 in butqdb_loso_metrics_excl13h.json), then trains the final model on all 18 recordings
and writes long_ecg_harmonizer/models/lgbm_butqdb_v4.txt (+ .json with provenance).
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.ndimage import median_filter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from long_ecg_harmonizer.ecgquality.classify import FEATURES  # noqa: E402

CUT_105001 = 47323379
MAX_TRAIN = 400_000
PARAMS = dict(n_estimators=300, learning_rate=0.05, num_leaves=31, min_child_samples=50, subsample=0.8,
              subsample_freq=1, colsample_bytree=0.8, class_weight="balanced", random_state=0, verbose=-1, n_jobs=1)


def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def load(feat: Path, variant: str | None = None) -> pd.DataFrame:
    parts = []
    files = sorted(feat.glob(f"*_{variant}.parquet")) if variant else sorted(feat.glob("*_beats.csv.gz"))
    for f in files:
        b = pd.read_parquet(f) if variant else pd.read_csv(f, dtype={"record": str})
        b["record"] = b["record"].astype(str)
        rid = f.name.split("_")[0]
        if rid == "105001":
            b.loc[b.r_sample.to_numpy() < CUT_105001, ["ref_a1", "ref_a2", "ref_a3", "ref_cons"]] = 0
        parts.append(b)
    allb = pd.concat(parts, ignore_index=True)
    allb["subject"] = allb.record.str[:3]
    return allb


def subsample(idx, y, n_max, rng):
    if len(idx) <= n_max:
        return idx
    bad = idx[y[idx] == 3]
    rest = idx[y[idx] != 3]
    k = max(n_max - len(bad), 0)
    return np.sort(np.r_[bad, rng.choice(rest, size=min(k, len(rest)), replace=False)])


def kappa(a, b):
    C = np.zeros((3, 3))
    np.add.at(C, (a - 1, b - 1), 1)
    n = C.sum()
    po = np.trace(C) / n
    pe = (C.sum(0) * C.sum(1)).sum() / n ** 2
    return (po - pe) / (1 - pe)


def main():
    feat = Path(sys.argv[1])
    variant = _arg("--variant", None)
    name = _arg("--name", "lgbm_butqdb_v4")
    allb = load(feat, variant)
    X = allb[FEATURES].astype(float)
    ref = allb.ref_cons.to_numpy()
    if "--verify-loso" in sys.argv:
        rng = np.random.default_rng(0)
        pred = np.zeros(len(allb), np.int8)
        for s in sorted(allb.subject.unique()):
            test = allb.subject.to_numpy() == s
            tr = subsample(np.flatnonzero(~test & (ref > 0)), ref, MAX_TRAIN, rng)
            clf = lgb.LGBMClassifier(**PARAMS).fit(X.iloc[tr], ref[tr])
            p = clf.predict_proba(X[test])
            full = np.zeros((test.sum(), 3))
            for j, c in enumerate(clf.classes_):
                full[:, int(c) - 1] = p[:, j]
            pred[test] = (full.argmax(1) + 1).astype(np.int8)
        rec = allb.record.to_numpy()
        for r in np.unique(rec):
            m = rec == r
            pred[m] = median_filter(pred[m], size=5, mode="nearest")
        m = ref > 0
        k = kappa(ref[m], pred[m])
        print(f"LOSO pooled beat kappa: {k:.4f} (v4: 0.6642)")
    rng = np.random.default_rng(0)
    tr = subsample(np.flatnonzero(ref > 0), ref, MAX_TRAIN, rng)
    clf = lgb.LGBMClassifier(**PARAMS).fit(X.iloc[tr], ref[tr])
    out = ROOT / "long_ecg_harmonizer" / "models"
    out.mkdir(exist_ok=True)
    mp = out / f"{name}.txt"
    clf.booster_.save_model(str(mp))
    meta = dict(name="LightGBM, BUT QDB all 18 recordings, recipe results_butqdb_v4_excl13h"
                + (", features from the T-wave-rejecting R-peak detector (app 0.5)" if variant == "tw" else ""),
                t_wave_rejection=variant == "tw",
                classes=[int(c) for c in clf.classes_], features=list(FEATURES), params={k: v for k, v in PARAMS.items()},
                n_train_beats=int(len(tr)), class_counts={int(c): int((ref[tr] == c).sum()) for c in (1, 2, 3)},
                records=sorted(allb.record.unique().tolist()), excluded="105001 samples < 47323379 (signal loss)",
                smoothing_beats=5, lightgbm_version=lgb.__version__,
                created_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                sha256=hashlib.sha256(mp.read_bytes()).hexdigest(),
                expected_performance="LOSO on BUT QDB (v4): beat kappa 0.664, per-second kappa 0.650")
    if "--expected" in sys.argv:
        meta["expected_performance"] = _arg("--expected", "")
    (out / f"{name}.json").write_text(json.dumps(meta, indent=2))
    print(f"trained on {len(tr):,} beats -> {mp.name}", meta["class_counts"])


if __name__ == "__main__":
    main()

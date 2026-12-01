"""LightGBM beat-quality classifier. Two models trained on all 18 BUT QDB recordings with the recipe of
experiment results_butqdb_v4_excl13h (see tools/train_lgbm_model.py and models/*.json):

* lgbm_butqdb_v5tw - features from the R-peak detector with T-wave rejection (default since 0.5)
* lgbm_butqdb_v4   - features from the original detector (reproduces paper v44 / app 0.2-0.4)

The model must match the detector that produced the features, so it is chosen by t_wave_rejection."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.ndimage import median_filter

MODEL_DIR = Path(__file__).resolve().parents[1] / "models"
MODELS = {True: "lgbm_butqdb_v5tw", False: "lgbm_butqdb_v4"}
PROBA_COLS = ["p_good", "p_medium", "p_bad"]


def model_file(tw: bool = True) -> Path:
    return MODEL_DIR / f"{MODELS[bool(tw)]}.txt"


def available(tw: bool = True) -> bool:
    try:
        import lightgbm  # noqa: F401
    except Exception:
        return False
    return model_file(tw).exists()


@lru_cache(maxsize=2)
def _model(tw: bool):
    import lightgbm as lgb
    return lgb.Booster(model_file=str(model_file(tw)))


@lru_cache(maxsize=2)
def meta(tw: bool = True) -> dict:
    p = MODEL_DIR / f"{MODELS[bool(tw)]}.json"
    return json.loads(p.read_text()) if p.exists() else {}


def predict_proba(beats: pd.DataFrame, tw: bool = True) -> np.ndarray:
    """(n, 3) probabilities for Good, Medium, Bad."""
    m = meta(tw)
    X = beats[m.get("features")].astype(float).to_numpy()
    p = _model(bool(tw)).predict(X)
    out = np.zeros((len(beats), 3))
    for j, c in enumerate(m.get("classes", [1, 2, 3])):
        out[:, int(c) - 1] = p[:, j]
    return out


def label(proba: np.ndarray, smooth: int = 5) -> np.ndarray:
    q = (proba.argmax(1) + 1).astype(np.int8)
    return median_filter(q, size=smooth, mode="nearest") if smooth > 1 and len(q) else q

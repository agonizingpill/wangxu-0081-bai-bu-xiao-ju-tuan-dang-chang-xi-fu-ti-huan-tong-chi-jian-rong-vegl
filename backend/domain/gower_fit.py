"""Learn a mixed-feature wardrobe fitting vote from audited historical trials.

The Gower-style distance mixes range-scaled numeric gaps with categorical
mismatches, then takes the five nearest historical trials and returns their
accepted-rate weighted vote. The hot distance matrix is vectorised with
numpy; a pure-Python fallback keeps the module usable without numpy.
"""
from hashlib import sha256
import json

from core.errors import DomainError

NUMERIC = ("chest_gap", "height_gap", "stretch")
CATEGORICAL = ("palette_match", "silhouette_match", "quick_fit")

try:  # numpy is a declared backend dependency; the fallback mirrors the maths.
    import numpy as np
except Exception:  # pragma: no cover - defensive
    np = None


def _digest(history):
    return sha256(json.dumps(history, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def fit(history):
    if len(history) < 12 or len({row["accepted"] for row in history}) < 2:
        raise DomainError(409, "Fit history needs at least twelve accepted and rejected wardrobe trials")
    digest = _digest(history)

    if np is not None:
        return _fit_numpy(history, digest)
    return _fit_python(history, digest)


def _fit_python(history, digest):
    ranges = {k: max(r[k] for r in history) - min(r[k] for r in history) for k in NUMERIC}

    def vote(features):
        def distance(row):
            scaled = [min(1, abs(features[k] - row[k]) / ranges[k]) for k in NUMERIC if ranges[k] > 0]
            mismatches = [float(features[k] != row[k]) for k in CATEGORICAL]
            terms = scaled + mismatches
            return sum(terms) / len(terms)

        ranked = sorted(((distance(row), row["ref"], row["accepted"]) for row in history))[:5]
        weights = [1 / (.05 + candidate[0]) for candidate in ranked]
        probability = sum(w * row[2] for row, w in zip(ranked, weights, strict=True)) / sum(weights)
        return round(probability, 6), round(ranked[0][0], 6)

    return vote, digest


def _fit_numpy(history, digest):
    numeric = np.asarray([[float(r[k]) for k in NUMERIC] for r in history], dtype=float)
    categorical = np.asarray(
        [[1.0 if r[k] else 0.0 for k in CATEGORICAL] for r in history], dtype=float)
    accepted = np.asarray([1.0 if r["accepted"] else 0.0 for r in history], dtype=float)
    ranges = numeric.max(axis=0) - numeric.min(axis=0)
    active = [i for i in range(len(NUMERIC)) if ranges[i] > 0]
    active_ranges = ranges[active]

    def vote(features):
        f_num = np.asarray([float(features[k]) for k in NUMERIC], dtype=float)
        f_cat = np.asarray(
            [1.0 if features[k] else 0.0 for k in CATEGORICAL], dtype=float)
        num_terms = np.minimum(
            1.0, np.abs(f_num[active][None, :] - numeric[:, active]) / active_ranges[None, :])
        cat_terms = np.abs(f_cat[None, :] - categorical)
        terms = np.concatenate([num_terms, cat_terms], axis=1)
        distances = terms.sum(axis=1) / terms.shape[1]
        nearest = np.argsort(distances)[:5]
        d5 = distances[nearest]
        labels = accepted[nearest]
        weights = 1.0 / (0.05 + d5)
        probability = float((weights * labels).sum() / weights.sum())
        return round(probability, 6), round(float(distances[nearest[0]]), 6)

    return vote, digest

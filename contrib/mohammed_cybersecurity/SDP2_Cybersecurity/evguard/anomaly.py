"""Frozen, clean-calibrated anomaly policy. A score is not attack probability."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import IsolationForest


FEATURE_SCHEMA = ["log1p_energy_kwh", "sin_hour", "cos_hour", "sin_weekday", "cos_weekday"]


def features(packets):
    result = []
    for packet in packets:
        dt = datetime.fromisoformat(packet["measurement_timestamp_utc"].replace("Z", "+00:00"))
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise ValueError('An aware measurement timestamp is required')
        dt = dt.astimezone(timezone.utc)
        energy = float(packet["energy_kwh"])
        if not np.isfinite(energy) or energy < 0:
            raise ValueError("The deterministic validator must reject invalid energy first")
        hour, day = 2 * np.pi * dt.hour / 24, 2 * np.pi * dt.weekday() / 7
        result.append([np.log1p(energy), np.sin(hour), np.cos(hour), np.sin(day), np.cos(day)])
    return np.asarray(result, dtype=float)


class FrozenIsolationForest:
    """Fit on clean training only, select a lower-tail threshold on clean validation.

    The detector is stateless during inference; features never include scenario labels.
    Trust100/40 is an explicit uncalibrated project policy, not a probability.
    """

    def __init__(self, model, threshold, metadata):
        self.model = model
        self.threshold = float(threshold)
        self.metadata = metadata

    @classmethod
    def fit(cls, train, calibration, seed=17, validation_tail=0.01):
        if not train or not calibration:
            raise ValueError("Nonempty separate chronological training and calibration required")
        train_times = [datetime.fromisoformat(r['measurement_timestamp_utc']) for r in train]
        val_times = [datetime.fromisoformat(r['measurement_timestamp_utc']) for r in calibration]
        if max(train_times) >= min(val_times):
            raise ValueError("Training must strictly precede calibration")
        model = IsolationForest(n_estimators=160, max_samples=min(256, len(train)),
                                contamination="auto", random_state=seed, n_jobs=1)
        model.fit(features(train))
        scores = model.score_samples(features(calibration))
        threshold = float(np.quantile(scores, validation_tail))
        metadata = {
            "policy_version":"if-calendar-v1", "feature_schema":FEATURE_SCHEMA,
            "model_seed":seed, "n_estimators":160, "max_samples":min(256, len(train)),
            "sklearn_version":sklearn.__version__, "validation_tail":validation_tail,
            "threshold":threshold, "calibration_observed_fpr":float(np.mean(scores < threshold)),
            "train_rows":len(train), "calibration_rows":len(calibration),
            "train_start":min(train_times).isoformat(), "train_end":max(train_times).isoformat(),
            "calibration_start":min(val_times).isoformat(), "calibration_end":max(val_times).isoformat(),
            "threshold_candidates":[{"validation_tail":q,"threshold":float(np.quantile(scores,q))}
                                    for q in [0.005,0.01,0.02,0.05]],
            "score_interpretation":"Lower score_samples values are more unusual; not malicious probability.",
            "trust_policy":"100 for statistically ordinary valid packets; 40 if score<threshold. Hard rule failures override this policy with zero.",
            "frozen":True, "future_or_attack_data_used":False,
        }
        return cls(model, threshold, metadata)

    def assess_many(self, packets):
        scores = self.model.score_samples(features(packets))
        return [{"is_anomaly":bool(s < self.threshold),"score":float(s),
                 "threshold":self.threshold,"trust_score":40.0 if s < self.threshold else 100.0}
                for s in scores]

    def assess(self, packet):
        return self.assess_many([packet])[0]

    def save(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, directory / "isolation_forest.joblib")
        (directory / "model_metadata.json").write_text(json.dumps(self.metadata,indent=2)+'\n',encoding='utf-8')

    @classmethod
    def load(cls, path):
        """Load only a trusted local artifact: joblib/pickle can execute arbitrary code."""
        obj = joblib.load(path)
        if not isinstance(obj,cls):
            raise TypeError("Wrong detector artifact")
        return obj

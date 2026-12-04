"""Advisory detector for forecast residuals and persistent changes.

Residuals compare incoming energy with the earlier +1 h median forecast. Scale
and thresholds come from earlier clean calibration pairs. Without a forecast,
the seasonal-residual detector is used. The research results did not support
automatic rejection. Protocol: data/security/studies/PREREGISTRATION_v20_2.json."""

from __future__ import annotations

from typing import Any, Callable, Optional

import numpy as np

from app.security import contextual_v2 as c2v

LAMBDA = c2v.LAMBDA


def fit_params(pairs: list[tuple[float, float]], train_mean: float) -> dict[str, Any]:
    """pairs = [(actual, p50)] from clean calibration (chronologically before use)."""
    r = np.asarray([a - p for a, p in pairs], dtype=float)
    scale = float(1.4826 * np.median(np.abs(r - np.median(r))) + 0.1 * max(train_mean, 1e-6))
    zs = list(r / scale)
    return {"version": "forecast-residual-1.0", "scale": scale, "tau": float(np.quantile(np.abs(zs), 0.995)),
            "h": c2v._first(c2v.GRID_E, lambda g: c2v.ewma_alarms(zs, g)), "calibration_pairs": len(pairs),
            "train_mean": float(train_mean)}


class ForecastResidualDetector:
    version = "forecast-residual-1.0"

    def __init__(self, params: dict[str, Any], predictor: Callable[[Any], Optional[float]], state: Optional[dict] = None,
                 fallback=None, label: str = "Forecast-Residual Detector"):
        self.p, self.predictor, self.fallback, self.label = params, predictor, fallback, label
        self.state = dict(state or {"e": 0.0})

    def assess(self, packet: dict[str, Any]) -> dict[str, Any]:
        from app.security.evguard_v1.core import parse_time
        t = parse_time(packet["measurement_timestamp_utc"])
        x = float(packet["energy_kwh"])
        p50 = None
        try:
            p50 = self.predictor(t)
        except Exception:  # noqa: BLE001 — a missing forecast falls back, never fails ingestion
            p50 = None
        if p50 is None:
            if self.fallback is None:
                return {"is_anomaly": False, "score": 0.0, "threshold": 0.0, "trust_score": 100.0,
                        "detector": f"{self.label} (no forecast for this hour — not scored)", "detail": {"forecast_p50": None}}
            r = self.fallback.assess(packet)
            return {**r, "detector": "Contextual Anomaly Detector (fallback: no +1 h forecast for this hour)"}
        z = (x - p50) / self.p["scale"]
        e = LAMBDA * c2v._clip(z) + (1 - LAMBDA) * float(self.state.get("e", 0.0))
        self.state["e"] = e
        flag = abs(e) > self.p["h"] or abs(z) > self.p["tau"]
        return {"is_anomaly": bool(flag), "score": float(max(abs(e) / self.p["h"], abs(z) / self.p["tau"])), "threshold": 1.0,
                "trust_score": 40.0 if flag else 100.0, "detector": self.label,
                "detail": {"forecast_p50_kwh": round(p50, 4), "residual_z": round(z, 3), "ewma": round(e, 3),
                           "tau": round(self.p["tau"], 3), "h": round(self.p["h"], 3)}}

"""Contextual / residual / CUSUM detector candidates (v20.1, pre-registered in research/security_detection/PREREGISTRATION.json).

Pure functions plus small JSON-serialisable parameter dicts (no pickles). Fitted on clean training, thresholds from
clean calibration only. The reference (training median / MAD) is never updated at run time, so an undetected accepted
attack cannot shift it. Missing hours are skipped, never zero-filled.

Definitions (verbatim from the pre-registration):
  C1 contextual robust z, C2 seasonal residual, C3 two-sided CUSUM on clipped C1 z (k = 0.5), C4 = C1(0.5 %) OR C3(0.5 %).
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Iterable, Optional, Sequence

import numpy as np

FLOOR_FRACTION = 0.1
CUSUM_K = 0.5
CLIP = 5.0
H_GRID = [round(0.5 * i, 1) for i in range(1, 101)]


def how(ts: datetime) -> int:
    """Hour-of-week index on the series' own clock (weekday*24 + hour)."""
    return ts.weekday() * 24 + ts.hour


def fit_reference(times: Sequence[datetime], values: Sequence[float]) -> dict[str, Any]:
    vals = np.asarray(values, dtype=float)
    mean = float(vals.mean()) if len(vals) else 0.0
    floor = FLOOR_FRACTION * mean + 1e-6
    bins: dict[int, list[float]] = {}
    hod: dict[int, list[float]] = {}
    for t, v in zip(times, vals):
        bins.setdefault(how(t), []).append(float(v))
        hod.setdefault(t.hour, []).append(float(v))
    med, scale = [], []
    for k in range(168):
        pool = bins.get(k, [])
        if len(pool) < 4:
            pool = hod.get(k % 24, []) or list(vals)
        arr = np.asarray(pool, dtype=float)
        m = float(np.median(arr))
        mad = float(np.median(np.abs(arr - m)))
        med.append(m)
        scale.append(1.4826 * mad + floor)
    return {"median": med, "scale": scale, "train_mean": mean, "floor": floor}


def z_score(ref: dict[str, Any], t: datetime, x: float) -> float:
    k = how(t)
    return (float(x) - ref["median"][k]) / ref["scale"][k]


def expected_c2(ref: dict[str, Any], t: datetime, history: dict[datetime, float]) -> float:
    from datetime import timedelta
    cands = [history.get(t - timedelta(hours=24)), history.get(t - timedelta(hours=168)), ref["median"][how(t)]]
    vals = [c for c in cands if c is not None and math.isfinite(c)]
    return float(np.median(vals))


def fit_c2_scale(ref: dict[str, Any], times, values) -> float:
    hist = {t: float(v) for t, v in zip(times, values)}
    res = [float(v) - expected_c2(ref, t, hist) for t, v in zip(times, values)]
    arr = np.asarray(res, dtype=float)
    return float(1.4826 * np.median(np.abs(arr - np.median(arr))) + ref["floor"])


def cusum_alarm_fraction(zs: Iterable[float], h: float, k: float = CUSUM_K) -> float:
    sp = sn = 0.0
    n = alarms = 0
    for z in zs:
        if z is None or not math.isfinite(z):
            continue
        u = max(-CLIP, min(CLIP, z))
        sp = max(0.0, sp + u - k)
        sn = max(0.0, sn - u - k)
        n += 1
        if sp > h or sn > h:
            alarms += 1
            if sp > h:
                sp = 0.0
            if sn > h:
                sn = 0.0
    return alarms / n if n else 0.0


def choose_h(zs: list[float], target: float) -> float:
    for h in H_GRID:
        if cusum_alarm_fraction(zs, h) <= target:
            return h
    return H_GRID[-1]


def fit_all(train: list[tuple[datetime, float]], calib: list[tuple[datetime, float]]) -> dict[str, Any]:
    """Fit C1–C4 on clean training; thresholds from clean calibration (chronologically after training)."""
    if not train or not calib or max(t for t, _ in train) >= min(t for t, _ in calib):
        raise ValueError("Training must strictly precede calibration")
    tt, tv = zip(*train)
    ref = fit_reference(tt, tv)
    cz = [z_score(ref, t, v) for t, v in calib]
    absz = np.abs(np.asarray(cz))
    tau1 = float(np.quantile(absz, 0.99))
    tau1_half = float(np.quantile(absz, 0.995))
    s2 = fit_c2_scale(ref, tt, tv)
    hist = {t: v for t, v in train}
    z2 = []
    for t, v in calib:
        z2.append(abs((v - expected_c2(ref, t, hist)) / s2))
        hist[t] = v
    tau2 = float(np.quantile(np.asarray(z2), 0.99))
    h1 = choose_h(cz, 0.01)
    h_half = choose_h(cz, 0.005)
    return {"version": "contextual-1.0", "reference": ref, "c1_tau": tau1, "c1_tau_half": tau1_half, "c2_scale": s2,
            "c2_tau": tau2, "c3_h": h1, "c3_h_half": h_half, "cusum_k": CUSUM_K,
            "train_rows": len(train), "calibration_rows": len(calib),
            "train_end": max(tt).isoformat(), "calibration_end": max(t for t, _ in calib).isoformat()}


class StreamDetector:
    """Stateful evaluator for one stream and one candidate (C1, C2, C3 or C4)."""

    def __init__(self, params: dict[str, Any], candidate: str, state: Optional[dict[str, Any]] = None):
        if candidate not in ("C1", "C2", "C3", "C4"):
            raise ValueError("candidate must be C1, C2, C3 or C4")
        self.p, self.candidate = params, candidate
        self.state = state or {"sp": 0.0, "sn": 0.0}
        self.history: dict[datetime, float] = {}

    @property
    def version(self) -> str:
        return f"{self.p['version']}:{self.candidate}"

    def observe_accepted(self, t: datetime, x: float) -> None:
        """C2 uses accepted history only."""
        self.history[t] = float(x)

    def step(self, t: datetime, x: float) -> dict[str, Any]:
        ref = self.p["reference"]
        z = z_score(ref, t, x)
        c1 = abs(z) > self.p["c1_tau"]
        c1_half = abs(z) > self.p["c1_tau_half"]
        exp = expected_c2(ref, t, self.history)
        z2 = (x - exp) / self.p["c2_scale"]
        c2 = abs(z2) > self.p["c2_tau"]
        u = max(-CLIP, min(CLIP, z))
        k = self.p["cusum_k"]
        sp = max(0.0, self.state["sp"] + u - k)
        sn = max(0.0, self.state["sn"] - u - k)
        h = self.p["c3_h"] if self.candidate == "C3" else self.p["c3_h_half"]
        c3 = sp > h or sn > h
        if sp > h:
            sp = 0.0
        if sn > h:
            sn = 0.0
        self.state = {"sp": sp, "sn": sn}
        flag = {"C1": c1, "C2": c2, "C3": c3, "C4": c1_half or c3}[self.candidate]
        score = {"C1": abs(z), "C2": abs(z2), "C3": max(self.state["sp"], self.state["sn"]), "C4": abs(z)}[self.candidate]
        detail = {"z": round(z, 4), "expected_kwh": round(ref["median"][how(t)], 4), "residual_z": round(z2, 4),
                  "cusum_up": round(sp, 4), "cusum_down": round(sn, 4)}
        return {"is_anomaly": bool(flag), "score": float(score), "threshold": float(
            {"C1": self.p["c1_tau"], "C2": self.p["c2_tau"], "C3": h, "C4": self.p["c1_tau_half"]}[self.candidate]),
            "trust_score": 40.0 if flag else 100.0, "detector": self.version, "detail": detail}

    # Engine interface (Mohammed's detector protocol: assess(packet) -> dict)
    def assess(self, packet: dict[str, Any]) -> dict[str, Any]:
        from app.security.evguard_v1.core import parse_time
        t = parse_time(packet["measurement_timestamp_utc"])
        return self.step(t, float(packet["energy_kwh"]))

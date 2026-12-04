"""Research candidates for detecting persistent changes in seasonal residuals.

D1 checks persistence, D2 uses EWMA and D3 uses CUSUM. Thresholds are calibrated
on clean data. These candidates did not meet the promotion rule for runtime use.
Protocol: data/security/studies/PREREGISTRATION_v20_2.json."""

from __future__ import annotations

from collections import deque
from datetime import datetime
from typing import Any, Optional

import numpy as np

from app.security import contextual as ctx

CLIP = 5.0
LAMBDA = 0.2
K = 0.5
WINDOW, NEEDED = 6, 4
GRID_P = [round(0.25 * i, 2) for i in range(1, 25)]
GRID_E = [round(0.05 * i, 2) for i in range(2, 201)]
GRID_H = [round(0.5 * i, 1) for i in range(1, 101)]


def _clip(z: float) -> float:
    return max(-CLIP, min(CLIP, z))


def calibration_z(params: dict[str, Any], train, calib) -> list[float]:
    ref, scale = params["reference"], params["c2_scale"]
    hist = {t: v for t, v in train}
    out = []
    for t, v in calib:
        out.append((v - ctx.expected_c2(ref, t, hist)) / scale)
        hist[t] = v
    return out


def persistence_alarms(zs, tp) -> float:
    win: deque = deque(maxlen=WINDOW)
    n = a = 0
    for z in zs:
        win.append(z)
        n += 1
        if sum(1 for x in win if x > tp) >= NEEDED or sum(1 for x in win if x < -tp) >= NEEDED:
            a += 1
    return a / n if n else 0.0


def ewma_alarms(zs, h) -> float:
    e = 0.0
    a = 0
    for z in zs:
        e = LAMBDA * _clip(z) + (1 - LAMBDA) * e
        a += abs(e) > h
    return a / len(zs) if zs else 0.0


def cusum_alarms(zs, h) -> float:
    sp = sn = 0.0
    a = 0
    for z in zs:
        u = _clip(z)
        sp, sn = max(0.0, sp + u - K), max(0.0, sn - u - K)
        if sp > h or sn > h:
            a += 1
            sp = 0.0 if sp > h else sp
            sn = 0.0 if sn > h else sn
    return a / len(zs) if zs else 0.0


def _first(grid, f, target=0.005):
    for g in grid:
        if f(g) <= target:
            return g
    return grid[-1]


def fit_v2(train, calib) -> dict[str, Any]:
    p = ctx.fit_all(train, calib)
    zs = calibration_z(p, train, calib)
    absz = np.abs(np.asarray(zs))
    p.update({"version": "contextual-2.0", "c2_tau_half": float(np.quantile(absz, 0.995)),
              "d1_tau_p": _first(GRID_P, lambda g: persistence_alarms(zs, g)),
              "d2_h": _first(GRID_E, lambda g: ewma_alarms(zs, g)),
              "d3_h": _first(GRID_H, lambda g: cusum_alarms(zs, g))})
    return p


class StreamDetectorV2:
    def __init__(self, params: dict[str, Any], candidate: str, state: Optional[dict[str, Any]] = None):
        if candidate not in ("D1", "D2", "D3"):
            raise ValueError("candidate must be D1, D2 or D3")
        self.p, self.candidate = params, candidate
        self.history: dict[datetime, float] = {}
        st = state or {}
        self.win = deque(st.get("win", []), maxlen=WINDOW)
        self.e = float(st.get("e", 0.0))
        self.sp, self.sn = float(st.get("sp", 0.0)), float(st.get("sn", 0.0))

    @property
    def state(self) -> dict[str, Any]:
        return {"win": list(self.win), "e": self.e, "sp": self.sp, "sn": self.sn}

    @property
    def version(self) -> str:
        return f"{self.p['version']}:{self.candidate}"

    def observe_accepted(self, t: datetime, x: float) -> None:
        self.history[t] = float(x)

    def step(self, t: datetime, x: float) -> dict[str, Any]:
        ref = self.p["reference"]
        z = (float(x) - ctx.expected_c2(ref, t, self.history)) / self.p["c2_scale"]
        if self.candidate == "D1":
            self.win.append(z)
            tp = self.p["d1_tau_p"]
            persistent = sum(1 for v in self.win if v > tp) >= NEEDED or sum(1 for v in self.win if v < -tp) >= NEEDED
            flag = abs(z) > self.p["c2_tau"] or persistent
            score = abs(z)
        elif self.candidate == "D2":
            self.e = LAMBDA * _clip(z) + (1 - LAMBDA) * self.e
            flag = abs(self.e) > self.p["d2_h"] or abs(z) > self.p["c2_tau_half"]
            score = abs(self.e)
        else:
            u = _clip(z)
            self.sp, self.sn = max(0.0, self.sp + u - K), max(0.0, self.sn - u - K)
            cus = self.sp > self.p["d3_h"] or self.sn > self.p["d3_h"]
            score = max(self.sp, self.sn)
            if self.sp > self.p["d3_h"]:
                self.sp = 0.0
            if self.sn > self.p["d3_h"]:
                self.sn = 0.0
            flag = cus or abs(z) > self.p["c2_tau_half"]
        return {"is_anomaly": bool(flag), "score": float(score), "residual_z": float(z), "trust_score": 40.0 if flag else 100.0}

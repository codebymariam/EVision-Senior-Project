"""Forecasting methods for the KU data-scarcity transfer study (pure functions).

All methods work on per-day energy (kWh/day) and receive ONLY information available
at the forecast origin:
    target  : Hist of the pseudo-new site's revealed months (k months ending at origin)
    sources : {site: Hist} of other sites, every month <= origin
Forecasts are returned in kWh/day for target months origin+1 .. origin+H.
`build_case` performs the truncation; methods never see later data.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np


@dataclass(frozen=True)
class Hist:
    idx: tuple[int, ...]          # month index (year*12 + month-1), strictly consecutive
    y: tuple[float, ...]          # kWh per day
    rated_kw: float | None = None

    def __post_init__(self):
        assert len(self.idx) == len(self.y)
        assert all(b == a + 1 for a, b in zip(self.idx, self.idx[1:])), "history must be consecutive"


@dataclass(frozen=True)
class Case:
    target_site: str
    origin: int                   # month index of the last revealed month
    k: int
    target: Hist
    sources: dict = field(hash=False)   # {site: Hist}, all months <= origin
    horizons: tuple[int, ...]


def build_case(site: str, series: dict[str, Hist], origin: int, k: int, horizons) -> Case | None:
    """Truncate: target = its k months ending at origin; sources = other sites' months <= origin."""
    h = series[site]
    if origin not in h.idx:
        return None
    end = h.idx.index(origin)
    start = end - k + 1
    if start < 0:
        return None
    tgt = Hist(h.idx[start:end + 1], h.y[start:end + 1], h.rated_kw)
    src = {}
    for s, hs in series.items():
        if s == site:
            continue
        keep = [i for i, m in enumerate(hs.idx) if m <= origin]
        if keep:
            src[s] = Hist(tuple(hs.idx[i] for i in keep), tuple(hs.y[i] for i in keep), hs.rated_kw)
    return Case(site, origin, k, tgt, src, tuple(horizons))


# ----------------------------------------------------------------------------- helpers
def cal(m: int) -> int:
    return m % 12


def source_index(sources: dict, origin: int, window: int = 36, min_obs: int = 2) -> dict[int, float] | None:
    """Pooled calendar-month index: each source normalised by its own mean over the window."""
    by: dict[int, list[float]] = {}
    for hs in sources.values():
        pairs = [(m, v) for m, v in zip(hs.idx, hs.y) if origin - window < m <= origin]
        if len(pairs) < 3:
            continue
        mu = float(np.mean([v for _, v in pairs]))
        if mu <= 0:
            continue
        for m, v in pairs:
            by.setdefault(cal(m), []).append(v / mu)
    if len(by) < 12 or min(len(v) for v in by.values()) < min_obs:
        return None
    idx = {c: float(np.mean(v)) for c, v in by.items()}
    g = float(np.mean(list(idx.values())))
    return {c: v / g for c, v in idx.items()}


class NotApplicable(Exception):
    pass


# ----------------------------------------------------------------------------- local methods
def f_naive(c: Case, cfg) -> np.ndarray:
    return np.repeat(c.target.y[-1], len(c.horizons))


def f_mean(c: Case, cfg) -> np.ndarray:
    return np.repeat(float(np.mean(c.target.y)), len(c.horizons))


def f_ses(c: Case, cfg) -> np.ndarray:
    y = np.asarray(c.target.y, float)
    best = None
    for a in cfg["methods"]["ses_grid"]:
        lvl, sse = y[0], 0.0
        for t in range(1, len(y)):
            sse += (y[t] - lvl) ** 2
            lvl = a * y[t] + (1 - a) * lvl
        if best is None or sse < best[0] - 1e-12:
            best = (sse, a, lvl)
    return np.repeat(best[2], len(c.horizons))


def f_snaive(c: Case, cfg) -> np.ndarray:
    if c.k < 12:
        raise NotApplicable("seasonal naive needs >= 12 revealed months")
    look = dict(zip(c.target.idx, c.target.y))
    return np.array([look[c.origin + h - 12 * ((h - 1) // 12 + 1)] for h in c.horizons])


# ----------------------------------------------------------------------------- transfer methods
def f_transfer_profile(c: Case, cfg) -> np.ndarray:
    sc = cfg["methods"]["source_index"]
    ix = source_index(c.sources, c.origin, sc["window_months"], sc["min_obs_per_calendar_month"])
    if ix is None:
        raise NotApplicable("source seasonal index unavailable")
    n = min(6, c.k)
    des = [v / ix[cal(m)] for m, v in zip(c.target.idx[-n:], c.target.y[-n:])]
    level = float(np.mean(des))
    return np.array([level * ix[cal(c.origin + h)] for h in c.horizons])


def f_shrinkage_transfer(c: Case, cfg) -> np.ndarray:
    n0 = cfg["methods"]["shrinkage_n0"]
    w = n0 / (n0 + c.k)
    return w * f_transfer_profile(c, cfg) + (1 - w) * f_mean(c, cfg)


def f_level_shrink_per_kw(c: Case, cfg) -> np.ndarray:
    if c.target.rated_kw is None or any(hs.rated_kw is None for hs in c.sources.values()):
        raise NotApplicable("rated kW not known for every site")
    sc = cfg["methods"]["source_index"]
    ix = source_index(c.sources, c.origin, sc["window_months"], sc["min_obs_per_calendar_month"])
    if ix is None:
        raise NotApplicable("source seasonal index unavailable")
    src_lv = []
    for hs in c.sources.values():
        vals = [v / ix[cal(m)] / hs.rated_kw for m, v in zip(hs.idx, hs.y) if c.origin - 12 < m <= c.origin]
        if vals:
            src_lv.append(float(np.mean(vals)))
    if not src_lv:
        raise NotApplicable("no source level")
    mu_src = float(np.mean(src_lv))
    ybar = float(np.mean([v / ix[cal(m)] / c.target.rated_kw for m, v in zip(c.target.idx, c.target.y)]))
    n0 = cfg["methods"]["shrinkage_n0"]
    lv = (c.k * ybar + n0 * mu_src) / (c.k + n0) * c.target.rated_kw
    return np.array([lv * ix[cal(c.origin + h)] for h in c.horizons])


def _ridge_rows(h: Hist, mu: float, horizon: int, origin: int):
    X, Y = [], []
    y = h.y
    for t in range(2, len(y)):
        tm = h.idx[t] + horizon
        if tm > origin or t + horizon >= len(y):
            continue
        X.append(_feat(y[t], np.mean(y[t - 2:t + 1]), mu, tm))
        Y.append(y[t + horizon] / mu)
    return X, Y


def _feat(lag1, mean3, mu, target_month):
    a = 2 * np.pi * cal(target_month) / 12
    return [lag1 / mu, mean3 / mu, np.sin(a), np.cos(a)]


def f_pooled_ridge(c: Case, cfg) -> np.ndarray:
    lam = cfg["methods"]["ridge_lambda"]
    win = cfg["methods"]["source_index"]["window_months"]
    mu_t = float(np.mean(c.target.y))
    if mu_t <= 0:
        raise NotApplicable("target mean is zero")
    out = []
    for h in c.horizons:
        X, Y = [], []
        for hs in list(c.sources.values()) + [c.target]:
            pairs = [(m, v) for m, v in zip(hs.idx, hs.y) if origin_window(m, c.origin, win)]
            if len(pairs) < 3:
                continue
            mu = float(np.mean([v for _, v in pairs]))
            if mu <= 0:
                continue
            sub = Hist(tuple(m for m, _ in pairs), tuple(v for _, v in pairs))
            x, yy = _ridge_rows(sub, mu, h, c.origin)
            X += x
            Y += yy
        if len(X) < 10:
            raise NotApplicable(f"only {len(X)} pooled training rows for h={h}")
        X, Y = np.asarray(X), np.asarray(Y)
        m_, s_ = X.mean(0), X.std(0)
        s_[s_ == 0] = 1.0
        Z = (X - m_) / s_
        ym = Y.mean()
        beta = np.linalg.solve(Z.T @ Z + lam * np.eye(Z.shape[1]), Z.T @ (Y - ym))
        y = c.target.y
        x0 = (np.asarray(_feat(y[-1], np.mean(y[-3:]), mu_t, c.origin + h)) - m_) / s_
        out.append(max(0.0, float(ym + x0 @ beta)) * mu_t)
    return np.array(out)


def origin_window(m: int, origin: int, win: int) -> bool:
    return origin - win < m <= origin


METHODS: dict[str, tuple[str, Callable]] = {
    "naive": ("LOCAL", f_naive),
    "mean": ("LOCAL", f_mean),
    "ses": ("LOCAL", f_ses),
    "snaive": ("LOCAL", f_snaive),
    "transfer_profile": ("TRANSFER", f_transfer_profile),
    "shrinkage_transfer": ("TRANSFER", f_shrinkage_transfer),
    "pooled_ridge": ("TRANSFER", f_pooled_ridge),
    "level_shrink_per_kw": ("TRANSFER_EXPLORATORY", f_level_shrink_per_kw),
}


def forecast(name: str, c: Case, cfg) -> np.ndarray:
    fam, fn = METHODS[name]
    p = np.maximum(0.0, np.asarray(fn(c, cfg), float))
    if not np.all(np.isfinite(p)):
        raise NotApplicable("non-finite forecast")
    return p

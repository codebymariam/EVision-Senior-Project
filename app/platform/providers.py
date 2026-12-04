"""Read-only evidence providers — one per workspace kind. Nothing here writes to any database.

* ``SessionProvider`` (Mall, Bus Station, Government Agency): immutable historical sessions from the workspace's own history
  database, loaded once into memory (≈ 60 k rows).
* ``KUProvider``: KU monthly metered energy (Main Campus by default) through app.ku_service (read-only session on evision_ku).
* ``ResearchProvider`` (External Research): the archived ACN-Data Caltech hourly aggregate used by the original security
  research (contrib/…/data/acn_hourly.csv, read-only). Hourly research measurements, not an operating site.

Every provider exposes the same period-series interface used by forecasting, replay, simulation, finance and sustainability:
``periods()`` → list of Period(start, end, energy_kwh, sessions, available_at) with the period total visible only from
``available_at`` (no look-ahead).
"""

from __future__ import annotations

import csv
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app.platform import store
from app.platform.workspaces import WORKSPACES

ROOT = Path(__file__).resolve().parents[2]
ACN_FILE = ROOT / "contrib" / "mohammed_cybersecurity" / "SDP2_Cybersecurity" / "data" / "acn_hourly.csv"


@dataclass
class Period:
    start: datetime
    end: datetime
    energy_kwh: float
    sessions: Optional[int]
    available_at: datetime


def _month_start(d: date) -> date:
    return date(d.year, d.month, 1)


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


class SessionProvider:
    kind = "SESSIONS"
    period = "DAY"

    def __init__(self, workspace: str):
        from sqlalchemy import select
        from app.platform.models import HistPost, HistSession, HistTouReference, HistWeather
        self.workspace = workspace
        with store.history(workspace) as s:
            rows = s.execute(select(HistSession.id, HistSession.post_id, HistSession.start_at, HistSession.end_at,
                                    HistSession.paid_at, HistSession.energy_kwh, HistSession.actual_payment_cny,
                                    HistSession.electricity_cost_cny, HistSession.service_charge_cny,
                                    HistSession.transaction_amount_cny, HistSession.is_abnormal, HistSession.end_cause,
                                    HistSession.validation_status, HistSession.user_id, HistSession.source_line)
                             .order_by(HistSession.start_at, HistSession.id)).all()
            self.posts_meta = [{"post_id": p.post_id, "category": p.category, "district": p.district,
                                "first_start_at": p.first_start_at, "last_end_at": p.last_end_at, "sessions": p.sessions}
                               for p in s.execute(select(HistPost).order_by(HistPost.post_id)).scalars()]
            self.weather = {(w.date): (w.temperature_c, w.humidity_pct, w.precipitation_mm)
                            for w in s.execute(select(HistWeather)).scalars()}
            self.tou = [(t.start_minute, t.end_minute, t.price_cny_per_kwh, t.period_text)
                        for t in s.execute(select(HistTouReference).order_by(HistTouReference.start_minute)).scalars()]
        if not rows:
            raise LookupError(f"No historical sessions imported for {workspace}. Run scripts/import_historical_dataset.py.")
        self.n = len(rows)
        self.id = np.array([r[0] for r in rows])
        self.post = np.array([r[1] for r in rows])
        self.start = np.array([r[2] for r in rows], dtype="datetime64[s]")
        self.end = np.array([r[3] for r in rows], dtype="datetime64[s]")
        self.paid = np.array([r[4] for r in rows], dtype="datetime64[s]")
        self.energy = np.array([r[5] for r in rows], dtype=float)
        self.payment = np.array([r[6] for r in rows], dtype=float)
        self.elec_cost = np.array([r[7] for r in rows], dtype=float)
        self.service = np.array([r[8] for r in rows], dtype=float)
        self.amount = np.array([r[9] for r in rows], dtype=float)
        self.abnormal = np.array([(r[10] or 0) for r in rows], dtype=int)
        self.end_cause = [r[11] for r in rows]
        self.flagged = np.array([r[12] == "FLAGGED" for r in rows])
        self.user = np.array([r[13] for r in rows])
        self.source_line = np.array([r[14] for r in rows])
        self.first = self.start.min().astype(datetime)
        self.last = self.end.max().astype(datetime)
        self.post_ids = sorted(int(p) for p in set(self.post.tolist()))
        self._periods: dict[Any, list[Period]] = {}

    # ------------------------------------------------------------------ period series (leak-free by construction)
    def periods(self) -> list[Period]:
        """Daily totals: energy attributed to the session END date, sessions counted by START date. A day's total is
        available at the end of that day (all sessions ending in it have ended)."""
        if "DAY" not in self._periods:
            first_day = self.first.date()
            last_day = self.last.date()
            ndays = (last_day - first_day).days + 1
            end_days = ((self.end.astype("datetime64[D]") - np.datetime64(first_day)).astype(int))
            start_days = ((self.start.astype("datetime64[D]") - np.datetime64(first_day)).astype(int))
            e = np.bincount(end_days, weights=self.energy, minlength=ndays)
            n = np.bincount(start_days, minlength=ndays)
            out = []
            for i in range(ndays):
                d0 = datetime.combine(first_day + timedelta(days=i), datetime.min.time())
                out.append(Period(d0, d0 + timedelta(days=1), float(e[i]), int(n[i]), d0 + timedelta(days=1)))
            self._periods["DAY"] = out
        return self._periods["DAY"]

    def mask_started_by(self, t: datetime) -> np.ndarray:
        return self.start <= np.datetime64(t)

    def mask_ended_by(self, t: datetime) -> np.ndarray:
        return self.end <= np.datetime64(t)

    def hourly_estimated(self, start: datetime, end: datetime) -> np.ndarray:
        """ESTIMATED hourly energy in [start, end): each session's energy spread evenly over its recorded duration.

        v21.5 fix: every time difference is converted to SECONDS explicitly. The stored arrays are datetime64[s] while
        ``np.datetime64(start)`` is datetime64[us]; mixing them made overlaps micro-seconds and durations seconds, which
        inflated values by 10^6 and skipped sessions starting inside the window (bug present since v21.0)."""
        hours = int((end - start).total_seconds() // 3600)
        out = np.zeros(hours)
        if hours <= 0:
            return out
        s0, e0 = np.datetime64(start, "s"), np.datetime64(end, "s")
        m = (self.end > s0) & (self.start < e0)
        one = np.timedelta64(1, "s")
        span = hours * 3600.0
        for st, en, kwh in zip(self.start[m], self.end[m], self.energy[m]):
            a = float((st - s0) / one)          # seconds after window start (may be negative)
            b = float((en - s0) / one)
            dur = b - a
            if dur <= 0:
                h = int(a // 3600)
                if 0 <= h < hours:
                    out[h] += kwh
                continue
            lo, hi = max(a, 0.0), min(b, span)
            if hi <= lo:
                continue
            for h in range(int(lo // 3600), min(int((hi - 1e-9) // 3600), hours - 1) + 1):
                ov = min(hi, (h + 1) * 3600.0) - max(lo, h * 3600.0)
                if ov > 0:
                    out[h] += kwh * ov / dur
        return out

    def occupancy(self, start: datetime, end: datetime) -> dict[int, float]:
        """Share of time each post had a vehicle connected (recorded start → recorded end) in [start, end)."""
        s0, e0 = np.datetime64(start), np.datetime64(end)
        span = (e0 - s0).astype(float)
        out = {}
        for p in self.post_ids:
            m = (self.post == p) & (self.end > s0) & (self.start < e0)
            st = np.maximum(self.start[m], s0)
            en = np.minimum(self.end[m], e0)
            out[p] = float(((en - st).astype(float)).clip(min=0).sum() / span) if span > 0 else 0.0
        return out


class KUProvider:
    kind = "MONTHLY_METER"
    period = "MONTH"

    def __init__(self, campus: str = "MAIN"):
        from app import ku_service as svc
        from app.database import open_tenant_session
        self.workspace = "KU"
        self.campus = campus
        db = open_tenant_session("KU")
        try:
            ser = svc.campus_series(db, campus)
        finally:
            db.close()
        self.scope_label = ser.scope_label
        self.excluded = ser.excluded_months
        self._list = []
        for m, kwh in zip(ser.months, ser.values):
            d0 = date(int(m[:4]), int(m[5:7]), 1)
            d1 = add_months(d0, 1)
            self._list.append(Period(datetime.combine(d0, datetime.min.time()), datetime.combine(d1, datetime.min.time()),
                                     float(kwh), None, datetime.combine(d1, datetime.min.time())))
        if not self._list:
            raise LookupError("No KU monthly energy imported.")
        self.first, self.last = self._list[0].start, self._list[-1].end

    def periods(self) -> list[Period]:
        return self._list


class ResearchProvider:
    kind = "RESEARCH"
    period = "DAY"

    def __init__(self):
        self.workspace = "OTHERCOMPANY"
        hours: dict[date, list[float]] = {}
        self.hourly: list[tuple[datetime, float]] = []
        with ACN_FILE.open() as fh:
            for r in csv.DictReader(fh):
                t = datetime.fromisoformat(r["measurement_timestamp_utc"]).replace(tzinfo=None)
                v = float(r["energy_kwh"])
                self.hourly.append((t, v))
                hours.setdefault(t.date(), []).append(v)
        days = sorted(hours)
        self._list = []
        d = days[0]
        while d <= days[-1]:
            d0 = datetime.combine(d, datetime.min.time())
            vals = hours.get(d)
            if vals is not None:
                self._list.append(Period(d0, d0 + timedelta(days=1), float(sum(vals)), None, d0 + timedelta(days=1)))
            d += timedelta(days=1)
        self.first, self.last = self._list[0].start, self._list[-1].end
        self.complete_days = sum(1 for d in days if len(hours[d]) == 24)

    def periods(self) -> list[Period]:
        return self._list


_cache: dict[str, Any] = {}
_lock = threading.Lock()


def provider(workspace: str, campus: str = "MAIN"):
    key = workspace if workspace != "KU" else f"KU:{campus}"
    with _lock:
        if key not in _cache:
            kind = WORKSPACES[workspace]["kind"]
            if kind == "SESSIONS":
                _cache[key] = SessionProvider(workspace)
            elif kind == "MONTHLY_METER":
                _cache[key] = KUProvider(campus)
            else:
                _cache[key] = ResearchProvider()
        return _cache[key]


def clear_cache() -> None:
    with _lock:
        _cache.clear()

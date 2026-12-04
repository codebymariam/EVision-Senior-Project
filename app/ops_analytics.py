"""Operator-facing analytics — pure functions (no database, no I/O).

Units used throughout (and in every API field name):
    energy            kWh                (hourly readings: kWh in that hour; monthly: kWh in the month)
    capacity          kWh per hour       (= average kW over one hour; never instantaneous peak kW)
    utilization       fraction           energy delivered in operating hours ÷ (available capacity × operating hours)
    cost              AED                energy × operator tariff (AED/kWh); None while the tariff is not set
    emissions         kg CO2e            energy × emissions factor (kg CO2e/kWh, dated estimate)
Nothing here forecasts; it only summarises observations that already exist at the time of the request.
"""

from __future__ import annotations

import calendar
import math
import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional
from zoneinfo import ZoneInfo

DUBAI = ZoneInfo("Asia/Dubai")
UTIL_BANDS = (0.5, 0.8, 1.0)
ROBUST_Z = 3.5          # declared threshold for "unusual" readings (modified z-score, Iglewicz & Hoaglin)
MIN_HOURLY_EFFECT = 0.5  # and the reading must differ from the usual value by at least 50 % of it
MIN_MONTHLY_EFFECT = 0.25  # and the year-over-year change must differ from the usual change by ≥ 25 percentage points
MIN_SAME_SLOT_HISTORY = 4


@dataclass(frozen=True)
class Hour:
    end_utc: datetime          # hour ENDING at this instant (readings are hour-ending)
    kwh: float
    kind: str = "SIMULATED"    # SIMULATED_HISTORY | SIMULATED_LIVE | MEASURED

    @property
    def local_start(self) -> datetime:
        return (self.end_utc - timedelta(hours=1)).astimezone(DUBAI)


# ----------------------------------------------------------------------------- basic conversions
def co2_kg(kwh: Optional[float], factor_kg_per_kwh: Optional[float]) -> Optional[float]:
    if kwh is None or factor_kg_per_kwh is None:
        return None
    return kwh * factor_kg_per_kwh


def cost_aed(kwh: Optional[float], tariff_aed_per_kwh: Optional[float]) -> Optional[float]:
    if kwh is None or tariff_aed_per_kwh is None:
        return None
    return kwh * tariff_aed_per_kwh


def demand_charge(peak_hourly_kwh: Optional[float], rate_aed_per_kw_month: Optional[float], basis: Optional[str],
                  *, peak_estimate_basis: str) -> dict[str, Any]:
    """Apply a demand charge ONLY when the operator's convention matches the peak estimate we have.

    peak_estimate_basis: 'HOURLY_AVERAGE_KW' (largest hourly kWh = average kW over that hour) or 'NONE'.
    """
    if rate_aed_per_kw_month is None or not basis:
        return {"applied": False, "aed": None, "reason": "No demand-charge convention entered."}
    if peak_estimate_basis == "NONE" or peak_hourly_kwh is None:
        return {"applied": False, "aed": None, "reason": "No compatible peak-demand estimate (monthly data or unknown load profile)."}
    if basis != peak_estimate_basis:
        return {"applied": False, "aed": None,
                "reason": f"Tariff measures demand as {basis.replace('_', ' ').lower()}; only an hourly-average estimate is available, "
                          "which would understate a shorter-interval peak. Not applied."}
    return {"applied": True, "aed": peak_hourly_kwh * rate_aed_per_kw_month,
            "reason": "Peak = largest hourly energy in the month (kWh in one hour = average kW over that hour)."}


def in_operating_window(local_hour: int, start: int, end: int) -> bool:
    """[start, end) in local hours; start == end or (0, 24) means all day; windows may wrap midnight."""
    if (start, end) == (0, 24) or start == end:
        return True
    return start <= local_hour < end if start < end else (local_hour >= start or local_hour < end)


def operating_hours_per_day(start: int, end: int) -> int:
    if (start, end) == (0, 24) or start == end:
        return 24
    return end - start if start < end else 24 - start + end


# ----------------------------------------------------------------------------- hourly (virtual site)
def energy_totals(hours: list[Hour], clock_utc: datetime) -> dict[str, Any]:
    """Totals of observed hours up to the clock. 'Today' = the local (Asia/Dubai) calendar day of the latest hour."""
    upto = [h for h in hours if h.end_utc <= clock_utc]
    if not upto:
        return {}
    last = upto[-1]
    day = last.local_start.date()
    month = (last.local_start.year, last.local_start.month)

    def window(td):
        return [h for h in upto if h.end_utc > clock_utc - td]

    today = [h for h in upto if h.local_start.date() == day]
    mtd = [h for h in upto if (h.local_start.year, h.local_start.month) == month]
    w24, w7 = window(timedelta(hours=24)), window(timedelta(days=7))

    def peak(xs):
        if not xs:
            return None
        p = max(xs, key=lambda h: h.kwh)
        return {"kwh": round(p.kwh, 4), "hour_ending_utc": p.end_utc.isoformat(), "local_hour_start": p.local_start.hour}

    return {
        "latest": {"kwh": round(last.kwh, 4), "hour_ending_utc": last.end_utc.isoformat(), "kind": last.kind},
        "today_kwh": round(sum(h.kwh for h in today), 3), "today_hours": len(today), "today_local_date": day.isoformat(),
        "last24h_kwh": round(sum(h.kwh for h in w24), 3), "last24h_hours": len(w24),
        "last7d_kwh": round(sum(h.kwh for h in w7), 3), "last7d_hours": len(w7),
        "month_to_date_kwh": round(sum(h.kwh for h in mtd), 3), "month_to_date_hours": len(mtd),
        "month_label": f"{calendar.month_name[month[1]]} {month[0]}",
        "average_hour_kwh_last_7_days": round(sum(h.kwh for h in w7) / len(w7), 4) if w7 else None,
        "peak_last_24_hours": peak(w24), "peak_last_7_days": peak(w7),
    }


def utilization(hours: list[Hour], capacity_kwh_per_hour: Optional[float], window: tuple[int, int]) -> dict[str, Any]:
    """Energy utilization over operating hours: Σ E (operating hours) ÷ (capacity × number of operating hours observed)."""
    if not hours or not capacity_kwh_per_hour or capacity_kwh_per_hour <= 0:
        return {"value": None, "reason": "Capacity not available." if hours else "No observations."}
    op = [h for h in hours if in_operating_window(h.local_start.hour, *window)]
    off = [h for h in hours if not in_operating_window(h.local_start.hour, *window)]
    if not op:
        return {"value": None, "reason": "No observed hours inside the operating window."}
    e_op = sum(h.kwh for h in op)
    util = e_op / (capacity_kwh_per_hour * len(op))
    ratios = [h.kwh / capacity_kwh_per_hour for h in op]
    total = e_op + sum(h.kwh for h in off)
    return {"value": round(util, 4), "operating_hours": len(op), "energy_operating_kwh": round(e_op, 3),
            "energy_outside_window_kwh": round(sum(h.kwh for h in off), 3),
            "share_outside_window": round(sum(h.kwh for h in off) / total, 4) if total > 0 else 0.0,
            "peak_hour_utilization": round(max(ratios), 4),
            "hours_at_or_above": [{"threshold": t, "share": round(sum(1 for r in ratios if r >= t) / len(ratios), 4)} for t in UTIL_BANDS]}


def hour_of_day_profile(hours: list[Hour]) -> list[dict[str, Any]]:
    """Historical pattern by local hour (mean, P10, P90). A description of the past, not a forecast."""
    by: dict[int, list[float]] = {}
    for h in hours:
        by.setdefault(h.local_start.hour, []).append(h.kwh)
    out = []
    for hr in range(24):
        v = sorted(by.get(hr, []))
        if not v:
            out.append({"hour": hr, "n": 0, "mean_kwh": None, "p10_kwh": None, "p90_kwh": None})
            continue
        out.append({"hour": hr, "n": len(v), "mean_kwh": round(statistics.fmean(v), 4),
                    "p10_kwh": round(_q(v, 0.1), 4), "p90_kwh": round(_q(v, 0.9), 4)})
    return out


def weekday_profile(hours: list[Hour]) -> list[dict[str, Any]]:
    """Mean energy per complete local day, by weekday."""
    days = daily_totals(hours, complete_only=True)
    by: dict[int, list[float]] = {}
    for d in days:
        by.setdefault(datetime.fromisoformat(d["date"]).weekday(), []).append(d["kwh"])
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    return [{"weekday": i, "label": names[i], "n_days": len(by.get(i, [])),
             "mean_daily_kwh": round(statistics.fmean(by[i]), 3) if by.get(i) else None} for i in range(7)]


def daily_totals(hours: list[Hour], *, complete_only: bool = False) -> list[dict[str, Any]]:
    by: dict[str, list[Hour]] = {}
    for h in hours:
        by.setdefault(h.local_start.date().isoformat(), []).append(h)
    out = []
    for d in sorted(by):
        xs = by[d]
        complete = len(xs) == 24
        if complete_only and not complete:
            continue
        out.append({"date": d, "kwh": round(sum(h.kwh for h in xs), 3), "hours": len(xs), "complete": complete,
                    "kinds": sorted({h.kind for h in xs})})
    return out


def _q(sorted_vals: list[float], q: float) -> float:
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def robust_flags(hours: list[Hour], recent: timedelta, clock_utc: datetime) -> list[dict[str, Any]]:
    """Unusual hours in the recent window, judged ONLY against earlier readings of the same local hour-of-week.

    Modified z = 0.6745·(x − median) / MAD; flagged when |z| > 3.5, the reading differs from the usual value by ≥ 50 %,
    and ≥ 4 earlier same-slot readings exist.
    """
    out = []
    slot_hist: dict[tuple[int, int], list[float]] = {}
    for h in hours:
        ls = h.local_start
        slot = (ls.weekday(), ls.hour)
        prior = slot_hist.get(slot, [])
        if h.end_utc > clock_utc - recent and h.end_utc <= clock_utc and len(prior) >= MIN_SAME_SLOT_HISTORY:
            med = statistics.median(prior)
            mad = statistics.median([abs(v - med) for v in prior])
            if mad > 0:
                z = 0.6745 * (h.kwh - med) / mad
                if abs(z) > ROBUST_Z and abs(h.kwh - med) >= MIN_HOURLY_EFFECT * max(med, 1e-9):
                    out.append({"hour_ending_utc": h.end_utc.isoformat(), "kwh": round(h.kwh, 4), "usual_kwh": round(med, 4),
                                "modified_z": round(z, 2), "direction": "HIGH" if z > 0 else "LOW", "n_prior": len(prior),
                                "basis": "same weekday and hour, earlier readings only"})
        slot_hist.setdefault(slot, []).append(h.kwh)
    return out


def outside_forecast_range(pairs: list[dict[str, Any]], recent_from_iso: str) -> list[dict[str, Any]]:
    """+1 h matured pairs whose actual fell outside the forecast's 80 % range (pairs already exclude leakage)."""
    return [{"hour_ending_utc": p["target_hour_end"], "actual_kwh": round(p["actual_kwh"], 4), "expected_kwh": round(p["p50_kwh"], 4),
             "range_kwh": [round(p["lower"], 4), round(p["upper"], 4)], "direction": "HIGH" if p["actual_kwh"] > p["upper"] else "LOW"}
            for p in pairs if p["target_hour_end"] >= recent_from_iso and not (p["lower"] <= p["actual_kwh"] <= p["upper"])]


def range_hit_rate(pairs: list[dict[str, Any]], last_n: int = 168) -> Optional[dict[str, Any]]:
    xs = pairs[-last_n:]
    if not xs:
        return None
    inside = sum(1 for p in xs if p["lower"] <= p["actual_kwh"] <= p["upper"])
    return {"n": len(xs), "inside": inside, "share": round(inside / len(xs), 4),
            "mean_abs_error_kwh": round(statistics.fmean(abs(p["actual_kwh"] - p["p50_kwh"]) for p in xs), 4)}


def gaps(hours: list[Hour]) -> list[dict[str, Any]]:
    out = []
    for a, b in zip(hours, hours[1:]):
        missing = int(round((b.end_utc - a.end_utc).total_seconds() / 3600)) - 1
        if missing > 0:
            out.append({"after_utc": a.end_utc.isoformat(), "before_utc": b.end_utc.isoformat(), "missing_hours": missing})
    return out


# ----------------------------------------------------------------------------- monthly (KU)
def month_hours(month: str) -> int:
    y, m = int(month[:4]), int(month[5:7])
    return calendar.monthrange(y, m)[1] * 24


def month_days(month: str) -> int:
    return month_hours(month) // 24


def monthly_utilization(kwh: float, month: str, available_kw: Optional[float], op_hours_per_day: int) -> Optional[float]:
    """Average energy utilization in a month: kWh ÷ (available kW × operating hours per day × days)."""
    if not available_kw or available_kw <= 0:
        return None
    return kwh / (available_kw * op_hours_per_day * month_days(month))


def unusual_months(months: list[str], values: list[float], *, min_prior: int = 6) -> list[dict[str, Any]]:
    """Seasonality-aware check: each month's change vs the same month a year earlier, compared only with the
    year-over-year changes seen BEFORE it (modified z > 3.5, at least 6 earlier changes). Needs ≥ 19 months."""
    look = dict(zip(months, values))
    ratios: list[tuple[str, float]] = []
    out = []
    for m in months:
        prev = f"{int(m[:4]) - 1}{m[4:]}"
        if prev not in look or look[prev] <= 0 or look[m] < 0:
            continue
        r = look[m] / look[prev]
        prior = [x for _, x in ratios]
        if len(prior) >= min_prior:
            med = statistics.median(prior)
            mad = statistics.median([abs(x - med) for x in prior])
            if mad > 0:
                z = 0.6745 * (r - med) / mad
                if abs(z) > ROBUST_Z and abs(r - med) >= MIN_MONTHLY_EFFECT:
                    out.append({"month": m, "kwh": round(look[m], 1), "usual_kwh": round(look[prev] * med, 1),
                                "same_month_last_year_kwh": round(look[prev], 1), "yoy_change_pct": round((r - 1) * 100, 1),
                                "usual_yoy_change_pct": round((med - 1) * 100, 1), "modified_z": round(z, 2),
                                "direction": "HIGH" if z > 0 else "LOW", "n_prior": len(prior),
                                "basis": f"year-over-year change vs {len(prior)} earlier year-over-year changes"})
        ratios.append((m, r))
    return out


def month_of_year_profile(months: list[str], values: list[float]) -> list[dict[str, Any]]:
    by: dict[int, list[float]] = {}
    for m, v in zip(months, values):
        by.setdefault(int(m[5:7]), []).append(v / month_days(m))
    return [{"month": i, "label": calendar.month_abbr[i], "n_years": len(by.get(i, [])),
             "mean_daily_kwh": round(statistics.fmean(by[i]), 2) if by.get(i) else None} for i in range(1, 13)]


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def summarise(values: Iterable[float]) -> Optional[float]:
    v = list(values)
    return round(sum(v), 3) if v else None

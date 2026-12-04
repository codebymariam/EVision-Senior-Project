"""Customer tariff management (all five workspaces, stored per workspace in evision_platform).

Modes
  FREE          price 0 (customer revenue is zero; electricity procurement cost is reported separately)
  FIXED         one price per kWh (+ optional configured service fee per kWh), effective date
  HOURLY        24-hour schedule of non-overlapping periods covering 00:00–24:00 (a period may be free: price 0)
  WEEKLY        a schedule per weekday (mon…sun) and/or "weekday" / "weekend" templates, free days, special-date exceptions,
                effective-date range
  IMPORTED_TOU  the Time-of-use_Price.csv reference schedule (CNY) — a reference only; it is NOT assumed to be the historical
                selling price or the procurement cost

Revenue estimation for a session that spans several price periods is an ESTIMATE: the session's recorded energy is spread
evenly over its recorded duration and priced minute by minute. Exact multi-period billing is not available from the source.
A tariff never changes recorded historical payments.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Optional

import numpy as np

from app.wording import n_of

MODES = ("FREE", "FIXED", "HOURLY", "WEEKLY", "IMPORTED_TOU")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
ESTIMATE_METHOD = ("ESTIMATED — each session's recorded energy is spread evenly over its recorded duration and priced by the "
                   "tariff period in force at each minute; exact multi-period billing is not available from the source.")


class TariffError(ValueError):
    pass


def _minute(hhmm: str) -> int:
    hhmm = str(hhmm).strip()
    if hhmm in ("24:00", "23:59"):
        return 1440
    h, m = hhmm.split(":")
    v = int(h) * 60 + int(m)
    if not (0 <= v <= 1440) or int(m) >= 60:
        raise TariffError(f"Invalid time {hhmm}")
    return v


def validate_periods(periods: list[dict[str, Any]], label: str = "schedule") -> list[tuple[int, int, float]]:
    """→ sorted [(start_min, end_min, price)] covering 0–1440 without gaps or overlaps."""
    if not isinstance(periods, list) or not periods:
        raise TariffError(f"{label}: at least one period is required")
    out = []
    for p in periods:
        try:
            a, b, price = _minute(p["start"]), _minute(p["end"]), float(p.get("price", 0) if not p.get("free") else 0)
        except (KeyError, TypeError, ValueError) as exc:
            raise TariffError(f"{label}: each period needs start, end and price ({exc})") from None
        if b <= a:
            raise TariffError(f"{label}: period {p['start']}–{p['end']} must end after it starts (use 24:00 for midnight)")
        if price < 0 or price > 100:
            raise TariffError(f"{label}: price {price} outside 0–100 per kWh")
        out.append((a, b, price))
    out.sort()
    t = 0
    for a, b, _ in out:
        if a < t:
            raise TariffError(f"{label}: periods overlap at {a // 60:02d}:{a % 60:02d}")
        if a > t:
            raise TariffError(f"{label}: no price between {t // 60:02d}:{t % 60:02d} and {a // 60:02d}:{a % 60:02d}")
        t = b
    if t != 1440:
        raise TariffError(f"{label}: schedule must cover the whole day up to 24:00")
    return out


def normalize(mode: str, definition: dict[str, Any], currency: str, tou_reference: Optional[list] = None) -> dict[str, Any]:
    """Validate a tariff definition and return the stored form (raises TariffError)."""
    mode = (mode or "").upper()
    if mode not in MODES:
        raise TariffError(f"mode must be one of {', '.join(MODES)}")
    if not currency or len(currency) != 3:
        raise TariffError("currency must be a 3-letter code (e.g. AED, CNY)")
    d = dict(definition or {})
    fee = float(d.get("service_fee_per_kwh") or 0)
    if fee < 0 or fee > 100:
        raise TariffError("service fee must be 0–100 per kWh")
    out: dict[str, Any] = {"service_fee_per_kwh": fee}
    if mode == "FREE":
        if fee:
            raise TariffError("a FREE tariff cannot carry a service fee")
        out["price_per_kwh"] = 0.0
    elif mode == "FIXED":
        try:
            price = float(d["price_per_kwh"])
        except (KeyError, TypeError, ValueError):
            raise TariffError("FIXED needs price_per_kwh") from None
        if price < 0 or price > 100:
            raise TariffError("price must be 0–100 per kWh")
        out["price_per_kwh"] = price
    elif mode == "HOURLY":
        out["periods"] = [{"start": f"{a // 60:02d}:{a % 60:02d}", "end": "24:00" if b == 1440 else f"{b // 60:02d}:{b % 60:02d}", "price": p}
                          for a, b, p in validate_periods(d.get("periods"), "hourly schedule")]
    elif mode == "WEEKLY":
        templates = {}
        for key in ("weekday", "weekend") + DAYS:
            if key in (d.get("days") or {}):
                v = d["days"][key]
                if v == "FREE" or (isinstance(v, dict) and v.get("free")):
                    templates[key] = "FREE"
                else:
                    templates[key] = [{"start": f"{a // 60:02d}:{a % 60:02d}", "end": "24:00" if b == 1440 else f"{b // 60:02d}:{b % 60:02d}", "price": p}
                                      for a, b, p in validate_periods(v, f"{key} schedule")]
        missing = [dd for dd in DAYS if dd not in templates and not (("weekday" in templates and dd in DAYS[:5]) or
                                                                     ("weekend" in templates and dd in DAYS[5:]))]
        if missing:
            raise TariffError(f"weekly tariff has no schedule for {', '.join(missing)}")
        out["days"] = templates
        specials = []
        for sd in d.get("special_dates") or []:
            try:
                day = date.fromisoformat(str(sd["date"]))
            except (KeyError, ValueError):
                raise TariffError("special dates need date (YYYY-MM-DD)") from None
            if sd.get("free"):
                specials.append({"date": day.isoformat(), "free": True, "label": sd.get("label")})
            else:
                specials.append({"date": day.isoformat(), "label": sd.get("label"), "periods": [
                    {"start": f"{a // 60:02d}:{a % 60:02d}", "end": "24:00" if b == 1440 else f"{b // 60:02d}:{b % 60:02d}", "price": p}
                    for a, b, p in validate_periods(sd.get("periods"), f"special date {day}")]})
        if len({s["date"] for s in specials}) != len(specials):
            raise TariffError("a special date appears twice")
        out["special_dates"] = sorted(specials, key=lambda x: x["date"])
    elif mode == "IMPORTED_TOU":
        if not tou_reference:
            raise TariffError("this workspace has no imported time-of-use reference schedule")
        out["periods"] = [{"start": f"{a // 60:02d}:{a % 60:02d}", "end": "24:00" if b == 1440 else f"{b // 60:02d}:{b % 60:02d}",
                           "price": p, "source_period": txt} for a, b, p, txt in tou_reference]
        out["reference_note"] = ("Time-of-use_Price.csv reference schedule (CNY/kWh). The source end '23:59' is treated as 24:00. "
                                 "It is a reference only — not assumed to be the historical selling price or procurement cost.")
        if currency != "CNY":
            raise TariffError("the imported time-of-use reference is priced in CNY")
    return out


def _schedule_for_day(mode: str, d: dict[str, Any], day: date) -> list[tuple[int, int, float]]:
    if mode in ("FREE", "FIXED"):
        return [(0, 1440, float(d.get("price_per_kwh", 0)))]
    if mode in ("HOURLY", "IMPORTED_TOU"):
        return [(_minute(p["start"]), _minute(p["end"]), float(p["price"])) for p in d["periods"]]
    for sd in d.get("special_dates") or []:
        if sd["date"] == day.isoformat():
            return [(0, 1440, 0.0)] if sd.get("free") else [(_minute(p["start"]), _minute(p["end"]), float(p["price"])) for p in sd["periods"]]
    key = DAYS[day.weekday()]
    v = d["days"].get(key) or d["days"].get("weekday" if day.weekday() < 5 else "weekend")
    if v == "FREE":
        return [(0, 1440, 0.0)]
    return [(_minute(p["start"]), _minute(p["end"]), float(p["price"])) for p in v]


def price_at(tariff: dict[str, Any], t: datetime) -> float:
    """Energy price per kWh at instant t (excluding the service fee)."""
    if tariff["mode"] == "FREE":
        return 0.0
    m = t.hour * 60 + t.minute
    for a, b, p in _schedule_for_day(tariff["mode"], tariff["definition"], t.date()):
        if a <= m < b:
            return p
    return 0.0


def in_effect(tariff: dict[str, Any], day: date) -> bool:
    ef, et = tariff.get("effective_from"), tariff.get("effective_to")
    return (ef is None or day >= date.fromisoformat(str(ef))) and (et is None or day <= date.fromisoformat(str(et)))


def session_charge(tariff: dict[str, Any], start: datetime, end: datetime, energy_kwh: float) -> tuple[float, bool]:
    """→ (scenario charge, exact?) — exact for FREE / FIXED; otherwise the even-spread ESTIMATE."""
    fee = float(tariff["definition"].get("service_fee_per_kwh") or 0)
    mode = tariff["mode"]
    if energy_kwh <= 0:
        return 0.0, True
    if mode == "FREE":
        return 0.0, True
    if mode == "FIXED":
        return energy_kwh * (float(tariff["definition"]["price_per_kwh"]) + fee), True
    dur = (end - start).total_seconds()
    if dur <= 60:
        return energy_kwh * (price_at(tariff, start) + fee), False
    # minute integration across day boundaries using each day's schedule
    total = 0.0
    t = start
    while t < end:
        day_start = datetime.combine(t.date(), datetime.min.time())
        for a, b, p in _schedule_for_day(mode, tariff["definition"], t.date()):
            seg_a, seg_b = day_start + timedelta(minutes=a), day_start + timedelta(minutes=b)
            ov = (min(seg_b, end) - max(seg_a, t)).total_seconds()
            if ov > 0:
                total += energy_kwh * (ov / dur) * p
        t = day_start + timedelta(days=1)
    return total + energy_kwh * fee, False


def period_charge(tariff: dict[str, Any], energy_kwh: float, hours: Optional[np.ndarray] = None,
                  hour_starts: Optional[list[datetime]] = None) -> tuple[Optional[float], str]:
    """Charge for a period total (KU months) or hourly energies (research). → (value or None, basis)."""
    fee = float(tariff["definition"].get("service_fee_per_kwh") or 0)
    if tariff["mode"] == "FREE":
        return 0.0, "EXACT (free)"
    if tariff["mode"] == "FIXED":
        return energy_kwh * (float(tariff["definition"]["price_per_kwh"]) + fee), "EXACT (flat price × energy)"
    if hours is not None and hour_starts is not None:
        return float(sum(e * (price_at(tariff, h) + fee) for e, h in zip(hours, hour_starts))), "HOURLY (priced per recorded hour)"
    return None, "NOT AVAILABLE — time-varying prices need the time of consumption; this data only gives monthly totals."


def _rate_text(v: float) -> str:
    """A price per kWh as the app shows it: 2 to 4 decimals ("0.75", "0.761", "1.2064")."""
    t = f"{float(v):,.4f}".rstrip("0")
    return t + "0" * max(0, 2 - len(t.split(".")[1]))


def describe(t: dict[str, Any]) -> str:
    # Rates as the app shows them ("¥0.3784–¥1.2064/kWh"), not "0.3784–1.2064 CNY/kWh".
    sym, d, mode = currency_symbol(t["currency"]), t["definition"], t["mode"]
    if mode == "FREE":
        return "Free customer charging (0 per kWh)"
    if mode == "FIXED":
        fee = d.get("service_fee_per_kwh") or 0
        return f"{sym}{_rate_text(d['price_per_kwh'])}/kWh" + (f" + {sym}{_rate_text(fee)}/kWh service fee" if fee else "")
    if mode in ("HOURLY", "IMPORTED_TOU"):
        ps = [p["price"] for p in d["periods"]]
        span = (f"{sym}{_rate_text(min(ps))}/kWh" if min(ps) == max(ps) else
                f"{sym}{_rate_text(min(ps))}–{sym}{_rate_text(max(ps))}/kWh")
        return f"{n_of(len(ps), 'period')}, {span}" + (" (imported reference)" if mode == "IMPORTED_TOU" else "")
    return f"Weekly calendar ({len(d.get('special_dates') or [])} special dates)"


# ------------------------------------------------------------------ v21.5 — editor form, basis, hourly schedule
CURRENCY_SYMBOLS = {"CNY": "¥", "AED": "د.إ", "USD": "$", "EUR": "€", "GBP": "£"}


def currency_symbol(code: str) -> str:
    return CURRENCY_SYMBOLS.get((code or "").upper(), (code or "").upper())


def _periods_form(periods: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"start": p["start"], "end": p["end"], "price": float(p.get("price") or 0),
             "free": float(p.get("price") or 0) == 0.0} for p in periods]


def editable_form(t: dict[str, Any]) -> dict[str, Any]:
    """Stored tariff → the editor's field values (every period and price written out; nothing hidden behind a button).

    schedule_type: SAME_EVERY_DAY (FREE / FIXED / HOURLY / IMPORTED_TOU) or WEEKLY.
    A FREE tariff is shown as one 00:00–24:00 period with price 0 marked free; FIXED as one priced period."""
    mode, d = t["mode"], t.get("definition") or {}
    out: dict[str, Any] = {"mode": mode, "service_fee_per_kwh": float(d.get("service_fee_per_kwh") or 0),
                           "effective_from": t.get("effective_from"), "effective_to": t.get("effective_to"),
                           "weekday": [], "weekend": [], "days": {}, "special_dates": []}
    if mode in ("FREE", "FIXED"):
        price = 0.0 if mode == "FREE" else float(d.get("price_per_kwh") or 0)
        out["schedule_type"] = "SAME_EVERY_DAY"
        out["periods"] = [{"start": "00:00", "end": "24:00", "price": price, "free": price == 0.0}]
    elif mode in ("HOURLY", "IMPORTED_TOU"):
        out["schedule_type"] = "SAME_EVERY_DAY"
        out["periods"] = _periods_form(d.get("periods") or [])
    else:  # WEEKLY
        out["schedule_type"] = "WEEKLY"
        days = d.get("days") or {}

        def pf(v):
            return [{"start": "00:00", "end": "24:00", "price": 0.0, "free": True}] if v == "FREE" else _periods_form(v)
        wk = days.get("weekday") or days.get("mon")
        we = days.get("weekend") or days.get("sat")
        out["weekday"] = pf(wk) if wk is not None else []
        out["weekend"] = pf(we) if we is not None else []
        out["periods"] = out["weekday"]
        for k in DAYS:
            if k in days:
                out["days"][k] = "FREE" if days[k] == "FREE" else _periods_form(days[k])
        for sd in d.get("special_dates") or []:
            price = 0.0 if sd.get("free") else float((sd.get("periods") or [{}])[0].get("price") or 0)
            out["special_dates"].append({"date": sd["date"], "label": sd.get("label") or "", "free": bool(sd.get("free")),
                                         "price": price})
    return out


def hourly_schedule(t: dict[str, Any], day: date) -> list[dict[str, Any]]:
    """The day's periods with prices — what a driver pays per kWh (energy price; the service fee is listed separately)."""
    if t["mode"] == "FREE":
        return [{"start": "00:00", "end": "24:00", "price": 0.0, "free": True}]
    rows = []
    for a, b, p in _schedule_for_day(t["mode"], t["definition"], day):
        rows.append({"start": f"{a // 60:02d}:{a % 60:02d}", "end": "24:00" if b == 1440 else f"{b // 60:02d}:{b % 60:02d}",
                     "price": p, "free": p == 0.0})
    return rows


def same_periods(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> bool:
    """True when two daily schedules price every minute identically (used to keep the IMPORTED_TOU provenance)."""
    try:
        return [(x, y, round(p, 6)) for x, y, p in validate_periods(a)] == [(x, y, round(p, 6)) for x, y, p in validate_periods(b)]
    except TariffError:
        return False

"""Workspace services behind the unified platform API: data source, insights, forecasting view, infrastructure, finance,
sustainability, decisions, alerts and the 60-second executive Home.

Every response carries evidence labels. Modes:
  historical  — recorded evidence up to its end (as of = last recorded observation)
  replay      — what was known at the HISTORICAL REPLAY clock (nothing later is used)
  simulation  — the latest FUTURE SIMULATION run (SIMULATED values; never treated as evidence for investment)
  security_test — Security Test Lab results only (TEST; operational records untouched)
"""

from __future__ import annotations

import hashlib
import statistics
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

import numpy as np
from sqlalchemy import func, select

from app.platform import changes, config_store as C, forecasting as F, ml_forecasting as ML, replay as R, simulation as SIM, source_cost as SC, store, tariffs as T
from app.platform.models import HistImportRun, PlatDecision, PlatForecast, PlatSimRun
from app.platform.providers import add_months, provider
from app.platform import forecast_selection as SELECTED
from app.platform.workspaces import (DERIVED_HISTORICAL, ESTIMATED, FINANCIAL_SCENARIO, FORECAST, HISTORICAL_MEASURED,
                                     HISTORICAL_REPLAY, HISTORICAL_SESSION, RESEARCH, SECURITY_TEST, SIMULATED, WORKSPACES)
from app.wording import n_of

MODES = ("operations", "historical", "replay", "simulation", "security_test")   # v21.1: operations = default app view
STALE_DAYS = 365


def _iso(t) -> Optional[str]:
    return t.isoformat() if t is not None else None


def _r(v, nd=2):
    return None if v is None else round(float(v), nd)


def pv_for(ws: str):
    campus = C.get_settings(ws)["values"].get("ku_campus") or "MAIN" if ws == "KU" else "MAIN"
    return provider(ws, campus)


def evidence_label(ws: str) -> str:
    k = WORKSPACES[ws]["kind"]
    return {"SESSIONS": HISTORICAL_SESSION, "MONTHLY_METER": HISTORICAL_MEASURED, "RESEARCH": RESEARCH}[k]


def as_of(ws: str, mode: str) -> tuple[datetime, str]:
    """→ (as-of instant, human label)."""
    pv = pv_for(ws)
    if mode == "replay":
        r = R.active(ws)
        if r is not None:
            return r.clock, f"{HISTORICAL_REPLAY} clock {r.clock:%d %b %Y %H:%M}"
    return pv.last, f"End of recorded data ({pv.last:%d %b %Y})"


# ============================================================================ data source panel
def data_source(ws: str) -> dict[str, Any]:
    w = WORKSPACES[ws]
    out = {"workspace": ws, "display_name": w["display_name"], "flag": w["flag"], "country": w["country"], "coverage": w["coverage"],
           "classification": w["classification"], "granularity": w["granularity"], "currency": w["currency"],
           "source_description": w["source_description"], "limitations": w["limitations"],
           "indicator": f"{w['display_name']} · {w['flag']} {w['country']} · {w['classification'].title()}"}
    try:
        pv = pv_for(ws)
        out["observation_period"] = {"from": _iso(pv.first), "to": _iso(pv.last)}
        out["latest_observation"] = _iso(pv.last)
    except Exception as exc:  # noqa: BLE001
        out["observation_period"] = None
        out["unavailable"] = f"{type(exc).__name__}: {exc}"
        return out
    if w["kind"] == "SESSIONS":
        src = w["source"]
        out.update({"dataset_name": src["dataset_name"], "publisher": src["publisher"], "citation_doi": src["citation_doi"],
                    "data_doi": src["data_doi"], "origin_evidence": src["origin_evidence"], "time_zone_note": src["time_zone_note"],
                    "charging_posts": len(pv.post_ids), "post_ids": pv.post_ids, "records": pv.n})
        with store.history(ws) as s:
            run = s.execute(select(HistImportRun).where(HistImportRun.status == "COMPLETED").order_by(HistImportRun.id.desc())).scalars().first()
            if run is not None:
                rep = run.report or {}
                out["import"] = {"imported_at": _iso(run.finished_at), "importer_version": run.importer_version,
                                 "archive_sha256": rep.get("archive_sha256"), "source_rows_category": rep.get("source_rows_category"),
                                 "stored_sessions": rep.get("stored_sessions"), "rejected": rep.get("rejected"),
                                 "duplicates": rep.get("duplicates"), "flagged": rep.get("flagged"), "flags": rep.get("flags"),
                                 "flag_rule": rep.get("flag_rule"), "weather_duplicate_lines": len(rep.get("weather_duplicate_lines") or [])}
    elif w["kind"] == "MONTHLY_METER":
        out.update({"dataset_name": "KU facilities monthly meter energy", "publisher": "Khalifa University Facilities",
                    "scope": pv.scope_label, "campus": pv.campus, "excluded_months": pv.excluded, "records": len(pv.periods()),
                    "import": {"imported_at": None, "note": "Imported in earlier EVision releases (evision_ku, unchanged)."}})
        try:
            from app import ku_service as svc
            inv = svc.inventory()
            out["charging_posts"] = inv["campuses"][pv.campus]["summary"]["listed_assets"] if "summary" in inv["campuses"][pv.campus] else None
        except Exception:  # noqa: BLE001
            out["charging_posts"] = None
    else:
        out.update({"dataset_name": "ACN-Data Caltech hourly aggregate (archived research file)", "datasets": w["datasets"],
                    "publisher": "Caltech Adaptive Charging Network (ACN-Data)", "records": len(pv.hourly),
                    "complete_days": pv.complete_days, "charging_posts": None,
                    "import": {"imported_at": None, "note": "Research file shipped with the original security research (read-only)."}})
    return out


# ============================================================================ insights
def insights(ws: str, mode: str = "historical", window_days: int = 365) -> dict[str, Any]:
    pv = pv_for(ws)
    t, tlabel = as_of(ws, mode)
    out = {"workspace": ws, "mode": mode, "as_of": _iso(t), "as_of_label": tlabel, "evidence": evidence_label(ws)}
    per = [p for p in pv.periods() if p.available_at <= t]
    if pv.kind == "SESSIONS":
        start = t - timedelta(days=window_days)
        m = (pv.start >= np.datetime64(start)) & (pv.end <= np.datetime64(t))
        out["window"] = {"from": _iso(start), "to": _iso(t), "sessions": int(m.sum())}
        st = pv.start[m].astype(datetime)
        hours = np.array([x.hour for x in st])
        wd = np.array([x.weekday() for x in st])
        weeks = max(1.0, window_days / 7)
        out["arrivals_by_hour_weekday"] = {"label": DERIVED_HISTORICAL, "unit": "average recorded session starts per hour",
                                           "matrix": [[round(float(((wd == d) & (hours == h)).sum()) / weeks, 3) for h in range(24)] for d in range(7)]}
        dur = (pv.end[m] - pv.start[m]).astype(float) / 60.0
        e = pv.energy[m]
        out["session_stats"] = {"label": DERIVED_HISTORICAL,
                                "duration_minutes": {q: _r(np.percentile(dur, p), 1) for q, p in (("p10", 10), ("p50", 50), ("p90", 90))} if len(dur) else None,
                                "energy_kwh": {q: _r(np.percentile(e, p), 2) for q, p in (("p10", 10), ("p50", 50), ("p90", 90))} if len(e) else None,
                                "zero_energy_share": _r(float((e == 0).mean()), 4) if len(e) else None,
                                "average_session_rate_kw": {"p50": _r(np.percentile(e[dur > 5] / (dur[dur > 5] / 60), 50), 1) if (dur > 5).any() else None,
                                                            "p99": _r(np.percentile(e[dur > 5] / (dur[dur > 5] / 60), 99), 1) if (dur > 5).any() else None,
                                                            "note": "Energy ÷ connected time — an average rate, not a charger rating or peak power."}}
        causes = Counter(pv.end_cause[i] for i in np.where(m)[0])
        out["termination"] = {"label": HISTORICAL_SESSION, "abnormal_share": _r(float(pv.abnormal[m].mean()), 4) if m.any() else None,
                              "causes": [{"cause": c, "sessions": n} for c, n in causes.most_common(10)]}
        months: dict[str, list] = {}
        for i in np.where(m)[0]:
            k = pv.end[i].astype(datetime).strftime("%Y-%m")
            months.setdefault(k, [0.0, 0, 0.0, 0])
            months[k][0] += pv.energy[i]
            months[k][1] += 1
            months[k][2] += pv.payment[i]
            months[k][3] += pv.abnormal[i]
        out["monthly"] = {"label": DERIVED_HISTORICAL, "rule": "Attributed to the session end month.",
                          "rows": [{"month": k, "energy_kwh": _r(v[0], 1), "sessions": v[1], "recorded_payments_cny": _r(v[2], 2),
                                    "abnormal_share": _r(v[3] / v[1], 4) if v[1] else None} for k, v in sorted(months.items())]}
        out["posts"] = [{"post_id": p, "sessions": int((pv.post[m] == p).sum()), "energy_kwh": _r(pv.energy[m & (pv.post == p)].sum(), 1)}
                        for p in pv.post_ids]
        # Chart-ready evidence, deliberately derived from recorded sessions rather than
        # synthetic hour-by-hour metering. The broad daily/session profiles are available
        # to all five workspaces with the same SwiftUI analytics cards.
        out["hourly_arrivals"] = [{"hour": h, "sessions": int((hours == h).sum())} for h in range(24)]
        out["weekday_arrivals"] = [{"weekday": day, "sessions": int((wd == day).sum())} for day in range(7)]
        bins = [(0, 15, "<15m"), (15, 30, "15–30m"), (30, 60, "30–60m"),
                (60, 120, "1–2h"), (120, 240, "2–4h"), (240, float("inf"), "4h+")]
        out["duration_distribution"] = [{"band": lab, "sessions": int(((dur >= a) & (dur < b)).sum())}
                                        for a, b, lab in bins]
        recent_daily = [p for p in per if p.start >= t - timedelta(days=60)]
        out["daily_energy"] = [{"date": _iso(p.start), "energy_kwh": _r(p.energy_kwh, 2),
                                "sessions": p.sessions} for p in recent_daily]
        out["chart_note"] = "Arrivals, durations and daily energy are derived from historical sessions; not live power measurements."
        # weather relation: daily energy vs daily temperature for the workspace's own district only
        daily = {p.start.date(): p.energy_kwh for p in per if p.start >= start}
        pairs = [(pv.weather[d][0], v) for d, v in daily.items() if d in pv.weather and pv.weather[d][0] is not None]
        if len(pairs) >= 30:
            x, y = np.array(pairs).T
            r = float(np.corrcoef(x, y)[0, 1])
            out["weather"] = {"label": DERIVED_HISTORICAL, "days": len(pairs), "pearson_r_temperature_vs_daily_energy": _r(r, 3),
                              "note": "Correlation only (same district, same day); not a causal effect."}
        last7 = t - timedelta(days=7)
        out["estimated_hourly_last_7_days"] = {"label": ESTIMATED, "method": "Session energy spread evenly over recorded duration.",
                                               "start": _iso(last7), "values": [_r(v, 3) for v in pv.hourly_estimated(last7, t)]}
    else:
        out["periods"] = [{"period_start": _iso(p.start), "energy_kwh": _r(p.energy_kwh, 3)} for p in per[-(24 if pv.period == "MONTH" else 120):]]
        if pv.period == "MONTH":
            prof: dict[int, list] = {}
            for p in per:
                prof.setdefault(p.start.month, []).append(p.energy_kwh)
            out["month_of_year"] = [{"month": m, "mean_kwh": _r(statistics.fmean(v), 1), "years": len(v)} for m, v in sorted(prof.items())]
            out["note"] = "KU data are monthly totals: hourly or session patterns are not available."
        else:
            hrs: dict[int, list] = {}
            for tt, v in pv.hourly:
                if tt <= t:
                    hrs.setdefault(tt.hour, []).append(v)
            out["hour_of_day_utc"] = [{"hour": h, "mean_kwh": _r(statistics.fmean(v), 3)} for h, v in sorted(hrs.items())]
            out["note"] = "ACN Caltech research series (UTC). Not an operating site of this organisation."
    return out


def charger_detail(ws: str, charger_id: str, mode: str = "historical") -> dict[str, Any]:
    """Tenant-scoped charger drill-down. Never derives real individual KU meter readings."""
    pv = pv_for(ws)
    ident = str(charger_id)
    result = {"workspace": ws, "charger_id": ident, "mode": mode, "currency": WORKSPACES[ws]["currency"]}
    if pv.kind != "SESSIONS":
        # Session-level history is not available for KU / the ACN aggregate.
        result.update({"available": False, "reason": "Recorded per-charger sessions are not available in this source. "
                       "Virtual Operations provides separate virtual charger activity and forecasts."})
        return result
    if ident not in {str(i) for i in pv.post_ids}:
        raise LookupError("Charger not found in this workspace")
    t, _ = as_of(ws, mode)
    recent = t - timedelta(days=90)
    mask = (pv.post == int(ident)) & (pv.start >= np.datetime64(recent)) & (pv.end <= np.datetime64(t))
    ids = np.where(mask)[0]
    last = ids[np.argsort(pv.end[ids])][-12:][::-1]
    durations = (pv.end[ids] - pv.start[ids]).astype(float) / 60 if len(ids) else np.array([])
    totals = {}
    for i in ids:
        day = pv.end[i].astype(datetime).date().isoformat()
        d = totals.setdefault(day, [0.0, 0])
        d[0] += float(pv.energy[i]); d[1] += 1
    rows = [{"date": k, "energy_kwh": _r(v[0], 2), "sessions": v[1]} for k, v in sorted(totals.items())][-60:]
    return {**result, "available": True, "label": HISTORICAL_SESSION,
            "window": {"from": _iso(recent), "to": _iso(t)}, "sessions": len(ids),
            "energy_kwh": _r(pv.energy[ids].sum(), 2), "recorded_payments": _r(pv.payment[ids].sum(), 2),
            "connection_occupancy_90d": _r(pv.occupancy(recent, t).get(int(ident)), 4),
            "median_duration_minutes": _r(np.median(durations), 1) if len(durations) else None,
            "daily": rows,
            "recent_sessions": [{"session_id": str(pv.id[i]), "start": _iso(pv.start[i].astype(datetime)),
                                 "end": _iso(pv.end[i].astype(datetime)), "energy_kwh": _r(pv.energy[i], 2),
                                 "actual_payment": _r(pv.payment[i], 2), "abnormal": bool(pv.abnormal[i])} for i in last],
            "note": "Energy per recorded session; connection occupancy is not power utilisation. "
                    "Source does not provide charger rated power or within-session metering."}


def forecast_revision_history(ws: str, measure: str = "energy_kwh", limit: int = 60) -> dict[str, Any]:
    """Issued forecast vintages vs outcomes, scoped to the signed-in workspace.

    This is a list of observed platform vintages, not fabricated re-backtesting.
    """
    if measure not in ("energy_kwh", "sessions"):
        raise ValueError("measure must be energy_kwh or sessions")
    with store.platform() as db:
        rows = db.execute(select(PlatForecast).where(PlatForecast.workspace == ws,
                                                    PlatForecast.measure == measure)
                          .order_by(PlatForecast.id.desc()).limit(min(max(limit, 1), 200))).scalars().all()
        return {"workspace": ws, "measure": measure, "label": FORECAST,
                "rows": [{"id": f.id, "context": f.context, "origin": _iso(f.origin),
                          "target": str(f.target), "horizon": f.horizon, "model": f.model,
                          "p50": _r(f.p50), "p10": _r(f.p10), "p90": _r(f.p90),
                          "actual": _r(f.actual), "actual_kind": f.actual_kind,
                          "absolute_error": _r(abs(f.actual-f.p50)) if f.actual is not None and f.p50 is not None else None,
                          "input_through": _iso(f.input_through), "input_sha256": f.input_sha256}
                         for f in rows],
                "note": "Issued forecast vintages. An outcome appears only when recorded or simulated outcome becomes available. "
                        "Historical backtests and virtual-outcome evaluations are not interchangeable."}


def infrastructure_scenario_history(ws: str, limit: int = 12) -> dict[str, Any]:
    """Versioned, saved scenario studies; prior runs remain isolated and auditable."""
    with store.platform() as db:
        runs = db.execute(select(PlatSimRun).where(PlatSimRun.workspace == ws,
                                                   PlatSimRun.kind == "INFRASTRUCTURE")
                          .order_by(PlatSimRun.id.desc()).limit(min(max(limit, 1), 30))).scalars().all()
        return {"workspace": ws, "label": SIMULATED,
                "runs": [{"id": r.id, "created_at": _iso(r.created_at), "status": r.status,
                          "params": r.params, "summary": r.summary, "assumptions": r.assumptions}
                         for r in runs],
                "note": "Saved scenario runs use assumed infrastructure; they do not confirm actual site capacity."}


# ============================================================================ forecasting view
def forecast_view(ws: str, mode: str = "historical", measure: str = "energy_kwh",
                  charger_id: Optional[str] = None) -> dict[str, Any]:
    pv = pv_for(ws)
    if measure == "sessions" and pv.kind != "SESSIONS":
        raise ValueError("Session counts exist only for session workspaces.")
    t, tlabel = as_of(ws, mode)
    origin = t if pv.period == "MONTH" and t.day == 1 and t.hour == 0 else datetime.combine(
        (t.date() if pv.period == "DAY" else add_months(t.date().replace(day=1), 1)), datetime.min.time())
    if pv.period == "DAY" and t != origin:
        origin = datetime.combine(t.date(), datetime.min.time())          # last completed day boundary at the as-of time
    if charger_id is not None:
        if pv.kind != "SESSIONS":
            return {"workspace": ws, "mode": mode, "available": False, "charger_id": charger_id,
                    "measure": measure, "period": pv.period, "history": [], "forecasts": [],
                    "reason": "Recorded per-charger energy is unavailable: this workspace has no individual "
                              "charger-level measured session or meter records. Use Virtual Operations for a "
                              "clearly simulated per-charger forecast, or the site-level historical forecast."}
        if charger_id not in [str(i) for i in pv.post_ids]:
            raise ValueError("Unknown historical charging-post identifier for this workspace.")
        from app.platform.providers import Period
        # Respect the same daily attribution as the site-level historical forecast:
        # energy becomes available when a recorded session ends; arrivals count when started.
        d0 = pv.first.date()
        ndays = (pv.last.date() - d0).days + 1
        match = pv.post == int(charger_id)
        ends = (pv.end[match].astype("datetime64[D]") - np.datetime64(d0)).astype(int)
        starts = (pv.start[match].astype("datetime64[D]") - np.datetime64(d0)).astype(int)
        energies = np.bincount(ends, weights=pv.energy[match], minlength=ndays)
        counts = np.bincount(starts, minlength=ndays)
        per = []
        for n in range(ndays):
            dt = datetime.combine(d0 + timedelta(days=n), datetime.min.time())
            per.append(Period(dt, dt + timedelta(days=1), float(energies[n]),
                              int(counts[n]), dt + timedelta(days=1)))
    else:
        per = pv.periods()
    fc = SELECTED.forecast(per, origin, pv.period, measure)
    fp, n, through = F.fingerprint(per, origin, measure)
    if mode == "historical" and fc and charger_id is None:
        selected = SELECTED.selection(per, origin, pv.period, measure)
        _store_current(ws, origin, pv.period, measure, fc, fp, n, through, model=selected["version"] + "/" + selected["selected_model"])
    vis = [p for p in per if p.available_at <= origin]
    hist = vis[-(60 if pv.period == "DAY" else 24):]
    selected = SELECTED.selection(per, origin, pv.period, measure)
    bt = SELECTED.evaluation(selected)
    out = {"workspace": ws, "mode": mode, "as_of_label": tlabel, "measure": measure, "period": pv.period,
           "charger_id": charger_id, "available": bool(fc),
           "model": selected["selected_model"], "baseline": "Seasonal Baseline", "forecast_origin": _iso(origin),
           "model_selection": {"reason": selected["selection_reason"], "metrics": selected["metrics"]},
           "target_rule": ("Daily energy is attributed to the session end date; daily sessions are counted by start date."
                           if pv.kind == "SESSIONS" else ("KU monthly metered energy." if pv.period == "MONTH" else
                                                           "Daily total of the ACN Caltech research series (UTC days).")),
           "history": [{"period_start": _iso(p.start), "value": _r(p.sessions if measure == "sessions" else p.energy_kwh, 3),
                        "label": evidence_label(ws) if pv.kind != "SESSIONS" else DERIVED_HISTORICAL} for p in hist],
           "forecasts": [{"target": f.target.isoformat(), "horizon": f.horizon, "p50": _r(f.p50, 3), "p10": _r(f.p10, 3),
                          "p90": _r(f.p90, 3), "baseline": _r(f.baseline, 3), "label": FORECAST,
                          "interval": "empirical P10–P90 from past errors" if f.p10 is not None else "no interval (too few past errors)"}
                         for f in fc],
           "input": {"through": _iso(through), "periods": n, "sha256": fp},
           "evaluation": bt,
           "explanation": [selected["selection_reason"],
                           "Selected forecasts are used by recorded-data Forecasting, Home and Decisions. "
                           "Virtual Operations remains a separately labeled simulated site.",
                           "Intervals are calibrated on earlier errors; missing intervals indicate insufficient evidence.",
                           "The rolling backtest is also what chose the model, so its skill versus the baseline is optimistic. "
                           "The Forecast Journal scores forecasts issued before their outcomes were known."],
           "never_stitched": "Each horizon is a separate target period; the dashed line and band only link the points and "
                             "are not a forecast for the periods in between."}
    if ws == "KU":
        out["ku_model_lab"] = _ku_model_lab_summary(pv.campus)
    return out


def _explain(pv, fc, origin, measure) -> list[str]:
    if not fc:
        return ["Not enough history for a forecast at this point."]
    f = fc[0]
    if pv.period == "DAY":
        lines = [f"The +1 day forecast for {f.target:%a %d %b %Y} ({_r(f.p50, 1)}) is the average of the last four recorded "
                 f"{f.target:%A}s before {origin:%d %b %Y}.",
                 "Weekday patterns are used because recorded charging differs clearly between weekdays."]
    else:
        lines = [f"The +1 month forecast for {f.target:%b %Y} uses the same month last year scaled by the recent three months' "
                 "trend (or the last three months' average when a year of history is missing)."]
    if f.p10 is not None:
        lines.append(f"The P10–P90 range ({_r(f.p10, 1)}–{_r(f.p90, 1)}) comes from the model's own past errors; it is not a guarantee.")
    else:
        lines.append("No range is shown because there are too few past errors to estimate one.")
    return lines


def _ku_model_lab_summary(campus: str) -> dict[str, Any]:
    """Read cached lab metadata; never train an unrelated model on the forecast request."""
    try:
        import json
        from app.database import open_tenant_session
        from app.ku_lab_store import KUForecastRunDB
        db = open_tenant_session("KU")
        try:
            row = db.execute(select(KUForecastRunDB).where(KUForecastRunDB.campus==campus,
                             KUForecastRunDB.scope=="CAMPUS").order_by(KUForecastRunDB.created_at.desc()).limit(1)).scalar_one_or_none()
            if row is None:
                return {"available":False,"note":"Open KU Model Lab to run its separate research comparison. Recorded demand above uses the selected platform model."}
            payload=json.loads(row.payload)
            return {"available":row.status=="OK","model":row.selected_model,
                    "forecast":payload.get("forecast",[])[:6],"vintage":row.forecast_vintage,
                    "note":"Cached KU Model Lab run; independent from the selected platform forecast above."}
        finally:
            db.close()
    except Exception as exc:
        return {"available":False,"note":f"KU Model Lab cache unavailable: {type(exc).__name__}"}


def _store_current(ws, origin, period, measure, fc, fp, n, through, model=F.MODEL) -> None:
    with store.platform() as s:
        exists = s.execute(select(func.count()).select_from(PlatForecast).where(
            PlatForecast.workspace == ws, PlatForecast.context == "CURRENT", PlatForecast.origin == origin,
            PlatForecast.measure == measure, PlatForecast.model == model, PlatForecast.input_sha256 == fp)).scalar()
        if exists:
            return
        for f in fc:
            s.add(PlatForecast(workspace=ws, context="CURRENT", run_ref=fp[:40], origin=origin, target=f.target, period=period,
                               horizon=f.horizon, measure=measure, model=model, p10=f.p10, p50=f.p50, p90=f.p90,
                               input_through=through, input_count=n, input_sha256=fp))
    changes.log(ws, "FORECAST_ISSUED", f"Forecast issued from data through {through:%d %b %Y} ({measure}, origin {origin:%d %b %Y}).")


# ============================================================================ infrastructure
def infrastructure(ws: str, mode: str = "historical") -> dict[str, Any]:
    pv = pv_for(ws)
    t, tlabel = as_of(ws, mode)
    out = {"workspace": ws, "mode": mode, "as_of_label": tlabel}
    if pv.kind == "SESSIONS":
        start90 = t - timedelta(days=90)
        occ90 = pv.occupancy(start90, t)
        posts = []
        for meta in pv.posts_meta:
            p = meta["post_id"]
            m = (pv.post == p) & (pv.end <= np.datetime64(t))
            dur = (pv.end[m] - pv.start[m]).astype(float) / 3600
            rate = pv.energy[m][dur > 0.1] / dur[dur > 0.1]
            posts.append({"post_id": p, "category": meta["category"], "district": meta["district"],
                          "first_recorded": _iso(meta["first_start_at"]), "last_recorded": _iso(meta["last_end_at"]),
                          "sessions": int(m.sum()), "energy_kwh": _r(pv.energy[m].sum(), 1),
                          "occupancy_last_90_days": _r(occ90.get(p), 4),
                          "observed_average_rate_kw_p99": _r(np.percentile(rate, 99), 1) if len(rate) else None,
                          "rated_power_kw": None, "rated_power_note": "UNAVAILABLE — charger rated power is not provided by the source."})
        # hour-of-day occupancy profile (last 90 days)
        prof = np.zeros(24)
        days = 90
        # hour-of-day profile: connected seconds per hour of day / (posts × days × 3600)
        s0 = np.datetime64(start90)
        m = (pv.end > s0) & (pv.start < np.datetime64(t))
        for st, en in zip(pv.start[m].astype(datetime), pv.end[m].astype(datetime)):
            a, b = max(st, start90), min(en, t)
            while a < b:
                nxt = min(b, a.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
                prof[a.hour] += (nxt - a).total_seconds()
                a = nxt
        prof = prof / (len(pv.post_ids) * days * 3600)
        out.update({"evidence": HISTORICAL_SESSION, "assets": posts, "asset_count": len(posts),
                    "occupancy_by_hour_last_90_days": [_r(v, 4) for v in prof],
                    "occupancy_definition": "Share of time a vehicle was connected (recorded start → end) — connection occupancy, "
                                            "not electrical utilisation.",
                    "capacity": {"site_electrical_capacity_kw": None, "rated_power_kw": None,
                                 "note": "Measured charger power utilisation is unavailable because charger rated power and site "
                                         "electrical capacity are not provided. Use an infrastructure scenario with explicit "
                                         "assumptions instead."}})
    elif pv.kind == "MONTHLY_METER":
        try:
            from app import ku_service as svc
            inv = svc.inventory()["campuses"][pv.campus]
            out.update({"evidence": "VERIFIED INVENTORY (KU Facilities)", "campus": pv.campus,
                        "assets": [{"post_id": a["asset_id"], "name": a.get("name") or a.get("location"), "listed_kw": a.get("listed_kw"),
                                    "metered": bool(a.get("meter_id") or a.get("metered")), "connector": a.get("connector_type")}
                                   for a in inv["assets"]],
                        "asset_count": len(inv["assets"]), "summary": inv.get("summary"),
                        "capacity": {"note": "Listed kW from the KU inventory; site electrical limit UNKNOWN (not in Facilities sources)."}})
        except Exception as exc:  # noqa: BLE001
            out.update({"assets": [], "unavailable": f"KU inventory unavailable: {type(exc).__name__}"})
    else:
        out.update({"evidence": RESEARCH, "assets": [], "asset_count": None,
                    "capacity": {"note": "The ACN aggregate does not list individual chargers. The virtual charging site's "
                                         "configuration is under Research › Virtual site."}})
    return out


def infrastructure_scenario(ws: str, params: dict[str, Any], by: str) -> dict[str, Any]:
    pv = pv_for(ws)
    if pv.kind != "SESSIONS":
        raise ValueError("Session-level infrastructure scenarios need session data; this workspace has "
                         + ("monthly meter totals." if pv.kind == "MONTHLY_METER" else "a research aggregate."))
    # Validate optional operator-entered costs before writing either simulation run.
    for name in ("assumed_hardware_cost_per_post", "assumed_installation_cost_per_post", "assumed_annual_opex_per_post"):
        value = params.get(name)
        if value is not None and not (0 <= float(value) <= 1e8):
            raise ValueError("Scenario cost assumptions must be between 0 and 100,000,000")
    tariff = None
    if params.get("tariff_id"):
        tariff = C.get_tariff(ws, int(params["tariff_id"]))
    base = SIM.run(ws, {**params, "extra_posts": 0}, by, tariff, kind="INFRASTRUCTURE")
    alt = SIM.run(ws, params, by, tariff, kind="INFRASTRUCTURE")
    b, a = base["summary"], alt["summary"]
    # The user may enter a cost illustration. These are NOT hardware quotations,
    # and they cannot justify an INVEST decision without current site evidence.
    extra = int(params.get("extra_posts") or 0)
    hw = params.get("assumed_hardware_cost_per_post")
    inst = params.get("assumed_installation_cost_per_post")
    yearly = params.get("assumed_annual_opex_per_post")
    vals = (hw, inst, yearly)
    for v in vals:
        if v is not None and not (0 <= float(v) <= 1e8):
            raise ValueError("Scenario cost assumptions must be between 0 and 100,000,000")
    investment = None
    if any(x is not None for x in vals):
        investment = {"currency": WORKSPACES[ws]["currency"], "label": SIMULATED,
                      "extra_posts": extra,
                      "incremental_upfront_cost": _r(extra * (float(hw or 0) + float(inst or 0))),
                      "incremental_annual_opex": _r(extra * float(yearly or 0)),
                      "assumptions": {"hardware_per_post": hw, "installation_per_post": inst,
                                      "annual_opex_per_post": yearly},
                      "note": "Operator-entered cost scenario, NOT a quotation, forecast of profit, or investment approval. "
                              "ROI is not calculated without defensible annual revenue evidence."}
    return {"workspace": ws, "label": SIMULATED + " — infrastructure scenario", "baseline_run": base["run_id"], "scenario_run": alt["run_id"],
            "assumptions": alt["assumptions"], "financial_assumptions": investment,
            "comparison": {"arrivals": [b["arrivals"], a["arrivals"]], "not_served": [b["not_served"], a["not_served"]],
                           "energy_kwh": [b["energy_kwh"], a["energy_kwh"]], "peak_concurrent": [b["peak_concurrent"], a["peak_concurrent"]],
                           "assumed_capacity_exceeded_hours": [b["assumed_capacity_exceeded_hours"], a["assumed_capacity_exceeded_hours"]]},
            "note": "Both runs use the same seed and demand; only the scenario changes. Hypothetical posts are not existing facilities."}


# ============================================================================ finance
def _window_sessions(pv, t: datetime, days: int):
    start = t - timedelta(days=days)
    return (pv.start >= np.datetime64(start)) & (pv.end <= np.datetime64(t)), start


def finance(ws: str, mode: str = "historical", tariff_id: Optional[int] = None, window_days: int = 365) -> dict[str, Any]:
    pv = pv_for(ws)
    t, tlabel = as_of(ws, mode)
    st = C.get_settings(ws)["values"]
    cur = WORKSPACES[ws]["currency"]
    tariffs = C.list_tariffs(ws)
    active = tariffs["active"]
    chosen = C.get_tariff(ws, tariff_id) if tariff_id else active
    out = {"workspace": ws, "mode": mode, "as_of_label": tlabel, "currency": cur, "currency_symbol": T.currency_symbol(cur),
           "active_tariff": active, "scenario_tariff": chosen}
    pc = st.get("procurement_cost_per_kwh")
    if pv.kind == "SESSIONS":
        m, start = _window_sessions(pv, t, window_days)
        energy = float(pv.energy[m].sum())
        out["window"] = {"from": _iso(start), "to": _iso(t), "sessions": int(m.sum()), "energy_kwh": _r(energy, 1)}
        out["recorded"] = {"label": HISTORICAL_SESSION, "currency": "CNY",
                           "actual_payments": _r(pv.payment[m].sum()), "electricity_charges": _r(pv.elec_cost[m].sum()),
                           "service_charges": _r(pv.service[m].sum()), "transaction_amounts": _r(pv.amount[m].sum()),
                           "average_paid_per_kwh": _r(pv.payment[m].sum() / energy, 4) if energy else None,
                           "note": "Recorded in the source; never changed by any tariff scenario."}
        # Restore the richer historical financial drilldowns while keeping the source's
        # actual customer payments separate from tariff scenarios and procurement costs.
        recorded_posts = []
        for post in (getattr(pv, "post_ids", []) if hasattr(pv, "post") else []):
            q = m & (pv.post == post)
            npost = int(q.sum())
            if npost:
                recorded_posts.append({"post_id": str(post), "sessions": npost,
                                       "energy_kwh": _r(pv.energy[q].sum(), 1),
                                       "actual_payments": _r(pv.payment[q].sum(), 2),
                                       "electricity_charges": _r(pv.elec_cost[q].sum(), 2),
                                       "service_charges": _r(pv.service[q].sum(), 2)})
        out["recorded_by_charger"] = {"label": HISTORICAL_SESSION, "currency": "CNY", "posts": recorded_posts,
                                      "note": "Amounts are original customer transaction fields, not operator electricity costs."}
        months: dict[str, dict] = {}
        for i in np.where(m)[0]:
            mo = str(pv.end[i].astype("datetime64[M]"))
            row = months.setdefault(mo, {"month": mo, "period_start": mo + "-01", "sessions": 0,
                                        "energy_kwh": 0.0, "actual_payments": 0.0,
                                        "electricity_charges": 0.0, "service_charges": 0.0})
            row["sessions"] += 1
            row["energy_kwh"] += float(pv.energy[i])
            row["actual_payments"] += float(pv.payment[i])
            row["electricity_charges"] += float(pv.elec_cost[i])
            row["service_charges"] += float(pv.service[i])
        out["recorded_monthly"] = {"label": HISTORICAL_SESSION, "currency": "CNY",
                                   "rows": [{k: _r(v, 2) if isinstance(v, float) else v for k,v in x.items()}
                                            for _,x in sorted(months.items())],
                                   "rule": "Each completed session is attributed to its recorded end month."}

        def scen(tar):
            if tar is None:
                return None
            total, exact = 0.0, True
            for i in np.where(m)[0]:
                c, ex = T.session_charge(tar, pv.start[i].astype(datetime), pv.end[i].astype(datetime), float(pv.energy[i]))
                total += c
                exact = exact and ex
            return {"tariff_id": tar.get("id"), "version": tar.get("version"), "description": T.describe(tar), "revenue": _r(total),
                    "label": FINANCIAL_SCENARIO, "basis": "EXACT (flat price × recorded energy)" if exact else T.ESTIMATE_METHOD}
        out["scenario"] = scen(chosen)
        compare = [{"mode": "FREE", "currency": cur, "definition": {"price_per_kwh": 0.0}, "id": None, "version": None}]
        if tariffs["imported_tou_available"]:
            compare.append({"mode": "IMPORTED_TOU", "currency": "CNY", "id": None, "version": None,
                            "definition": T.normalize("IMPORTED_TOU", {}, "CNY", C.tou_reference(ws))})
        out["comparison"] = [dict(scen(x), name=("Free charging" if x["mode"] == "FREE" else "Imported time-of-use reference (energy only)"))
                             for x in compare]
    elif pv.kind == "MONTHLY_METER":
        per = [p for p in pv.periods() if p.available_at <= t][-12:]
        energy = sum(p.energy_kwh for p in per)
        out["window"] = {"from": _iso(per[0].start) if per else None, "to": _iso(per[-1].end) if per else None, "months": len(per),
                         "energy_kwh": _r(energy, 1)}
        out["recorded"] = {"label": HISTORICAL_MEASURED, "note": "KU records contain energy only — no customer payments are recorded."}
        if chosen:
            v, basis = T.period_charge(chosen, energy)
            out["scenario"] = {"tariff_id": chosen["id"], "version": chosen["version"], "description": chosen["description"],
                               "revenue": _r(v), "basis": basis, "label": FINANCIAL_SCENARIO}
        out["comparison"] = []
    else:
        hrs = [(h, v) for h, v in pv.hourly if h <= t][-24 * 365:]
        energy = sum(v for _, v in hrs)
        out["window"] = {"from": _iso(hrs[0][0]) if hrs else None, "to": _iso(hrs[-1][0]) if hrs else None, "energy_kwh": _r(energy, 1)}
        out["recorded"] = {"label": RESEARCH, "note": "The research aggregate has no payment records."}
        if chosen:
            v, basis = T.period_charge(chosen, energy, np.array([v for _, v in hrs]), [h for h, _ in hrs])
            out["scenario"] = {"tariff_id": chosen["id"], "version": chosen["version"], "description": chosen["description"],
                               "revenue": _r(v), "basis": basis, "label": FINANCIAL_SCENARIO}
        out["comparison"] = []
    e_kwh = (out.get("window") or {}).get("energy_kwh") or 0
    # Explicit operator procurement assumptions take precedence. For the three
    # source-backed China workspaces, offer the original TOU schedule as a
    # clearly labelled *reference* expense estimate, NOT verified purchase cost.
    cm = C.cost_model(ws)
    reference = cm["tariff"] if cm["mode"] == "SOURCE_TOU" else None
    if cm["tariff"] is None:
        out["procurement"] = {"label": "NOT CONFIGURED", "note": "No electricity purchasing cost is configured (Finance › "
                              "Electricity cost). Free customer charging does not mean free electricity."}
    elif pv.kind == "SESSIONS":
        total = sum(T.session_charge(cm["tariff"], pv.start[i].astype(datetime), pv.end[i].astype(datetime), float(pv.energy[i]))[0]
                    for i in np.where(m)[0]) if cm["flat"] is None else cm["flat"] * e_kwh
        out["procurement"] = {"label": cm["basis"], "mode": cm["mode"], "currency": cm["currency"], "cost": _r(total),
                              "periods": cm["periods"], "source": cm["source"], "verified_procurement_cost": False,
                              "sessions_priced": int(m.sum()), "energy_kwh": _r(energy, 1), "note": cm["note"]}
    else:
        v, basis = (T.period_charge(cm["tariff"], e_kwh) if pv.kind == "MONTHLY_METER" else
                    T.period_charge(cm["tariff"], e_kwh, np.array([v for _, v in hrs]), [h for h, _ in hrs]))
        out["procurement"] = {"label": cm["basis"], "mode": cm["mode"], "currency": cm["currency"], "cost": _r(v), "basis": basis,
                              "periods": cm["periods"], "source": cm["source"], "verified_procurement_cost": False, "note": cm["note"]}
    scenario_revenue = (out.get("scenario") or {}).get("revenue")
    proc = out["procurement"]
    if scenario_revenue is not None and proc.get("cost") is not None:
        out["scenario"]["margin_vs_procurement_assumption"] = _r(scenario_revenue - proc["cost"])
        out["scenario"]["margin_note"] = ("Scenario revenue less estimated reference electricity expense; "
                                            "NOT verified operating profit." if reference is not None
                                            else "Scenario revenue less operator-entered electricity cost assumption; "
                                                 "NOT verified operating profit.")
    if ws == "KU":
        out["free_charging_note"] = ("KU customer charging is FREE by default: customer revenue is AED 0. The university's "
                                     "electricity cost is separate and is not assumed to be zero.")
    return out


def tariff_compare(ws: str, ids: list[int], window_days: int = 365) -> dict[str, Any]:
    return {"workspace": ws, "rows": [finance(ws, "historical", tid, window_days)["scenario"] for tid in ids]}


def tariff_preview(ws: str, body: dict[str, Any]) -> dict[str, Any]:
    cur = (body.get("currency") or WORKSPACES[ws]["currency"]).upper()
    d = T.normalize(body.get("mode"), body.get("definition") or {}, cur, C.tou_reference(ws))
    tar = {"mode": body["mode"].upper(), "currency": cur, "definition": d, "id": None, "version": "preview"}
    day = date(2024, 1, 1)   # a Monday — one row per weekday, Monday to Sunday
    grid = [{"day": (day + timedelta(days=k)).strftime("%A"),
             "prices": [T.price_at(tar, datetime.combine(day + timedelta(days=k), datetime.min.time()) + timedelta(hours=h))
                        for h in range(24)]} for k in range(7)]
    fin = None
    pv = pv_for(ws)
    if pv.kind == "SESSIONS":
        m, _ = _window_sessions(pv, pv.last, 30)
        total = 0.0
        for i in np.where(m)[0]:
            total += T.session_charge(tar, pv.start[i].astype(datetime), pv.end[i].astype(datetime), float(pv.energy[i]))[0]
        fin = {"last_30_days_scenario_revenue": _r(total), "recorded_payments_same_sessions": _r(pv.payment[m].sum()),
               "label": FINANCIAL_SCENARIO}
    return {"valid": True, "definition": d, "description": T.describe(tar), "hourly_prices": grid, "finance_preview": fin}


# ============================================================================ sustainability
def sustainability(ws: str, mode: str = "historical") -> dict[str, Any]:
    pv = pv_for(ws)
    t, tlabel = as_of(ws, mode)
    st = C.get_settings(ws)["values"]
    ef = st.get("emission_factor_kg_per_kwh")
    per = [p for p in pv.periods() if p.available_at <= t]
    months: dict[str, float] = {}
    for p in per:
        months[p.start.strftime("%Y-%m")] = months.get(p.start.strftime("%Y-%m"), 0.0) + p.energy_kwh
    rows = [{"month": k, "energy_kwh": _r(v, 1), "co2e_kg": _r(v * ef, 1) if ef is not None else None} for k, v in sorted(months.items())][-24:]
    last12 = sum(v for k, v in sorted(months.items())[-12:])
    out = {"workspace": ws, "mode": mode, "as_of_label": tlabel, "label": "Electricity-related CO₂e (location-based)",
           "factor": {"kg_per_kwh": ef, "year": st.get("emission_factor_year"), "source": st.get("emission_factor_source"),
                      "class": st.get("emission_factor_class")},
           "monthly": rows, "last_12_months": {"energy_kwh": _r(last12, 1), "co2e_kg": _r(last12 * ef, 1) if ef is not None else None},
           "method": "CO₂e = energy × configured grid emission factor. These are the emissions attributable to the electricity "
                     "used — not 'avoided' emissions.",
           "energy_label": evidence_label(ws) if pv.kind != "SESSIONS" else DERIVED_HISTORICAL}
    if ef is None:
        out["unavailable"] = "No emission factor configured for this workspace (Settings). Factors are never copied between countries."
    with store.platform() as s:
        run = s.execute(select(PlatSimRun).where(PlatSimRun.workspace == ws, PlatSimRun.kind == "FUTURE").order_by(PlatSimRun.id.desc())).scalars().first()
        if run is not None and ef is not None:
            e = (run.summary or {}).get("energy_kwh") or 0
            out["scenario"] = {"label": SIMULATED, "run_id": run.id, "energy_kwh": e, "co2e_kg": _r(e * ef, 1)}
    return out


# ============================================================================ decisions (MONITOR / ABSTAIN safeguards)
def _session_metrics(pv, t: datetime) -> dict[str, Any]:
    a = t - timedelta(days=90)
    b = a - timedelta(days=90)
    cur = (pv.end > np.datetime64(a)) & (pv.end <= np.datetime64(t))
    prev = (pv.end > np.datetime64(b)) & (pv.end <= np.datetime64(a))
    e1, e0 = float(pv.energy[cur].sum()), float(pv.energy[prev].sum())
    occ = pv.occupancy(a, t)
    return {"energy_90d": e1, "energy_prev_90d": e0, "trend": (e1 / e0 - 1) if e0 > 0 else None,
            "occupancy_mean": float(np.mean(list(occ.values()))) if occ else None, "occupancy_max_post": max(occ.values()) if occ else None,
            "sessions_90d": int(((pv.start > np.datetime64(a)) & (pv.start <= np.datetime64(t))).sum())}


def decision(ws: str, mode: str = "historical") -> dict[str, Any]:
    pv = pv_for(ws)
    w = WORKSPACES[ws]
    now = datetime.now()
    safeguards = ("EVision recommends investment only when recent, sufficient evidence shows sustained high use and forecast "
                  "growth. Otherwise it says MONITOR, and ABSTAIN when the evidence cannot support a decision.")
    if mode == "simulation":
        with store.platform() as s:
            run = s.execute(select(PlatSimRun).where(PlatSimRun.workspace == ws).order_by(PlatSimRun.id.desc())).scalars().first()
            summ = run.summary if run else None
            run_id, run_assumptions = (run.id, list(run.assumptions or [])) if run else (None, [])
        if not summ:
            return {"action": "ABSTAIN", "mode": mode, "title": "No simulation has been run yet.", "what": "No simulated data exist.",
                    "why": "Simulation results are needed to discuss a scenario.", "do": "Run a future simulation (Activity › Simulation).",
                    "evidence": [], "safeguards": safeguards, "label": SIMULATED}
        ns = summ.get("not_served")
        share = (ns / summ["arrivals"]) if ns is not None and summ.get("arrivals") else None
        return {"action": "MONITOR", "mode": mode, "label": SIMULATED,
                "title": "Simulation results are scenarios, not evidence for investment.",
                "what": f"Simulation #{run_id}: {summ.get('energy_kwh')} kWh" + (f", {ns} arrivals not served ({share:.1%})" if share is not None else "") + ".",
                "why": "A simulation shows what could happen under its assumptions; it cannot confirm real demand.",
                "do": "Use the scenario to decide what to monitor in real data; validate before any investment.",
                "evidence": run_assumptions, "safeguards": safeguards}
    if w["kind"] == "RESEARCH":
        return {"action": "ABSTAIN", "mode": mode, "label": RESEARCH,
                "title": "Research data — no investment decision for an operating site.",
                "what": "This workspace holds research datasets and replays, not an organisation's operating site.",
                "why": "Decisions about real infrastructure need that site's own measurements.",
                "do": "Use the virtual charging site and research validation to test methods; apply them to real sites with their own data.",
                "evidence": ["ACN Caltech research aggregate", "Virtual charging site (simulated)"], "safeguards": safeguards}
    t, tlabel = as_of(ws, mode)
    reference_now = t if mode == "replay" else now
    age_days = (reference_now - pv.last).days if mode != "replay" else 0
    if w["kind"] == "MONTHLY_METER":
        per = [p for p in pv.periods() if p.available_at <= t]
        last3 = sum(p.energy_kwh for p in per[-3:])
        prev3 = sum(p.energy_kwh for p in per[-15:-12]) if len(per) >= 15 else None
        trend = (last3 / prev3 - 1) if prev3 else None
        ev = [f"Latest metered month: {per[-1].start:%b %Y} ({per[-1].energy_kwh:,.0f} kWh).",
              f"Last 3 months vs the same months a year earlier: {trend:+.1%}." if trend is not None else "Less than 15 months of history.",
              "Monthly totals show averages only, not peak demand or queues."]
        # Monthly demand alone does not establish queues, peaks or investment returns.
        # Do not synchronously fit the separate KU research lab to make this decision.
        stale = age_days > STALE_DAYS
        action = "ABSTAIN" if stale else "MONITOR"
        res = {"action": action, "mode": mode, "label": HISTORICAL_MEASURED,
               "title": ("KU evidence is too old for a decision." if stale else
                         "Keep monitoring KU demand — monthly data cannot justify new chargers on their own."),
               "what": f"KU {pv.campus} campus metered energy, last 3 months {last3:,.0f} kWh" + (f" ({trend:+.1%} year on year)." if trend is not None else "."),
               "why": "Monthly meter totals cannot show peak-hour queues or unserved demand, which an investment case needs.",
               "do": "Keep customer charging free, track monthly energy and collect session/peak data before any investment.",
               "evidence": ev, "safeguards": safeguards}
        return _record_decision(ws, mode, res)
    m = _session_metrics(pv, t)
    fc = SELECTED.forecast(pv.periods(), datetime.combine(t.date(), datetime.min.time()), "DAY", "energy_kwh")
    # Dates in sentences read "31 Dec 2021", as on every screen, not "2021-12-31".
    ev = [f"Recorded energy, last 90 days to {t:%d %b %Y}: {m['energy_90d']:,.0f} kWh"
          + (f" ({m['trend']:+.1%} vs the previous 90 days)." if m["trend"] is not None else "."),
          f"Connection occupancy (last 90 days): mean {m['occupancy_mean']:.1%}, busiest post {m['occupancy_max_post']:.1%}.",
          "Charger ratings and site capacity are not in the data, so power utilisation cannot be measured."]
    if fc and fc[0].p10 is not None:
        ev.append(f"Next-day energy forecast {fc[0].p50:,.0f} kWh (P10–P90 {fc[0].p10:,.0f}–{fc[0].p90:,.0f}).")
    if mode != "replay" and age_days > STALE_DAYS:
        res = {"action": "ABSTAIN", "mode": mode, "label": HISTORICAL_SESSION,
               "title": f"Recorded evidence ends {pv.last:%d %b %Y} — too old for an investment decision today.",
               "what": f"The historical dataset covers {pv.first:%b %Y}–{pv.last:%b %Y}; current conditions at the site are unknown.",
               "why": "Investing on evidence that is years old risks building for demand that no longer exists (or missing growth).",
               "do": "Use replay and simulation to study the recorded patterns; obtain recent session data before any investment.",
               "evidence": ev, "safeguards": safeguards}
        return _record_decision(ws, mode, res)
    high = (m["occupancy_max_post"] or 0) >= 0.85 and (m["occupancy_mean"] or 0) >= 0.6
    growing = (m["trend"] or 0) >= 0.10 and bool(fc) and fc[0].p10 is not None and fc[0].p10 > (m["energy_90d"] / 90)
    if high and growing:
        res = {"action": "INVEST", "mode": mode, "label": HISTORICAL_SESSION if mode != "replay" else HISTORICAL_REPLAY,
               "title": "Sustained high occupancy and growing demand — prepare an expansion study.",
               "what": "Posts are connected most of the time and demand is rising.",
               "why": "Drivers may be unable to find a free post; growth would make it worse.",
               "do": "Commission a capacity study (ratings, electrical limit) before committing capital.", "evidence": ev,
               "safeguards": safeguards}
    else:
        res = {"action": "MONITOR", "mode": mode, "label": HISTORICAL_SESSION if mode != "replay" else HISTORICAL_REPLAY,
               "title": "Keep monitoring — the evidence does not show sustained congestion with growth.",
               "what": ev[0], "why": "Investment needs sustained high occupancy together with forecast growth; one of them is missing.",
               "do": "Watch busy hours and monthly energy; revisit if occupancy stays above 60% with growth above 10%.",
               "evidence": ev, "safeguards": safeguards}
    return _record_decision(ws, mode, res)


def _record_decision(ws: str, mode: str, res: dict[str, Any]) -> dict[str, Any]:
    if mode != "historical":
        return res
    fp = hashlib.sha256(f"{res['action']}|{res['title']}".encode()).hexdigest()
    with store.platform() as s:
        last = s.execute(select(PlatDecision).where(PlatDecision.workspace == ws, PlatDecision.mode == mode)
                         .order_by(PlatDecision.id.desc())).scalars().first()
        if last is None or last.evidence_fingerprint != fp:
            s.add(PlatDecision(workspace=ws, mode=mode, action=res["action"], title=res["title"], evidence_fingerprint=fp))
            changed = last is not None
        else:
            changed = False
    if changed:
        changes.log(ws, "DECISION_CHANGED", f"Decision is now {res['action']}: {res['title']}")
    return res


# ============================================================================ alerts
def alerts(ws: str, mode: str = "historical") -> dict[str, Any]:
    if mode == "operations":
        from app.platform import operations as OPS
        st = OPS.state(ws)
        return {"workspace": ws, "mode": mode, "as_of_label": f"Virtual time {datetime.fromisoformat(st['clock']):%d %b %Y %H:%M}",
                "alerts": OPS.alerts(ws),
                "note": "Virtual-operation alerts. Historical-data limitations are shown under Historical Data; security incidents "
                        "in the Security Center."}
    pv = pv_for(ws)
    t, tlabel = as_of(ws, mode)
    items = []

    def add(sev, cat, title, detail, label):
        advice = {"DATA_FRESHNESS": "Obtain updated charging observations before making an investment decision.",
                  "DEMAND_CHANGE": "Review daily and charger-level demand trends before changing infrastructure.",
                  "OPERATIONS": "Review affected charger sessions and recorded termination causes.",
                  "DATA_QUALITY": "Inspect affected source records; do not assume an attack.",
                  "SECURITY": "Open Security Center → Incidents and verify the evidence and verdict."}
        items.append({"severity": sev, "category": cat, "title": title, "detail": detail, "label": label,
                      "why_it_matters": detail, "suggested_action": advice.get(cat, "Investigate the supporting evidence."),
                      "evidence_kind": label})
    if mode != "replay":
        age = (datetime.now() - pv.last).days
        if age > STALE_DAYS:
            add("WARNING", "DATA_FRESHNESS", f"Recorded data end {pv.last:%d %b %Y} ({age // 365} y {age % 365 // 30} m ago)",
                "No newer data are available; decisions abstain from investment.", evidence_label(ws))
    if pv.kind == "SESSIONS":
        a30 = t - timedelta(days=30)
        cur = (pv.end > np.datetime64(a30)) & (pv.end <= np.datetime64(t))
        prev = (pv.end > np.datetime64(a30 - timedelta(days=30))) & (pv.end <= np.datetime64(a30))
        e1, e0 = float(pv.energy[cur].sum()), float(pv.energy[prev].sum())
        if e0 > 0 and abs(e1 / e0 - 1) >= 0.25:
            add("WARNING" if e1 < e0 else "INFO", "DEMAND_CHANGE", f"Recorded energy {e1 / e0 - 1:+.0%} vs the previous 30 days",
                f"{e1:,.0f} kWh vs {e0:,.0f} kWh (to {t:%d %b %Y}).", DERIVED_HISTORICAL)
        ab1 = float(pv.abnormal[cur].mean()) if cur.any() else 0
        ab0 = float(pv.abnormal[prev].mean()) if prev.any() else 0
        if cur.sum() >= 50 and ab1 >= 0.15 and ab1 - ab0 >= 0.05:
            add("WARNING", "OPERATIONS", f"Abnormal session endings rose to {ab1:.0%}",
                f"Previous 30 days: {ab0:.0%}. Check charger faults (termination causes in Insights).", HISTORICAL_SESSION)
        z = float((pv.energy[cur] == 0).mean()) if cur.any() else 0
        if z >= 0.2:
            add("INFO", "DATA_QUALITY", f"{z:.0%} of recent sessions recorded zero energy",
                "Zero-energy sessions are kept as recorded and flagged.", HISTORICAL_SESSION)
    try:
        from app.security import api as _sa  # noqa: F401
        from app.security import store as sstore
        from app.security.models import SecAudit
        with sstore.session_scope() as db:
            open_v = db.execute(select(func.count()).select_from(SecAudit).where(
                SecAudit.tenant == ws, SecAudit.is_test.is_(False), SecAudit.review_status == "OPEN",
                (SecAudit.status == "quarantined") | ((SecAudit.status == "failed") & (SecAudit.channel == "forecast_integrity")))).scalar()
        if open_v:
            add("CRITICAL" if open_v >= 5 else "WARNING", "SECURITY", f"{n_of(open_v, 'open security investigation')}",
                "Rejected readings or failed checks await review (Security Center › Incidents).", "SECURITY")
    except Exception:  # noqa: BLE001
        pass
    order = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}
    items.sort(key=lambda x: order.get(x["severity"], 3))
    return {"workspace": ws, "mode": mode, "as_of_label": tlabel, "alerts": items}


# ============================================================================ executive Home
def home(ws: str, mode: str, email: str, record_visit: bool = True) -> dict[str, Any]:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    w = WORKSPACES[ws]
    pv = pv_for(ws)
    src = data_source(ws)
    mode_text = {
        "historical": (f"Showing recorded {w['category']} charging activity from the historical dataset."
                       if w["kind"] == "SESSIONS" else
                       {"MONTHLY_METER": "Showing Khalifa University's recorded monthly meter energy.",
                        "RESEARCH": "Showing research data (ACN Caltech hourly aggregate) — not an operating site."}[w["kind"]]),
        "replay": None, "simulation": None,
        "security_test": "Showing isolated cybersecurity-test results. No actual historical records were modified.",
        "operations": (f"Virtual operations of {w['display_name']}, driven by its recorded charging patterns — not live charger "
                       "telemetry." if w["kind"] == "SESSIONS" else
                       {"MONTHLY_METER": "Virtual operations of KU's metered chargers, calibrated to its monthly meter data — not "
                                         "live charger telemetry.",
                        "RESEARCH": "Virtual operations of a research charging site driven by the ACN research profile — not "
                                    "live charger telemetry."}[w["kind"]]),
    }
    r = R.active(ws) if mode == "replay" else None
    if mode == "replay":
        what = "charging sessions" if w["kind"] == "SESSIONS" else "activity"
        mode_text["replay"] = (f"Replaying recorded {w['display_name']} {what}. Current replay time: {r.clock:%d %b %Y %H:%M}."
                               if r else "No replay is running — start one in Activity › Historical Replay.")
    if mode == "simulation":
        what = "charging activity" if w["kind"] == "SESSIONS" else "activity"
        mode_text["simulation"] = f"Showing hypothetical {w['display_name']} {what} generated from historical patterns."
    from app.platform import operations as OPS
    out = {"workspace": ws, "mode": mode, "mode_label": {"historical": evidence_label(ws), "replay": HISTORICAL_REPLAY + " — NOT LIVE",
                                                         "simulation": SIMULATED, "security_test": SECURITY_TEST,
                                                         "operations": OPS.VIRTUAL}[mode],
           "mode_text": mode_text[mode], "source_indicator": OPS.INDICATOR if mode == "operations" else src["indicator"],
           "data_source": src,
           "generated_at": datetime.now(timezone.utc).isoformat()}
    if mode == "operations":
        out.update(OPS.home(ws))
        # v21.5: Home aggregates the most important recommendations (same ids/evidence as Decisions) and the investment status
        from app.platform import recommendations as REC
        out["recommendations"] = REC.recommendations(ws, "home")["recommendations"]
        inv = decision(ws, "historical")
        out["investment"] = {"action": inv["action"], "title": inv["title"]}
    elif mode == "security_test":
        out.update(_home_security(ws))
    elif mode == "simulation":
        out.update(_home_simulation(ws))
    elif mode == "replay" and r is None:
        out.update({"kpis": [], "summary": [mode_text["replay"]], "decision": decision(ws, "historical"), "chart": None})
    else:
        out.update(_home_evidence(ws, mode, pv))
    for k, default in (("as_of", None), ("as_of_label", None), ("kpis", []), ("summary", []), ("decision", None), ("chart", None),
                       ("simulation_run", None), ("operations", None), ("recommendations", []), ("investment", None)):
        out.setdefault(k, default)          # one layout in every workspace and mode
    out["alerts"] = [a for a in alerts(ws, mode if mode in ("historical", "replay", "operations") else "historical")["alerts"]
                     if a["severity"] in ("CRITICAL", "WARNING")][:3]
    out["since_last_visit"] = changes.visit(ws, email, record=record_visit)
    return out


def _kpi(key, label, value, unit, basis, label_ev, note=None, digits=None):
    # digits: fixed decimals for the app to show, so a live tile does not jump between "94.7 kWh" and "80 kWh".
    return {"key": key, "label": label, "value": value, "unit": unit, "basis": basis, "evidence": label_ev, "note": note,
            "digits": digits}


def _home_evidence(ws: str, mode: str, pv) -> dict[str, Any]:
    t, tlabel = as_of(ws, mode)
    days = int(C.get_settings(ws)["values"].get("home_window_days") or 30)
    kpis, summary = [], []
    dec = decision(ws, mode)
    lab = HISTORICAL_REPLAY if mode == "replay" else evidence_label(ws)
    per = [p for p in pv.periods() if p.available_at <= t]
    if pv.kind == "SESSIONS":
        a = t - timedelta(days=days)
        cur = (pv.end > np.datetime64(a)) & (pv.end <= np.datetime64(t))
        starts = (pv.start > np.datetime64(a)) & (pv.start <= np.datetime64(t))
        prev = (pv.end > np.datetime64(a - timedelta(days=days))) & (pv.end <= np.datetime64(a))
        e1, e0 = float(pv.energy[cur].sum()), float(pv.energy[prev].sum())
        occ = pv.occupancy(a, t)
        fc = SELECTED.forecast(pv.periods(), datetime.combine(t.date(), datetime.min.time()), "DAY", "energy_kwh", [1, 7])
        kpis = [
            _kpi("energy", f"Energy, last {days} days", _r(e1, 0), "kWh", "Recorded session energy (by end time)", lab,
                 f"{e1 / e0 - 1:+.0%} vs previous {days} days" if e0 else None),
            _kpi("sessions", f"Charging sessions, last {days} days", int(starts.sum()), "sessions", "Recorded session starts", lab),
            _kpi("forecast", f"Forecast {fc[0].target:%d %b}" if fc else "Forecast", _r(fc[0].p50, 0) if fc else None, "kWh",
                 "Next-day energy (P50)", FORECAST, f"P10–P90 {fc[0].p10:,.0f}–{fc[0].p90:,.0f}" if fc and fc[0].p10 is not None else None),
            _kpi("occupancy", "Connection occupancy", _r(float(np.mean(list(occ.values()))) * 100, 1), "%",
                 "Share of time a vehicle was connected (all posts)", DERIVED_HISTORICAL,
                 "Power utilisation unavailable: charger ratings are not in the data."),
            _kpi("payments", f"Recorded payments, last {days} days", _r(pv.payment[cur].sum(), 0), "CNY",
                 "Actual payments recorded in the source", lab),
        ]
        busiest = max(occ, key=occ.get)
        hrs = pv.start[starts].astype(datetime)
        peak_h = Counter(x.hour for x in hrs).most_common(1)
        summary = [
            f"In the {days} days to {t:%d %b %Y}, {int(starts.sum()):,} recorded sessions delivered {e1:,.0f} kWh"
            + (f" ({e1 / e0 - 1:+.0%} on the previous {days} days)." if e0 else "."),
            (f"Busiest start hour: {peak_h[0][0]:02d}:00; busiest post: {busiest} ({occ[busiest]:.0%} of the time connected)."
             if peak_h else "No sessions in this window."),
            (f"Expected energy on {fc[0].target:%d %b}: about {fc[0].p50:,.0f} kWh." if fc else "Not enough history for a forecast."),
            f"Decision: {dec['action']} — {dec['title']}",
        ]
    elif pv.kind == "MONTHLY_METER":
        last, prev = per[-1], per[-2] if len(per) > 1 else None
        fc = SELECTED.forecast(pv.periods(), last.end, "MONTH", "energy_kwh", [1])
        fin = finance(ws, mode)
        kpis = [
            _kpi("energy", f"Energy, {last.start:%b %Y}", _r(last.energy_kwh, 0), "kWh", f"Metered ({pv.scope_label})", lab,
                 f"{last.energy_kwh / prev.energy_kwh - 1:+.0%} vs {prev.start:%b %Y}" if prev and prev.energy_kwh else None),
            _kpi("sessions", "Charging sessions", None, "sessions", "Not recorded", lab, "KU meter data contain no session records."),
            _kpi("forecast", f"Forecast {fc[0].target:%b %Y}" if fc else "Forecast", _r(fc[0].p50, 0) if fc else None, "kWh",
                 "Next month (P50)", FORECAST, f"P10–P90 {fc[0].p10:,.0f}–{fc[0].p90:,.0f}" if fc and fc[0].p10 is not None else None),
            _kpi("revenue", "Customer charging revenue", (fin.get("scenario") or {}).get("revenue"), "AED",
                 (fin.get("active_tariff") or {}).get("description") or "Free customer charging", FINANCIAL_SCENARIO,
                 "Electricity cost is reported separately (Finance)."),
            _kpi("coverage", "Metered months", len(per), "months", "Months with complete meter data", lab,
                 f"{n_of(len(pv.excluded), 'incomplete month')} excluded" if pv.excluded else None),
        ]
        summary = [f"{last.start:%B %Y}: {last.energy_kwh:,.0f} kWh metered on the {pv.campus} campus"
                   + (f" ({last.energy_kwh / prev.energy_kwh - 1:+.0%} on {prev.start:%B})." if prev and prev.energy_kwh else "."),
                   "Customer charging is free; the university's electricity cost is reported separately.",
                   (f"Expected next month ({fc[0].target:%B %Y}): about {fc[0].p50:,.0f} kWh." if fc else "Not enough history for a forecast."),
                   f"Decision: {dec['action']} — {dec['title']}"]
    else:
        last30 = per[-30:]
        e = sum(p.energy_kwh for p in last30)
        fc = SELECTED.forecast(pv.periods(), per[-1].end, "DAY", "energy_kwh", [1])
        kpis = [_kpi("energy", "Research energy, last 30 days", _r(e, 0), "kWh", "ACN Caltech hourly aggregate", RESEARCH),
                _kpi("daily", "Average per day", _r(e / max(1, len(last30)), 0), "kWh", "Daily total (UTC days)", RESEARCH),
                _kpi("forecast", f"Forecast {fc[0].target:%d %b %Y}" if fc else "Forecast", _r(fc[0].p50, 0) if fc else None, "kWh",
                     "Next day (P50)", FORECAST),
                _kpi("coverage", "Complete research days", pv.complete_days, "days", "Days with 24 hourly values", RESEARCH)]
        summary = [f"Research series: {e:,.0f} kWh over the last 30 recorded days (ending {per[-1].start:%d %b %Y}).",
                   "This workspace holds research data and replays, not an operating site.",
                   f"Decision: {dec['action']} — {dec['title']}"]
    hist = per[-60:] if pv.period == "DAY" else per[-24:]
    origin = datetime.combine(t.date(), datetime.min.time()) if pv.period == "DAY" else per[-1].end
    fc_all = SELECTED.forecast(pv.periods(), origin, pv.period, "energy_kwh")
    chart = {"period": pv.period, "unit": "kWh",
             "actual": [{"period_start": _iso(p.start), "value": _r(p.energy_kwh, 1)} for p in hist],
             "actual_label": lab if pv.kind != "SESSIONS" else (HISTORICAL_REPLAY if mode == "replay" else DERIVED_HISTORICAL),
             "forecast": [{"target": f.target.isoformat(), "horizon": f.horizon, "p50": _r(f.p50, 1), "p10": _r(f.p10, 1),
                           "p90": _r(f.p90, 1)} for f in fc_all],
             "forecast_label": FORECAST, "note": "Forecast horizons are separate target periods; the dashed line and band only link those points."}
    return {"as_of": _iso(t), "as_of_label": tlabel, "kpis": kpis, "summary": summary, "decision": dec, "chart": chart}


def _home_simulation(ws: str) -> dict[str, Any]:
    runs = SIM.list_runs(ws)
    dec = decision(ws, "simulation")
    if not runs:
        return {"kpis": [], "summary": ["No future simulation has been run yet. Start one in Activity › Future Simulation."],
                "decision": dec, "chart": None}
    run = SIM.get(ws, runs[0]["run_id"])
    s = run["summary"]
    kpis = [_kpi("energy", "Simulated energy", s.get("energy_kwh"), "kWh", f"Run #{run['run_id']} ({run['model']})", SIMULATED)]
    if "served" in s:
        kpis += [_kpi("sessions", "Simulated sessions served", s["served"], "sessions", "Simulated arrivals that found a free post", SIMULATED),
                 _kpi("not_served", "Arrivals not served", s["not_served"], "sessions", "All posts busy (no queueing model)", SIMULATED),
                 _kpi("peak", "Peak concurrent sessions", s["peak_concurrent"], "sessions", "Simulated", SIMULATED)]
    if s.get("scenario_revenue") is not None:
        kpis.append(_kpi("revenue", "Scenario revenue", s["scenario_revenue"], s.get("currency"), "Simulated sessions × scenario tariff",
                         FINANCIAL_SCENARIO))
    daily = s.get("daily") or [{"date": v["period_start"], "energy_kwh": v["energy_kwh"]} for v in s.get("values") or []]
    chart = {"period": s.get("period", "DAY"), "unit": "kWh", "actual": [], "actual_label": None,
             "simulated": [{"period_start": d["date"], "value": d["energy_kwh"]} for d in daily], "simulated_label": SIMULATED,
             "forecast": [], "note": "Simulated values only — no recorded data are shown in this mode."}
    return {"kpis": kpis, "summary": [f"Simulation #{run['run_id']} with seed {run['params'].get('seed')}: "
                                      f"{s.get('energy_kwh')} kWh of hypothetical charging.", *run["assumptions"][:2]],
            "decision": dec, "chart": chart, "simulation_run": run["run_id"]}


def _home_security(ws: str) -> dict[str, Any]:
    from app.security import demo
    try:
        runs = demo.list_runs(ws)
    except Exception:  # noqa: BLE001
        runs = []
    if not runs:
        return {"kpis": [], "summary": ["No Security Test Lab run yet. Open Security › Test & Research › Security Test Lab."],
                "decision": {"action": "MONITOR", "title": "Security tests do not change operational decisions.", "mode": "security_test",
                             "what": "", "why": "", "do": "", "evidence": [], "safeguards": "", "label": SECURITY_TEST}, "chart": None}
    r = runs[0]
    kpis = [_kpi("prevented", "Prevented", r.get("prevented"), "attacks", "Rejected and quarantined", SECURITY_TEST),
            _kpi("flagged", "Detected — advisory", r.get("flagged"), "attacks", "Flagged but accepted", SECURITY_TEST),
            _kpi("missed", "Missed", len(r.get("missed") or []), "attacks", "Accepted without detection", SECURITY_TEST),
            _kpi("false", "False alarms", r.get("false_alarms"), "values", "Legitimate values flagged", SECURITY_TEST)]
    return {"kpis": kpis, "summary": [f"Latest Security Test Lab run #{r['run_id']} ({r.get('lab')}): {r.get('prevented')} prevented, "
                                      f"{r.get('flagged')} advisory, {len(r.get('missed') or [])} missed.",
                                      "Test data are isolated; no historical record was modified."],
            "decision": {"action": "MONITOR", "title": "Security tests do not change operational decisions.", "mode": "security_test",
                         "what": "Controlled tests in an isolated TEST stream.", "why": "They demonstrate the protections and their limits.",
                         "do": "Review missed and advisory results in the Security Test Lab.", "evidence": [], "safeguards": "",
                         "label": SECURITY_TEST}, "chart": None}


# ============================================================================ v21.5 — edited tariff vs the imported reference
def tariff_compare_reference(ws: str, body: dict[str, Any]) -> dict[str, Any]:
    """Compare an edited (unsaved) tariff with the imported reference schedule and the active tariff: price by hour, the
    difference per hour, and revenue on the SAME sessions (completed virtual sessions of the last 7 virtual days; for the
    China workspaces also the recorded sessions of the last 30 recorded days). Demand is held fixed (no price response)."""
    from app.platform import operations as OPS
    cur = WORKSPACES[ws]["currency"]
    d = T.normalize(body.get("mode"), body.get("definition") or {}, cur, C.tou_reference(ws))
    draft = {"mode": (body.get("mode") or "").upper(), "currency": cur, "definition": d}
    ref = C.reference_info(ws)
    reference = ({"mode": "IMPORTED_TOU", "currency": "CNY", "definition": T.normalize("IMPORTED_TOU", {}, "CNY", C.tou_reference(ws))}
                 if ref else None)
    active = C.active_tariff(ws)
    st = OPS.state(ws, recent=1)
    clock = datetime.fromisoformat(st["clock"])
    day = clock.date()
    options = [("Edited", draft)] + ([("Imported reference", reference)] if reference else []) + \
              ([(f"Active v{active['version']}", active)] if active else [])
    hours = []
    for h in range(24):
        at = datetime.combine(day, datetime.min.time()) + timedelta(hours=h, minutes=30)
        row = {"hour": h}
        for name, t in options:
            row[name] = _r(T.price_at(t, at) + float(t["definition"].get("service_fee_per_kwh") or 0), 4)
        if reference:
            row["difference_vs_reference"] = _r(row["Edited"] - row["Imported reference"], 4)
        hours.append(row)
    gen = st["generation"]
    from sqlalchemy import and_ as _and
    from app.platform.models import PlatOpsSession
    rows = OPS._sessions(ws, gen, _and(PlatOpsSession.status == "COMPLETED", PlatOpsSession.completed_at > clock - timedelta(days=7)))
    revenue = []
    for name, t in options:
        v = sum(T.session_charge(t, r["start_at"], r["end_at"], r["energy_kwh"] or 0)[0] for r in rows)
        item = {"option": name, "virtual_7d_revenue": _r(v), "virtual_sessions": len(rows),
                "virtual_energy_kwh": _r(sum((r["energy_kwh"] or 0) for r in rows), 1)}
        pv = pv_for(ws)
        if pv.kind == "SESSIONS":
            m, _ = _window_sessions(pv, pv.last, 30)
            item["recorded_30d_revenue"] = _r(sum(T.session_charge(t, pv.start[i].astype(datetime), pv.end[i].astype(datetime),
                                                                   float(pv.energy[i]))[0] for i in np.where(m)[0]))
            item["recorded_30d_payments"] = _r(pv.payment[m].sum())
        revenue.append(item)
    return {"workspace": ws, "currency": cur, "currency_symbol": T.currency_symbol(cur), "virtual_date": day.isoformat(),
            "options": [n for n, _ in options], "hours": hours, "revenue": revenue,
            "draft_description": T.describe(draft), "reference_available": reference is not None,
            "note": ("Prices include any service fee. Revenue re-prices the same sessions under each option (demand held fixed); "
                     "recorded payments are shown for context only and are never changed."),
            "label": FINANCIAL_SCENARIO}

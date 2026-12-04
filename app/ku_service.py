"""KU workspace service layer (Main / SAN campuses, monthly semantics).

All visibility rules are enforced HERE, server side:
* REPLAY mode never returns measured months after the replay clock, and never
  returns a forecast vintage trained on months the clock has not revealed.
* SIMULATED_FUTURE mode returns synthetic observations labelled
  "Simulated observed"; they are stored apart from measured data and are never
  used for training (rolling reforecast is disabled in this mode).
* HISTORICAL mode shows all measured months and the latest vintage.
"""
from __future__ import annotations

import csv
import io
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app import ku_lab_store as store
from app.ku_inventory import charger_types, load_inventory
from app.ku_model_lab import config_hash, MAX_H, MIN_TRAIN_FOR_LAB, explain_change, explain_forecast, fixed_origin_view, forecast_run_id, run_model_lab
from app.ku_monthly import add_months, build_campus_series, hours_in_month, month_index, month_label
from app.ku_whatif import DEFAULT_ASSUMPTIONS, ASSUMPTION_LABELS, export_row, run_whatif
from app import ku_evidence as ev
from app import ku_scenarios as scen
from app.wording import by_n, n_of

PROJECT_ROOT = Path(__file__).resolve().parents[1]
INVENTORY_PATH = PROJECT_ROOT / "data" / "ku" / "ku_verified_inventory.json"
CAMPUSES = ["MAIN", "SAN"]
LABELS = {
    "HISTORICAL": "KU MONTHLY MEASURED",
    "REPLAY": "KU MONTHLY HISTORICAL REPLAY",
    "SIMULATED_FUTURE": "KU SIMULATED FUTURE",
    "FORECAST": "KU FORECAST",
    "INVENTORY": "KU INFRASTRUCTURE — VERIFIED INVENTORY",
    "SCENARIO": "SCENARIO INFRASTRUCTURE",
}
SERIES_LABELS = {"MEASURED": "Measured", "REPLAYED_ACTUAL": "Replayed actual", "SIMULATED_OBSERVED": "Simulated observed"}
FACILITIES_NOTES = {'MAIN': [], 'SAN': []}


class KUError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


@lru_cache(maxsize=1)
def inventory() -> dict[str, Any]:
    return load_inventory(INVENTORY_PATH)


def _campus(c: str) -> str:
    c = (c or "MAIN").upper()
    if c not in CAMPUSES:
        raise KUError(404, f"Unknown campus {c}; choose MAIN or SAN.")
    return c


def campus_series(db: Session, campus: str):
    return build_campus_series(store.monthly_rows(db, campus), campus)


def _norm_scope(scope: str | None) -> str:
    scope = (scope or "CAMPUS").strip()
    if scope.upper() == "CAMPUS":
        return "CAMPUS"
    kind, _, ident = scope.partition(":")
    if kind.upper() not in ("METER", "ASSET") or not ident:
        raise KUError(400, "scope must be CAMPUS, METER:<meter id> or ASSET:<asset id>")
    return f"{kind.upper()}:{ident}"


def scope_series(db: Session, campus: str, scope: str = "CAMPUS"):
    """Monthly series for a forecast scope. ASSET scopes resolve to their meter only when the
    meter is linked 1:1 to that asset (Main, by meter number); otherwise the energy is not measured
    per charger and a KUError(409) explains the INFERRED / ALLOCATED alternative."""
    scope = _norm_scope(scope)
    rows = store.monthly_rows(db, campus)
    if scope == "CAMPUS":
        return build_campus_series(rows, campus)
    kind, ident = scope.split(":", 1)
    label = None
    if kind == "ASSET":
        basis = ev.asset_energy_basis(inventory()["campuses"][campus], rows)
        if ident not in basis:
            raise KUError(404, f"Unknown asset {ident} for {campus}.")
        b = basis[ident]
        if b["basis"] != "METERED_1TO1":
            what = "INFERRED from comparable metered KU assets" if b["basis"] == "UNMETERED" else f"an ALLOCATED ESTIMATE of shared {by_n(len(b['meters']), 'meter', 'meters')} {', '.join(b['meters'])}"
            raise KUError(409, f"{ident} has no charger-level meter; its monthly energy is {what}. Open the asset detail (/api/v1/ku/asset) for the estimate.")
        meter = b["meters"][0]
        label = f"Charger {ident} energy (meter {meter}; 1 meter ↔ 1 listed asset, linked by meter number)"
    else:
        meter = ident
    mrows = [r for r in rows if r["scope_type"] == "METER" and r["scope_id"] == meter]
    if not mrows:
        raise KUError(404, f"Unknown meter {meter} for {campus}.")
    ser = build_campus_series(mrows, campus)
    ser.scope = f"METER:{meter}"
    ser.scope_label = label or f"Meter-level energy · {meter}"
    return ser


# ----------------------------------------------------------------------------- runs
def get_run(db: Session, campus: str, cutoff: str, kind: str, scope: str = "CAMPUS") -> dict[str, Any]:
    ser = scope_series(db, campus, scope)
    if cutoff not in ser.months:
        raise KUError(400, f"Cutoff {cutoff} is not a month of the {campus} {ser.scope} series.")
    k = ser.months.index(cutoff) + 1
    rid = forecast_run_id(ser.months[:k], ser.values[:k], campus=campus, scope=ser.scope, data_version=ser.data_version)
    stored = store.load_run(db, rid)
    if stored is not None:
        return stored
    run = run_model_lab(ser.months[:k], ser.values[:k], campus=campus, scope=ser.scope,
                        data_version=ser.data_version, vintage_kind=kind)
    store.save_run(db, run)
    return run


def _is_short_campus(ser) -> bool:
    """Campus series too short for the Model Lab but long enough for a short-history estimate (e.g. SAN)."""
    return bool(ser.available and ev.SHORT_MIN <= len(ser.months) < MIN_TRAIN_FOR_LAB)


def replay_cutoffs(db: Session, campus: str) -> list[str]:
    ser = campus_series(db, campus)
    if not ser.available:
        return []
    # Short-history campuses replay from the first month a short-history estimate is possible (≥ SHORT_MIN).
    min_train = ev.SHORT_MIN if _is_short_campus(ser) else MIN_TRAIN_FOR_LAB
    return [m for i, m in enumerate(ser.months) if i + 1 >= min_train and i + 1 < len(ser.months)]


def default_replay_cutoff(db: Session, campus: str) -> str | None:
    cuts = replay_cutoffs(db, campus)
    if not cuts:
        return None
    ser = campus_series(db, campus)
    target = add_months(ser.months[-1], -MAX_H)
    return target if target in cuts else cuts[0]


# ----------------------------------------------------------------------------- view model
def _short_run(db: Session, campus: str, ser) -> dict[str, Any]:
    analog = campus_series(db, "MAIN") if campus != "MAIN" else None
    return ev.short_history_forecast(ser.months, ser.values, campus=campus, scope=ser.scope, data_version=ser.data_version,
                                     analog_months=analog.months if analog else None, analog_values=analog.values if analog else None)


def _view(db: Session, campus: str, scope: str = "CAMPUS") -> dict[str, Any]:
    scope = _norm_scope(scope)
    ser = scope_series(db, campus, scope)
    st = store.state_dict(store.get_state(db, campus))
    campus_ok = scope == "CAMPUS" or (lambda c: c.available and len(c.months) >= MIN_TRAIN_FOR_LAB)(campus_series(db, campus))
    v: dict[str, Any] = {"state": st, "series": ser, "scope": scope,
                         "available": ser.available and len(ser.months) >= MIN_TRAIN_FOR_LAB and campus_ok,
                         "reason": None, "history": [], "observed_after": [], "run": None, "prev_run": None,
                         "visible_through": None, "short_history": False}
    if not ser.months:
        v["reason"] = f"Demand forecast unavailable: no historical monthly energy series has been imported for {campus}."
        return v
    if not ser.available:
        v["reason"] = f"Demand forecast unavailable: {ser.reason}"
    elif len(ser.months) < MIN_TRAIN_FOR_LAB:
        v["reason"] = (f"Demand forecast unavailable: {len(ser.months)} complete monthly observations "
                       f"({month_label(ser.months[0])}–{month_label(ser.months[-1])}, {ser.scope_label.lower()}); "
                       f"the Model Lab needs at least {MIN_TRAIN_FOR_LAB} contiguous months.")
    mode = st["mode"] if v["available"] else "HISTORICAL"
    camp = campus_series(db, campus)
    if (not v["available"] and _is_short_campus(camp) and st["mode"] == "REPLAY" and st["cutoff"]
            and st["cutoff"] in camp.months):
        # SHORT-HISTORY REPLAY: the short-history estimate is frozen at the cutoff (or re-estimated each revealed
        # month in rolling mode) using only months ≤ the replay clock; later months are revealed one by one.
        c, r = st["cutoff"], st["revealed_count"]
        vis = add_months(c, r)
        v["short_history"] = True
        v["short_replay"] = True
        v["visible_through"] = vis
        train_to = vis if st["forecast_mode"] == "ROLLING" else c
        v["history"] = [{"month": m, "kwh": x, "kind": "MEASURED"} for m, x in zip(ser.months, ser.values) if month_index(m) <= month_index(c)]
        v["observed_after"] = [{"month": m, "kwh": x, "kind": "REPLAYED_ACTUAL"} for m, x in zip(ser.months, ser.values)
                               if month_index(c) < month_index(m) <= month_index(vis)]

        def _trunc(through):
            keep = [(m, x) for m, x in zip(ser.months, ser.values) if month_index(m) <= month_index(through)]
            ms, xs = [m for m, _ in keep], [x for _, x in keep]
            analog = campus_series(db, "MAIN") if campus != "MAIN" else None
            return ev.short_history_forecast(ms, xs, campus=campus, scope=ser.scope, data_version=ser.data_version,
                                             analog_months=analog.months if analog else None,
                                             analog_values=analog.values if analog else None)

        v["run"] = _trunc(train_to)
        if st["forecast_mode"] == "ROLLING" and r >= 1:
            v["prev_run"] = _trunc(add_months(vis, -1))
        v["available"] = v["run"]["status"] == "OK"
        v["reason"] = (None if v["available"] else
                       f"Short-history source at the replay cutoff: {v['run'].get('reason') or 'ABSTAINED'}.")
        v["mode"] = "REPLAY"
        return v
    if not v["available"] and ser.available and ev.SHORT_MIN <= len(ser.months) < MIN_TRAIN_FOR_LAB:
        # best available evidence: a clearly labelled short-history estimate instead of a dead end
        v["short_history"] = True
        v["visible_through"] = ser.months[-1]
        v["history"] = [{"month": m, "kwh": x, "kind": "MEASURED"} for m, x in zip(ser.months, ser.values)]
        v["run"] = _short_run(db, campus, ser)
        v["available"] = v["run"]["status"] == "OK"
        v["reason"] = (None if v["available"] else
                       f"Short-history source ABSTAINED: {v['run'].get('reason')}. A SCENARIO range of recent observed months is shown instead.")
        v["mode"] = "HISTORICAL"
        return v
    if mode == "REPLAY" and st["cutoff"]:
        c, r = st["cutoff"], st["revealed_count"]
        vis = add_months(c, r)
        v["visible_through"] = vis
        v["history"] = [{"month": m, "kwh": x, "kind": "MEASURED"} for m, x in zip(ser.months, ser.values) if month_index(m) <= month_index(c)]
        v["observed_after"] = [{"month": m, "kwh": x, "kind": "REPLAYED_ACTUAL"} for m, x in zip(ser.months, ser.values)
                               if month_index(c) < month_index(m) <= month_index(vis)]
        if st["forecast_mode"] == "ROLLING":
            v["run"] = get_run(db, campus, vis, "ROLLING_REFORECAST", scope)
            if r >= 1:
                v["prev_run"] = get_run(db, campus, add_months(vis, -1), "ROLLING_REFORECAST", scope)
        else:
            v["run"] = get_run(db, campus, c, "FIXED_ORIGIN", scope)
    else:
        v["visible_through"] = ser.months[-1]
        v["history"] = [{"month": m, "kwh": x, "kind": "MEASURED"} for m, x in zip(ser.months, ser.values)]
        if v["available"]:
            v["run"] = get_run(db, campus, campus_series(db, campus).months[-1] if scope != "CAMPUS" and campus_series(db, campus).months[-1] in ser.months else ser.months[-1], "LATEST", scope)
            if mode == "SIMULATED_FUTURE" and scope == "CAMPUS":
                sims = store.simulated_observations(db, campus, v["run"], st["sim_seed"], st["revealed_count"])
                v["observed_after"] = [{"month": s["month"], "kwh": s["kwh"], "kind": "SIMULATED_OBSERVED"} for s in sims]
    v["mode"] = mode
    return v


def _source_label(mode: str) -> str:
    return LABELS.get(mode, LABELS["HISTORICAL"])


def context(db: Session) -> dict[str, Any]:
    inv = inventory()
    out = []
    for c in CAMPUSES:
        ci = inv["campuses"][c]
        ser = campus_series(db, c)
        st = store.state_dict(store.get_state(db, c))
        avail = ser.available and len(ser.months) >= MIN_TRAIN_FOR_LAB
        short = (not avail) and ser.available and len(ser.months) >= ev.SHORT_MIN
        kind = "MODEL_LAB" if avail else ("SHORT_HISTORY" if short else "UNAVAILABLE")
        short_replay = short and bool(replay_cutoffs(db, c))
        out.append({
            "campus": c, "campus_name": ci["campus_name"],
            "inventory": {"source_label": LABELS["INVENTORY"], "evidence": "VERIFIED", **ci["summary"]},
            "data": {"name": "Monthly EV Energy", "months": len(ser.months),
                     "first_month": ser.months[0] if ser.months else None, "last_month": ser.months[-1] if ser.months else None,
                     "scope_label": ser.scope_label, "meters": ser.meters, "sources": ser.sources},
            "forecast_available": avail or short, "forecast_kind": kind,
            "forecast_unavailable_reason": None if avail else (
                (f"The Model Lab needs {MIN_TRAIN_FOR_LAB} contiguous months; {len(ser.months)} complete months are available, so a "
                 "SHORT-HISTORY ESTIMATE (LOCAL vs TRANSFER vs ABSTAIN) is shown instead — labelled ESTIMATED, evidence LOW.") if short
                else _view(db, c)["reason"]),
            "modes_available": (["HISTORICAL", "REPLAY", "SIMULATED_FUTURE"] if avail
                                else (["HISTORICAL", "REPLAY"] if short_replay else ["HISTORICAL"])),
            "state": st, "source_label": _source_label(st["mode"] if (avail or (short_replay and st["mode"] == "REPLAY")) else "HISTORICAL"),
        })
    return {"tenant": "KU", "organization_name": "Khalifa University", "semantics": "MONTHLY",
            "horizons": [{"months": 1, "label": "Next month"}, {"months": 3, "label": "+3 months"},
                         {"months": 6, "label": "+6 months"}, {"months": 12, "label": "+12 months"}],
            "campuses": out, "labels": LABELS,
            "live_note": "KU has monthly facilities meter data only — no real-time charger telemetry. Live shows KU Monthly Monitoring."}


def forecast_view(db: Session, campus: str, scope: str = "CAMPUS") -> dict[str, Any]:
    campus = _campus(campus)
    v = _view(db, campus, scope)
    st, ser, run = v["state"], v["series"], v["run"]
    mode = v.get("mode", "HISTORICAL")
    res: dict[str, Any] = {
        "campus": campus, "campus_name": inventory()["campuses"][campus]["campus_name"], "mode": mode,
        "forecast_mode": "FIXED_ORIGIN" if mode == "SIMULATED_FUTURE" else st["forecast_mode"],
        "source_label": _source_label(mode), "forecast_label": LABELS["FORECAST"], "unit": "kWh", "x_unit": "month",
        "scope_label": ser.scope_label, "available": v["available"], "reason": v["reason"],
        "scope": v["scope"], "short_history": v["short_history"], "evidence": "ESTIMATED",
        "history_evidence": "VERIFIED", "method_class": "MODEL LAB FORECAST", "forecast_source": None, "source_reasons": [],
        "scenario_fallback": None, "evidence_quality": None,
        "scope_note": ("Simulated future months apply to the campus scope only." if mode == "SIMULATED_FUTURE" and v["scope"] != "CAMPUS" else None),
        "history": [{**h, "label": SERIES_LABELS[h["kind"]]} for h in v["history"]],
        "observed_after": [{**o, "label": SERIES_LABELS[o["kind"]]} for o in v["observed_after"]],
        "observed_after_label": (SERIES_LABELS["SIMULATED_OBSERVED"] if mode == "SIMULATED_FUTURE" else SERIES_LABELS["REPLAYED_ACTUAL"]),
        "forecast": [], "previous_forecast": None, "pairs": [], "metrics": None, "run": None,
        "replay": None,
        # Metadata about months the replay clock has not revealed is withheld too.
        "excluded_months": [e for e in ser.excluded_months if not v["visible_through"] or month_index(e["month"]) <= month_index(v["visible_through"])],
        "month_flags": {m: f for m, f in ser.month_flags.items() if not v["visible_through"] or month_index(m) <= month_index(v["visible_through"])},
    }
    if run is not None and run.get("vintage_kind") == "SHORT_HISTORY":
        res["method_class"] = run.get("method_class")
        res["forecast_source"] = run.get("forecast_source")
        res["source_reasons"] = run.get("source_reasons", [])
        res["scenario_fallback"] = run.get("scenario_fallback")
    if v.get("short_replay"):
        n_after = len([m for m in ser.months if month_index(m) > month_index(st["cutoff"])])
        res["replay_note"] = (f"SHORT-HISTORY REPLAY · ILLUSTRATION ONLY: the estimate is trained on "
                              f"{len([m for m in ser.months if month_index(m) <= month_index(st['cutoff'])])} months and checked against only "
                              f"{n_of(n_after, 'later month')}. Too few test months to prove accuracy; evidence stays LOW.")
    if run is None or run.get("status") != "OK":
        if run is not None:
            res["reason"] = res["reason"] or run.get("reason")
            res["available"] = False
        return res
    res["forecast"] = run["forecast"]
    res["run"] = run_summary(run)
    res["evidence_quality"] = ev.quality_forecast(run, len(ser.months), len(ser.gaps) + len(ser.excluded_months),
                                                   fully_metered=_scope_fully_metered(campus, v["scope"], ser), short_history=v["short_history"])
    if v["prev_run"] is not None and v["prev_run"].get("status") == "OK":
        res["previous_forecast"] = {"vintage": v["prev_run"]["forecast_vintage"], "forecast_run_id": v["prev_run"]["forecast_run_id"],
                                    "model": v["prev_run"]["selected"]["name"], "rows": v["prev_run"]["forecast"]}
    obs = {o["month"]: o["kwh"] for o in v["observed_after"]}
    pairs = []
    for f in run["forecast"]:
        if f["target_month"] in obs:
            a = obs[f["target_month"]]
            e = a - f["p50_kwh"]
            pairs.append({"target_month": f["target_month"], "forecast_p50_kwh": f["p50_kwh"], "observed_kwh": a,
                          "error_kwh": round(e, 3), "abs_error_kwh": round(abs(e), 3), "horizon_months": f["horizon_months"],
                          "inside_interval": (f["interval_lo_kwh"] <= a <= f["interval_hi_kwh"]) if f["interval_lo_kwh"] is not None else None})
    res["pairs"] = pairs
    if mode == "REPLAY" and st["forecast_mode"] == "FIXED_ORIGIN":
        fv = fixed_origin_view(ser.months, ser.values, run, st["revealed_count"])
        res["metrics"] = fv["metrics"]
    elif len(pairs) >= 6:
        import numpy as np
        e = np.array([p["error_kwh"] for p in pairs])
        res["metrics"] = {"n_pairs": len(pairs), "mae": round(float(np.mean(np.abs(e))), 3), "rmse": round(float(np.sqrt(np.mean(e ** 2))), 3), "shown": True}
    else:
        res["metrics"] = {"n_pairs": len(pairs), "shown": False, "note": f"Aggregate metrics shown from 6 matched months (currently {len(pairs)})."}
    if mode in ("REPLAY", "SIMULATED_FUTURE"):
        if mode == "REPLAY":
            after = [m for m in ser.months if month_index(m) > month_index(st["cutoff"])]
            max_reveal = min(len(after), MAX_H)
        else:
            max_reveal = MAX_H
        res["replay"] = {"cutoff": st["cutoff"] if mode == "REPLAY" else run["cutoff"], "revealed_count": st["revealed_count"],
                         "max_reveal": max_reveal, "visible_through": v["visible_through"],
                         "clock_label": f"{'Replay' if mode == 'REPLAY' else 'Simulated'} clock: {month_label(add_months(st['cutoff'] if mode == 'REPLAY' else run['cutoff'], st['revealed_count']))}",
                         "next_month": add_months(st["cutoff"] if mode == "REPLAY" else run["cutoff"], st["revealed_count"] + 1) if st["revealed_count"] < max_reveal else None,
                         "hidden_months_remaining": max_reveal - st["revealed_count"],
                         "can_step_forward": st["revealed_count"] < max_reveal, "can_step_back": st["revealed_count"] > 0,
                         "boundary_month": run["cutoff"]}
    return res


def _scope_fully_metered(campus: str, scope: str, ser) -> bool:
    if scope.startswith("ASSET:"):
        return True
    inv = inventory()["campuses"][campus]
    if scope.startswith("METER:"):
        return len(ser.covered_asset_ids) == 1
    return len(set(ser.covered_asset_ids)) == len(inv["assets"])


def run_summary(run: dict[str, Any]) -> dict[str, Any]:
    sel = run["selected"]
    return {"method_class": run.get("method_class", "MODEL LAB FORECAST"), "forecast_source": run.get("forecast_source"), "scope": run.get("scope"),"forecast_run_id": run["forecast_run_id"], "forecast_vintage": run["forecast_vintage"], "vintage_kind": run["vintage_kind"],
            "training_start": run["training_start"], "training_end": run["training_end"], "n_training_months": run["n_training_months"],
            "selected_key": sel["key"], "selected_name": sel["name"], "family": sel["family"], "explanation_method": sel["explanation_method"],
            "why_selected": sel["why_selected"]["summary"], "validation": sel["validation"], "hybrid_won": run["hybrid"]["won"],
            "candidates_evaluated": run["candidates_evaluated"], "interval_method": run["interval_method"], "created_at": run["created_at"]}


def _allowed_vintage(db: Session, campus: str, vintage: str | None, scope: str = "CAMPUS") -> dict[str, Any]:
    v = _view(db, campus, scope)
    if v["run"] is None or v["run"].get("status") != "OK":
        raise KUError(409, v["reason"] or "No forecast run available.")
    if vintage is None or v["short_history"]:
        return v["run"]
    vis = v["visible_through"]
    if vis and month_index(vintage) > month_index(vis):
        raise KUError(403, f"Vintage {vintage} is after the visible replay clock ({vis}); it would reveal hidden months.")
    return get_run(db, campus, vintage, "ROLLING_REFORECAST" if v["state"]["mode"] == "REPLAY" else "LATEST", scope)


def model_lab(db: Session, campus: str, vintage: str | None = None, scope: str = "CAMPUS") -> dict[str, Any]:
    run = _allowed_vintage(db, _campus(campus), vintage, scope)
    keep = ("forecast_run_id", "forecast_vintage", "vintage_kind", "campus", "scope", "training_start", "training_end", "n_training_months",
            "data_source_version", "config_hash", "lab_version", "created_at", "selection_objective", "interval_method", "validation_design",
            "candidates_considered", "candidates_evaluated", "candidates_skipped", "candidates_failed", "leaderboard", "selected", "hybrid", "shap", "status",
            "method_class", "forecast_source", "source_reasons")
    out = {k: run.get(k) for k in keep}
    out["method_class"] = out.get("method_class") or "MODEL LAB FORECAST"
    return out


def compare(db: Session, campus: str, models: list[str], vintage: str | None = None, scope: str = "CAMPUS") -> dict[str, Any]:
    run = _allowed_vintage(db, _campus(campus), vintage, scope)
    models = [m for m in models if m and m != run["selected"]["key"]][:2]
    series = [{"key": run["selected"]["key"], "name": run["selected"]["name"], "selected": True, "rows": run["forecast"]}]
    names = {r["key"]: r["name"] for r in run["leaderboard"]}
    for m in models:
        if m not in run["alternatives"]:
            raise KUError(404, f"Model {m} has no final forecast in vintage {run['forecast_vintage']} (skipped, failed or ineligible).")
        series.append({"key": m, "name": names.get(m, m), "selected": False, "rows": run["alternatives"][m]})
    return {"forecast_run_id": run["forecast_run_id"], "vintage": run["forecast_vintage"], "series": series,
            "available_models": [{"key": r["key"], "name": r["name"], "rank": r.get("rank")} for r in run["leaderboard"] if r["key"] in run["alternatives"] or r["key"] == run["selected"]["key"]],
            "max_overlay": 3}


def explain(db: Session, campus: str, target_month: str, model: str | None = None, vintage: str | None = None, scope: str = "CAMPUS") -> dict[str, Any]:
    run = _allowed_vintage(db, _campus(campus), vintage, scope)
    out = explain_forecast(run, target_month, model)
    out["forecast_run_id"] = run["forecast_run_id"]
    out["forecast_vintage"] = run["forecast_vintage"]
    out["why_selected"] = run["selected"]["why_selected"]
    out["params_display"] = params_display(out.get("params"))
    out["explanation_type"] = "MODEL EXPLANATION (why demand is forecast at this value)"
    return out


def vintages(db: Session, campus: str, scope: str = "CAMPUS") -> dict[str, Any]:
    campus = _campus(campus)
    v = _view(db, campus, scope)
    vis = v["visible_through"]
    rows = [r for r in store.list_runs(db, campus, config_hash(), v["series"].scope) if r["status"] == "OK" and vis and month_index(r["forecast_vintage"]) <= month_index(vis)]
    return {"campus": campus, "visible_through": vis, "vintages": rows}


def forecast_change(db: Session, campus: str, target_month: str, from_vintage: str | None = None, to_vintage: str | None = None,
                    scope: str = "CAMPUS") -> dict[str, Any]:
    campus = _campus(campus)
    v = _view(db, campus, scope)
    if v["short_history"]:
        return {"available": False, "reason": "Forecast-change comparison needs stored Model Lab vintages; this scope uses a short-history estimate."}
    cur = _allowed_vintage(db, campus, to_vintage, scope) if to_vintage else v["run"]
    if cur is None or cur.get("status") != "OK":
        return {"available": False, "reason": v["reason"] or "No forecast run."}
    prev_cut = from_vintage or add_months(cur["cutoff"], -1)
    try:
        prev = _allowed_vintage(db, campus, prev_cut, scope)
    except KUError as exc:
        return {"available": False, "reason": exc.detail}
    ser = v["series"]
    revealed = {m: x for m, x in zip(ser.months, ser.values) if month_index(m) <= month_index(cur["cutoff"])}
    return explain_change(prev, cur, target_month, revealed)


def replay_control(db: Session, campus: str, action: str, cutoff: str | None = None, mode: str | None = None,
                   forecast_mode: str | None = None) -> dict[str, Any]:
    campus = _campus(campus)
    st = store.get_state(db, campus)
    ser = campus_series(db, campus)
    short = _is_short_campus(ser)
    if action != "reset" and not (ser.available and len(ser.months) >= MIN_TRAIN_FOR_LAB) and not short:
        raise KUError(409, _view(db, campus)["reason"] or "Forecasting unavailable.")
    if short and action == "set_mode" and mode == "SIMULATED_FUTURE":
        raise KUError(409, "KU SIMULATED FUTURE needs a Model Lab run (≥30 months). This campus has a short-history estimate only; "
                           "use Historical or Short-history Replay.")
    if action == "set_mode":
        if mode not in ("HISTORICAL", "REPLAY", "SIMULATED_FUTURE"):
            raise KUError(400, "mode must be HISTORICAL, REPLAY or SIMULATED_FUTURE")
        st.mode, st.revealed_count = mode, 0
        if mode == "REPLAY":
            st.cutoff = st.cutoff or default_replay_cutoff(db, campus)
        if mode == "SIMULATED_FUTURE":
            st.forecast_mode = "FIXED_ORIGIN"
    elif action == "set_cutoff":
        if cutoff not in replay_cutoffs(db, campus):
            need = ev.SHORT_MIN if short else MIN_TRAIN_FOR_LAB
            raise KUError(400, f"Cutoff must be one of the months with ≥{need} training months and ≥1 later month.")
        st.mode, st.cutoff, st.revealed_count = "REPLAY", cutoff, 0
    elif action == "set_forecast_mode":
        if forecast_mode not in ("FIXED_ORIGIN", "ROLLING"):
            raise KUError(400, "forecast_mode must be FIXED_ORIGIN or ROLLING")
        if st.mode == "SIMULATED_FUTURE" and forecast_mode == "ROLLING":
            raise KUError(400, "Rolling reforecast is disabled in KU SIMULATED FUTURE mode: synthetic observations are never used for training.")
        st.forecast_mode = forecast_mode
    elif action in ("step", "next"):
        if st.mode == "REPLAY":
            after = [m for m in ser.months if month_index(m) > month_index(st.cutoff)]
            if st.revealed_count < min(len(after), MAX_H):
                st.revealed_count += 1
        elif st.mode == "SIMULATED_FUTURE":
            if st.revealed_count < MAX_H:
                st.revealed_count += 1
        else:
            raise KUError(400, "Switch to Replay or Simulated future mode before stepping.")
    elif action == "back":
        st.revealed_count = max(0, st.revealed_count - 1)
    elif action == "reset":
        st.mode, st.forecast_mode, st.revealed_count = "HISTORICAL", "FIXED_ORIGIN", 0
    else:
        raise KUError(400, "action must be set_mode | set_cutoff | set_forecast_mode | step | back | reset")
    store.utcnow()
    st.updated_at = store.utcnow()
    db.commit()
    return {"state": store.state_dict(st), "replay_cutoffs": replay_cutoffs(db, campus)}


# ----------------------------------------------------------------------------- what-if / decision
def _scenario_inputs(db: Session, campus: str):
    v = _view(db, campus)
    ser = v["series"]
    vis = v["visible_through"]
    months = [m for m in ser.months if vis and month_index(m) <= month_index(vis)]
    values = [x for m, x in zip(ser.months, ser.values) if vis and month_index(m) <= month_index(vis)]
    return v, ser, months, values


def whatif(db: Session, campus: str, body: dict[str, Any]) -> dict[str, Any]:
    campus = _campus(campus)
    v, ser, months, values = _scenario_inputs(db, campus)
    run = v["run"]
    target = body.get("target_month") or (run["forecast"][0]["target_month"] if run and run.get("status") == "OK" else None)
    if run and run.get("status") == "OK" and target not in [r["target_month"] for r in run["forecast"]]:
        raise KUError(400, f"target_month must be within the current vintage horizon ({run['forecast'][0]['target_month']}–{run['forecast'][-1]['target_month']}).")
    demand_scope = body.get("demand_scope") or "METERED"
    if demand_scope not in ("METERED", "FULL_CAMPUS_ESTIMATED"):
        raise KUError(400, "demand_scope must be METERED or FULL_CAMPUS_ESTIMATED")
    covered, extra = ser.covered_asset_ids, None
    if demand_scope == "FULL_CAMPUS_ESTIMATED":
        if not (run and run.get("status") == "OK"):
            raise KUError(409, "Full-campus What-If needs a forecast for the metered demand first.")
        e = _unmetered_estimates(db, campus, target, v["visible_through"])
        extra = {"low": e["low_kwh"], "expected": e["expected_kwh"], "high": e["high_kwh"]}
        covered = [a["asset_id"] for a in inventory()["campuses"][campus]["assets"]]
    try:
        res = run_whatif(campus_inventory=inventory()["campuses"][campus], series_months=months, series_values=values,
                         covered_asset_ids=covered, run=run if (run and run.get("status") == "OK") else {"status": "UNAVAILABLE", "reason": v["reason"]},
                         target_month=target, changes=body.get("changes") or [], assumptions=body.get("assumptions") or {},
                         name=body.get("name"), facilities_notes=FACILITIES_NOTES.get(campus, []),
                         demand_scope=demand_scope, extra_demand=extra)
    except ValueError as exc:
        raise KUError(400, str(exc)) from exc
    res["mode"] = v.get("mode", "HISTORICAL")
    if body.get("save"):
        store.save_scenario(db, res)
        res["saved"] = True
    return res


def whatif_options(db: Session, campus: str) -> dict[str, Any]:
    campus = _campus(campus)
    v, ser, *_ = _scenario_inputs(db, campus)
    ci = inventory()["campuses"][campus]
    covered = set(ser.covered_asset_ids)
    return {"campus": campus, "charger_types": charger_types(ci),
            "assets_in_scope": [{"asset_id": a["asset_id"], "make": a["make"], "listed_kw": a["listed_kw"], "location": a["location"]} for a in ci["assets"] if a["asset_id"] in covered],
            "default_assumptions": [{"key": k, "label": ASSUMPTION_LABELS[k], "value": val} for k, val in DEFAULT_ASSUMPTIONS.items()],
            "target_months": [r["target_month"] for r in (v["run"] or {}).get("forecast", [])] if v["run"] and v["run"].get("status") == "OK" else [],
            "available": bool(v["run"] and v["run"].get("status") == "OK"), "reason": v["reason"]}


def decision(db: Session, campus: str, target_month: str | None = None) -> dict[str, Any]:
    res = whatif(db, campus, {"target_month": target_month, "changes": [], "assumptions": {}, "name": "Baseline (no changes)"})
    expl = (res["decision"] or {}).get("current_explanation")
    return {"campus": res["campus"], "action": res["decision"]["current"], "evidence_class": res["evidence_class"],
            "explanation": expl, "reason": res["decision"].get("reason"), "limitation": res["limitation"],
            "forecast_source": res["forecast_source"], "current": res["current"], "assumptions": res["assumptions"], "scenario_id": res["scenario_id"]}


def scenarios(db: Session, campus: str) -> list[dict[str, Any]]:
    return store.list_scenarios(db, _campus(campus))


def compare_scenarios(db: Session, campus: str, ids: list[str]) -> dict[str, Any]:
    allx = {s["scenario_id"]: s for s in scenarios(db, campus)}
    missing = [i for i in ids if i not in allx]
    if missing:
        raise KUError(404, f"Unknown scenario ids: {missing}")
    rows = []
    for i in ids:
        s = allx[i]
        rows.append({"scenario_id": i, "name": s["name"], "status": s.get("status"),
                     "assets": (s.get("comparison") or {}).get("asset_count", [None, None])[1],
                     "listed_kw": (s.get("comparison") or {}).get("listed_kw_total", [None, None])[1],
                     "cvar_shortfall_kwh": (s.get("scenario") or {}).get("cvar_shortfall_kwh"),
                     "expected_shortfall_kwh": (s.get("scenario") or {}).get("expected_shortfall_kwh"),
                     "utilization_proxy_p50": (s.get("scenario") or {}).get("utilization_proxy_p50"),
                     "added_capital_aed": (s.get("cost") or {}).get("added_capital_aed"), "cost_evidence": (s.get("cost") or {}).get("evidence"),
                     "decision": (s.get("decision") or {}).get("impact"), "growth_pct": next(a["value"] for a in s["assumptions"] if a["key"] == "growth_pct"),
                     "cvar_alpha": next(a["value"] for a in s["assumptions"] if a["key"] == "cvar_alpha"),
                     "forecast_run_id": (s.get("forecast_source") or {}).get("forecast_run_id"), "evidence_class": s["evidence_class"]})
    return {"campus": campus, "scenarios": rows}


# ----------------------------------------------------------------------------- exports
def _csv(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return ""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if v is None else v) for k, v in r.items()})
    return buf.getvalue()


def export_model_selection(db: Session, campus: str) -> str:
    campus = _campus(campus)
    vis = _view(db, campus)["visible_through"]
    rows = []
    for meta in store.list_runs(db, campus, config_hash()):
        if vis and month_index(meta["forecast_vintage"]) > month_index(vis):
            continue
        run = store.load_run(db, meta["forecast_run_id"])
        if not run or run.get("status") != "OK":
            continue
        weights = {w["key"]: w["weight"] for w in run["hybrid"]["final_weights"]}
        for r in run["leaderboard"]:
            v = r.get("validation") or {}
            rows.append({"forecast_run_id": run["forecast_run_id"], "forecast_vintage": run["forecast_vintage"], "vintage_kind": run["vintage_kind"],
                         "campus": campus, "scope": run.get("scope"), "training_start": run["training_start"], "training_end": run["training_end"],
                         "candidate_key": r["key"], "candidate_model": r["name"], "family": r["family"], "status": r["status"],
                         "eligible": r.get("eligible"), "validation_mae": v.get("mae"), "validation_rmse": v.get("rmse"),
                         "validation_smape": v.get("smape"), "interval_coverage": v.get("interval_coverage"),
                         "interval_mean_width": v.get("interval_mean_width"), "n_pairs": v.get("n_pairs"), "rank": r.get("rank"),
                         "selected": r.get("selected"), "selection_reason": run["selected"]["why_selected"]["summary"] if r.get("selected") else (r.get("reason") or ""),
                         "hybrid_weight": weights.get(r["key"]), "validation_method": run["validation_design"]["method"],
                         "lab_version": run["lab_version"], "config_hash": run["config_hash"], "data_source_version": run["data_source_version"]})
    return _csv(rows)


def export_whatif(db: Session, campus: str) -> str:
    return _csv([export_row(s) for s in scenarios(db, campus)])


def export_forecast_run(db: Session, campus: str, run_id: str) -> dict[str, Any]:
    run = store.load_run(db, run_id)
    if run is None or run["campus"] != _campus(campus):
        raise KUError(404, "Unknown forecast run.")
    vis = _view(db, run["campus"])["visible_through"]
    if vis and run["forecast_vintage"] and month_index(run["forecast_vintage"]) > month_index(vis):
        raise KUError(403, "This vintage is after the visible replay clock.")
    prov = {k: run.get(k) for k in ("forecast_run_id", "forecast_vintage", "vintage_kind", "campus", "scope", "training_start", "training_end",
                                     "cutoff", "n_training_months", "data_source_version", "training_data_sha", "lab_version", "config_hash",
                                     "created_at", "selection_objective", "interval_method", "validation_design")}
    prov["model_candidates"] = [{"key": r["key"], "name": r["name"], "status": r["status"], "rank": r.get("rank"), "validation": r.get("validation"),
                                 "reason": r.get("reason")} for r in run["leaderboard"]]
    prov["selected_model"] = run["selected"]
    prov["model_parameters"] = run["model_params"].get(run["selected"]["key"])
    prov["ensemble_weights"] = run["hybrid"]["final_weights"]
    prov["targets"] = [{k: f[k] for k in ("target_month", "horizon_months", "p50_kwh", "interval_lo_kwh", "interval_hi_kwh", "interval_level")} for f in run["forecast"]]
    return prov


# ----------------------------------------------------------------------------- alerts
def alerts(db: Session) -> dict[str, Any]:
    """KU data-quality / forecasting / planning notices derived from stored evidence (no telemetry implied)."""
    from datetime import datetime, timezone

    out: dict[str, dict[str, Any]] = {}

    def add(key, category, severity, title, detail, dataset, status="OPEN"):
        out.setdefault(key, {"key": key, "category": category, "severity": severity, "title": title, "detail": detail,
                             "dataset": dataset, "timestamp": None, "status": status})

    runs = store.import_runs(db)
    if not runs:
        add("ku:import:none", "System", "HIGH", "No KU monthly import",
            "Run scripts/init_ku_lab.py (EVision.command does this automatically) to import the KU facilities monthly data.", "KU")
    for r in runs:
        if r["rows_rejected"]:
            add(f"ku:import:{r['import_run_id']}:rejected", "Data quality", "MEDIUM", f"{n_of(r['rows_rejected'], 'monthly row')} rejected",
                "A re-import tried to change existing monthly evidence; existing values were kept (never overwritten).", "KU")
    inv = inventory()
    for campus in CAMPUSES:
        ser = campus_series(db, campus)
        name = inv["campuses"][campus]["campus_name"]
        if ser.months and len(ser.months) < MIN_TRAIN_FOR_LAB:
            add(f"ku:{campus}:short", "Forecasting", "MEDIUM", f"{name}: demand forecast unavailable",
                f"{len(ser.months)} complete months imported; the Model Lab needs {MIN_TRAIN_FOR_LAB}.", campus)
        if not ser.months:
            add(f"ku:{campus}:nodata", "Forecasting", "MEDIUM", f"{name}: no monthly energy series", "No historical monthly energy series has been imported.", campus)
        for ex in ser.excluded_months:
            add(f"ku:{campus}:excluded:{ex['month']}", "Data quality", "LOW", f"{name}: {month_label(ex['month'])} excluded",
                f"{ex['reason'].replace('_', ' ').lower()}; flags: {', '.join(ex['flags']) or 'none'}. Not imputed.", campus)
        corr = sorted({m for m, fl in ser.month_flags.items() if any(f.startswith("METER_CORRECTION") for f in fl)})
        if corr:
            add(f"ku:{campus}:corrections", "Data quality", "LOW", f"{name}: meter correction {by_n(len(corr), 'value', 'values')} kept as recorded",
                f"Negative monthly {by_n(len(corr), 'value', 'values')} recorded by facilities in {', '.join(month_label(m) for m in corr)}.", campus)
        summ = inv["campuses"][campus]["summary"]
        if campus == "MAIN" and summ["unmetered_assets"]:
            add("ku:MAIN:unmetered", "Data quality", "MEDIUM", f"{name}: {summ['unmetered_assets']} listed assets have no meter",
                "Their energy is not in the monthly series, so demand is a metered SUBSET of campus EV demand.", campus)
        for a in inv["campuses"][campus]["assets"]:
            for n in a.get("data_quality_notes", []):
                if "EV DC" in n:
                    add(f"ku:{a['asset_id']}:spec", "Data quality", "LOW", f"{a['asset_id']}: description vs specification", n, campus)
        add(f"ku:{campus}:electrical", "Planning", "LOW", f"{name}: electrical limit UNKNOWN",
            "Feeder/transformer limits are not in the facilities sources; What-If results do not check them.", campus)
    order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    return {"generated_at": datetime.now(timezone.utc).isoformat(),
            "alerts": sorted(out.values(), key=lambda a: (order.get(a["severity"], 9), a["category"], a["key"])),
            "categories": ["Critical", "Data quality", "Security", "Forecasting", "Planning", "System"]}


def params_display(params: dict[str, Any] | None) -> list[dict[str, str]]:
    rows = []
    for k, v in (params or {}).items():
        if v is None:
            continue
        if isinstance(v, dict):
            v = ", ".join(f"{a}: {b:,.1f}" if isinstance(b, (int, float)) else f"{a}: {b}" for a, b in v.items())
        elif isinstance(v, list):
            v = ", ".join(f"{x:.3g}" if isinstance(x, (int, float)) else str(x) for x in v)
        elif isinstance(v, float):
            v = f"{v:.4g}"
        rows.append({"name": str(k), "value": str(v)})
    return rows


def vintage_trace(db: Session, campus: str, target_month: str, scope: str = "CAMPUS") -> dict[str, Any]:
    """P50/interval for ONE target month across the stored vintages visible under the replay clock."""
    campus = _campus(campus)
    vv = _view(db, campus, scope)
    vis = vv["visible_through"]
    points = []
    for meta in store.list_runs(db, campus, config_hash(), vv["series"].scope):
        if meta["status"] != "OK" or (vis and month_index(meta["forecast_vintage"]) > month_index(vis)):
            continue
        run = store.load_run(db, meta["forecast_run_id"])
        row = next((r for r in run["forecast"] if r["target_month"] == target_month), None) if run else None
        if row is None:
            continue
        points.append({"forecast_vintage": run["forecast_vintage"], "forecast_run_id": run["forecast_run_id"],
                       "model": run["selected"]["name"], "model_key": run["selected"]["key"], "horizon_months": row["horizon_months"],
                       "p50_kwh": row["p50_kwh"], "interval_lo_kwh": row["interval_lo_kwh"], "interval_hi_kwh": row["interval_hi_kwh"]})
    for a, b in zip(points, points[1:]):
        b["change_from_previous_kwh"] = round(b["p50_kwh"] - a["p50_kwh"], 3)
    return {"campus": campus, "target_month": target_month, "target_label": month_label(target_month),
            "visible_through": vis, "points": points,
            "note": "Only vintages already computed and visible under the replay clock are listed; nothing is recomputed with hidden months."}


# =============================================================================
# v18.3 — best-available-evidence layer
# =============================================================================
IN_SERVICE_NOTES = {'ABB': (None, None), 'DC': (None, None)}


def _in_service_from(campus: str, asset: dict[str, Any]) -> tuple[str | None, str | None]:
    if campus != "MAIN":
        return None, None
    make = (asset.get("make") or "").upper()
    if make.startswith("ABB"):
        return IN_SERVICE_NOTES["ABB"]
    if "DC" in make:
        return IN_SERVICE_NOTES["DC"]
    return None, None


def _in_service(campus: str, asset: dict[str, Any], month: str) -> bool:
    start, _ = _in_service_from(campus, asset)
    return start is None or month_index(month) >= month_index(start)


def evidence_ladder() -> dict[str, Any]:
    return {"ladder": ev.EVIDENCE_LADDER,
            "order": "The app always tries VERIFIED → ESTIMATED → SCENARIO and shows UNAVAILABLE only when no defensible method exists."}


def scopes(db: Session, campus: str) -> dict[str, Any]:
    campus = _campus(campus)
    inv = inventory()["campuses"][campus]
    rows = store.monthly_rows(db, campus)
    cser = campus_series(db, campus)
    campus_ok = cser.available and len(cser.months) >= MIN_TRAIN_FOR_LAB
    lens = {}
    for m in sorted({r["scope_id"] for r in rows if r["scope_type"] == "METER"}):
        lens[f"METER:{m}"] = len(scope_series(db, campus, f"METER:{m}").months)

    def kind(n: int) -> str:
        if n >= MIN_TRAIN_FOR_LAB and campus_ok:
            return "MODEL_LAB"
        return "SHORT_HISTORY" if n >= ev.SHORT_MIN else "UNAVAILABLE"
    cat = ev.scope_catalog(inv, rows, lens)
    for c in cat:
        if c["level"] == "CAMPUS":
            c["forecast_kind"] = kind(len(cser.months))
            c["months"] = len(cser.months)
        elif c["level"] == "METER":
            c["forecast_kind"] = kind(c["months"] or 0)
        else:
            c["forecast_kind"] = {"METERED_1TO1": kind(lens.get(f"METER:{c['meter_ids'][0]}", 0)) if c["meter_ids"] else "INFERRED",
                                  "SHARED_METER": "ALLOCATED", "UNMETERED": "INFERRED"}[c["basis"]]
    return {"campus": campus, "levels": [{"level": "CAMPUS", "label": "Campus"}, {"level": "METER", "label": "Meter"}, {"level": "CHARGER", "label": "Charger"}],
            "scopes": cat,
            "rule": "Meter-level energy is never attributed to one charger unless the meter is linked 1:1 to that charger by meter number."}


def _through(db: Session, campus: str) -> str | None:
    return _view(db, campus)["visible_through"]


def _unmetered_estimates(db: Session, campus: str, month: str, through: str) -> dict[str, Any]:
    inv = inventory()["campuses"][campus]
    rows = store.monthly_rows(db, campus)
    basis = ev.asset_energy_basis(inv, rows)
    items, low, mid, high = [], 0.0, 0.0, 0.0
    for a in inv["assets"]:
        if basis[a["asset_id"]]["basis"] != "UNMETERED":
            continue
        start, note = _in_service_from(campus, a)
        if not _in_service(campus, a, month):
            items.append({"asset_id": a["asset_id"], "in_service": False, "in_service_note": note})
            continue
        inf = ev.infer_unmetered(a, inv, rows, through)
        m = ev.inferred_month(inf, month)
        if m:
            low += m["low_kwh"]; mid += m["expected_kwh"]; high += m["high_kwh"]
        items.append({"asset_id": a["asset_id"], "in_service": True, "in_service_note": note, "confidence": inf.get("confidence"),
                      "estimate": m, "comparable_method": inf.get("comparable_method")})
    return {"month": month, "low_kwh": round(low, 1), "expected_kwh": round(mid, 1), "high_kwh": round(high, 1),
            "assets": items, "evidence": "ESTIMATED", "label": "INFERRED unmetered energy"}


def coverage(db: Session, campus: str) -> dict[str, Any]:
    """Measured vs estimated campus energy and data coverage (VERIFIED counts from the facilities files)."""
    campus = _campus(campus)
    v = _view(db, campus)
    ser, run, through = v["series"], v["run"], v["visible_through"]
    inv = inventory()["campuses"][campus]
    rows = store.monthly_rows(db, campus)
    basis = ev.asset_energy_basis(inv, rows)
    n = len(inv["assets"])
    one = [a for a in inv["assets"] if basis[a["asset_id"]]["basis"] == "METERED_1TO1"]
    shared = [a for a in inv["assets"] if basis[a["asset_id"]]["basis"] == "SHARED_METER"]
    unmet = [a for a in inv["assets"] if basis[a["asset_id"]]["basis"] == "UNMETERED"]
    kw_tot = sum(float(a["listed_kw"] or 0) for a in inv["assets"])
    kw_met = sum(float(a["listed_kw"] or 0) for a in one + shared)
    out: dict[str, Any] = {
        "campus": campus, "campus_name": inv["campus_name"], "visible_through": through,
        "assets": {"total": n, "metered_direct": len(one), "shared_meter": len(shared), "unmetered": len(unmet), "evidence": "VERIFIED",
                   "source": "KU facilities asset spreadsheet + meter files"},
        "listed_kw": {"total": round(kw_tot, 1), "metered": round(kw_met, 1), "share_metered": round(kw_met / kw_tot, 4) if kw_tot else None},
        "unmetered_assets": [{"asset_id": a["asset_id"], "make": a["make"], "listed_kw": a["listed_kw"], "location": a["location"] or a["building"]} for a in unmet],
        "latest": None, "next_forecast": None, "history": [],
    }
    if not through or through not in ser.months:
        out["reason"] = v["reason"] or "No measured month is visible."
        return out
    measured = float(ser.values[ser.months.index(through)])
    inf = _unmetered_estimates(db, campus, through, through)
    full_mid = measured + inf["expected_kwh"]
    out["latest"] = {
        "month": through, "month_label": month_label(through),
        "measured_kwh": round(measured, 1), "measured_evidence": "VERIFIED",
        "inferred_unmetered": inf,
        "estimated_full_low_kwh": round(measured + inf["low_kwh"], 1), "estimated_full_expected_kwh": round(full_mid, 1),
        "estimated_full_high_kwh": round(measured + inf["high_kwh"], 1), "estimated_full_evidence": "ESTIMATED",
        "coverage": {"measured_share": round(measured / full_mid, 4) if full_mid else None,
                     "inferred_share": round(inf["expected_kwh"] / full_mid, 4) if full_mid else None, "missing_share": 0.0 if all(x.get("estimate") for x in inf["assets"] if x["in_service"]) else None,
                     "basis": "share of the estimated full-campus energy (expected case) that is directly metered"},
    }
    if run and run.get("status") == "OK" and run.get("forecast"):
        f = run["forecast"][0]
        inf_t = _unmetered_estimates(db, campus, f["target_month"], through)
        lo = (f["interval_lo_kwh"] if f["interval_lo_kwh"] is not None else f["p50_kwh"])
        hi = (f["interval_hi_kwh"] if f["interval_hi_kwh"] is not None else f["p50_kwh"])
        out["next_forecast"] = {
            "target_month": f["target_month"], "target_label": f["target_label"],
            "metered_p50_kwh": f["p50_kwh"], "metered_lo_kwh": f["interval_lo_kwh"], "metered_hi_kwh": f["interval_hi_kwh"],
            "metered_evidence": "ESTIMATED", "metered_method": run.get("method_class", "MODEL LAB FORECAST"),
            "inferred_unmetered": inf_t,
            "estimated_full_p50_kwh": round(f["p50_kwh"] + inf_t["expected_kwh"], 1),
            "estimated_full_low_kwh": round(lo + inf_t["low_kwh"], 1), "estimated_full_high_kwh": round(hi + inf_t["high_kwh"], 1),
            "range_note": "Low/High add the bounds of the metered forecast interval and of the inferred unmetered range (a conservative band, not a calibrated interval).",
        }
    for m in [x for x in ser.months if month_index(x) <= month_index(through)][-12:]:
        e = _unmetered_estimates(db, campus, m, through)
        val = float(ser.values[ser.months.index(m)])
        out["history"].append({"month": m, "measured_kwh": round(val, 1), "inferred_low_kwh": e["low_kwh"], "inferred_expected_kwh": e["expected_kwh"],
                               "inferred_high_kwh": e["high_kwh"], "estimated_full_expected_kwh": round(val + e["expected_kwh"], 1)})
    out["notes"] = ["Measured = sum of supplied meters (VERIFIED). Inferred = utilisation of comparable metered KU assets × listed kW × hours (ESTIMATED).",
                    "Inferred energy uses the utilisation of the last 12 visible months for every month shown (no month-specific inference)."]
    return out


def _run_for_scope(db: Session, campus: str, scope: str) -> dict[str, Any] | None:
    try:
        return _view(db, campus, scope)["run"]
    except KUError:
        return None


def twin(db: Session, campus: str) -> dict[str, Any]:
    """Lightweight infrastructure model (planning layer): verified assets + metering + energy evidence."""
    campus = _campus(campus)
    inv = inventory()["campuses"][campus]
    rows = store.monthly_rows(db, campus)
    basis = ev.asset_energy_basis(inv, rows)
    through = _through(db, campus)
    meters = {m: scope_series(db, campus, f"METER:{m}") for m in sorted({r["scope_id"] for r in rows if r["scope_type"] == "METER"})}
    out = []
    for a in inv["assets"]:
        b = basis[a["asset_id"]]
        kw = float(a["listed_kw"] or 0)
        e: dict[str, Any] = {"asset_id": a["asset_id"], "make": a["make"], "model": a.get("model"), "building": a["building"], "location": a["location"],
                             "listed_kw": a["listed_kw"], "load_setting_kw": a.get("load_setting_kw"), "meter_no": a.get("meter_no"),
                             "ports": "UNKNOWN", "inventory_evidence": "VERIFIED", "metering": {"METERED_1TO1": "METERED", "SHARED_METER": "SHARED METER", "UNMETERED": "UNMETERED"}[b["basis"]],
                             "meters": b["meters"], "scope": f"ASSET:{a['asset_id']}", "latest": None, "next": None, "utilisation": None,
                             "evidence_quality": None, "in_service_note": _in_service_from(campus, a)[1]}
        if through is None:
            out.append(e)
            continue
        if b["basis"] == "METERED_1TO1":
            ser = meters[b["meters"][0]]
            if through in ser.months:
                val = float(ser.values[ser.months.index(through)])
                e["latest"] = {"month": through, "kwh": round(val, 1), "evidence": "VERIFIED", "label": "Measured (meter 1:1)"}
            run = _run_for_scope(db, campus, e["scope"])
            if run and run.get("status") == "OK":
                f = run["forecast"][0]
                e["next"] = {"month": f["target_month"], "p50_kwh": f["p50_kwh"], "lo_kwh": f["interval_lo_kwh"], "hi_kwh": f["interval_hi_kwh"],
                             "evidence": "ESTIMATED", "label": f"Forecast · {run['selected']['name']}", "model": run["selected"]["name"]}
                e["evidence_quality"] = ev.quality_forecast(run, len(ser.months), len(ser.gaps) + len(ser.excluded_months), True, run.get("vintage_kind") == "SHORT_HISTORY")["level"]
        elif b["basis"] == "SHARED_METER":
            alloc = ev.allocate_shared(a, inv, b)
            vals = []
            for m in b["meters"]:
                ser = meters[m]
                vals.append(float(ser.values[ser.months.index(through)]) if through in ser.months else None)
            if vals and all(x is not None for x in vals):
                e["latest"] = {"month": through, "kwh": round(sum(vals) * alloc["share"], 1), "evidence": "ESTIMATED", "label": "ALLOCATED ESTIMATE (shared meter)"}
            nxt = []
            for m in b["meters"]:
                r = _run_for_scope(db, campus, f"METER:{m}")
                nxt.append(r["forecast"][0] if r and r.get("status") == "OK" else None)
            if nxt and all(x is not None for x in nxt):
                e["next"] = {"month": nxt[0]["target_month"], "p50_kwh": round(sum(x["p50_kwh"] for x in nxt) * alloc["share"], 1),
                             "lo_kwh": round(sum(x["interval_lo_kwh"] or 0 for x in nxt) * alloc["share"], 1),
                             "hi_kwh": round(sum(x["interval_hi_kwh"] or 0 for x in nxt) * alloc["share"], 1),
                             "evidence": "ESTIMATED", "label": "ALLOCATED share of meter forecast(s)"}
            e["allocation"] = alloc
            e["evidence_quality"] = "LOW"
        else:
            inf = ev.infer_unmetered(a, inv, rows, through)
            e["inferred"] = {k: inf.get(k) for k in ("evidence_source", "confidence", "comparable_method", "uf_p10", "uf_p50", "uf_p90", "n_samples")}
            if _in_service(campus, a, through):
                e["latest"] = {"month": through, **(ev.inferred_month(inf, through) or {}), "evidence": "ESTIMATED", "label": "INFERRED"}
            nm = add_months(through, 1)
            e["next"] = {**(ev.inferred_month(inf, nm) or {}), "evidence": "ESTIMATED", "label": "INFERRED"} if inf.get("available") else None
            e["evidence_quality"] = inf.get("confidence")
        lat = e["latest"]
        if lat and kw > 0:
            k = lat.get("kwh", lat.get("expected_kwh"))
            if k is not None:
                e["utilisation"] = {"value": round(k / (kw * hours_in_month(through)), 4), "evidence": lat["evidence"],
                                    "definition": "monthly kWh ÷ (listed kW × hours in month)"}
        out.append(e)
    return {"campus": campus, "campus_name": inv["campus_name"], "visible_through": through, "assets": out,
            "note": "Verified inventory is read-only; What-If works on a copy of this model."}


def asset_detail(db: Session, campus: str, asset_id: str) -> dict[str, Any]:
    campus = _campus(campus)
    t = twin(db, campus)
    row = next((a for a in t["assets"] if a["asset_id"] == asset_id), None)
    if row is None:
        raise KUError(404, f"Unknown asset {asset_id}.")
    inv = inventory()["campuses"][campus]
    a = next(x for x in inv["assets"] if x["asset_id"] == asset_id)
    rows = store.monthly_rows(db, campus)
    through = t["visible_through"]
    out = {**row, "asset": {k: a.get(k) for k in ("asset_description", "building", "location", "make", "model", "serial_numbers", "listed_kw", "listed_kw_raw",
                                                   "technical_specification", "load_setting", "load_setting_kw", "meter_no", "source_charger_count_text",
                                                   "data_quality_notes", "last_month_consumption_snapshot")},
           "history": [], "history_label": None, "forecast_scope": None, "inferred_detail": None, "improve": []}
    if row["metering"] == "METERED":
        ser = scope_series(db, campus, row["scope"])
        out["history"] = [{"month": m, "kwh": x} for m, x in zip(ser.months, ser.values) if through and month_index(m) <= month_index(through)]
        out["history_label"] = "Measured monthly energy (meter linked 1:1 by meter number)"
        out["forecast_scope"] = row["scope"]
        out["improve"] = ["Session-level logs from this charger would allow concurrency and occupancy to be measured instead of assumed."]
    elif row["metering"] == "SHARED METER":
        for m in row["meters"]:
            ser = scope_series(db, campus, f"METER:{m}")
            out["history"].extend({"month": mm, "kwh": x, "meter": m} for mm, x in zip(ser.months, ser.values) if through and month_index(mm) <= month_index(through))
        out["history_label"] = "Meter-level energy (shared by several listed assets — not this charger alone)"
        out["forecast_scope"] = f"METER:{row['meters'][0]}"
        out["improve"] = ["Install a charger-level meter (the feeder meter is shared)", "Confirm which chargers each feeder serves"]
    else:
        inf = ev.infer_unmetered(a, inv, rows, through) if through else {"available": False}
        out["inferred_detail"] = inf
        out["estimate_months"] = [ev.inferred_month(inf, add_months(through, k)) for k in range(0, 4)] if inf.get("available") else []
        out["improve"] = inf.get("improve", ["Install an energy meter on this charger"])
    return out


def hierarchy(db: Session, campus: str) -> dict[str, Any]:
    """Campus ↔ meter forecasts: base, bottom-up and WLS-reconciled (Main); bottom-up only for short histories (SAN)."""
    campus = _campus(campus)
    v = _view(db, campus)
    run = v["run"]
    rows = store.monthly_rows(db, campus)
    meters = sorted({r["scope_id"] for r in rows if r["scope_type"] == "METER"})
    base, var, models, notes = {}, {}, {}, []
    for m in meters:
        r = _run_for_scope(db, campus, f"METER:{m}")
        if not r or r.get("status") != "OK":
            notes.append(f"Meter {m}: no forecast ({(r or {}).get('reason') or 'unavailable'}).")
            continue
        base[m] = r["forecast"]
        rm = (r["selected"].get("validation") or {}).get("rmse")
        var[m] = float(rm) ** 2 if rm else None
        models[m] = {"model": r["selected"]["name"], "method_class": r.get("method_class", "MODEL LAB FORECAST"),
                     "validation_mae": (r["selected"].get("validation") or {}).get("mae"), "forecast_source": r.get("forecast_source")}
    out: dict[str, Any] = {"campus": campus, "meters": meters, "meter_models": models, "notes": notes, "rows": [],
                           "distinct_models": len({x["model"] for x in models.values()})}
    if not run or run.get("status") != "OK" or not base:
        out.update({"available": False, "method": "UNAVAILABLE", "reason": v["reason"] or "No campus or meter forecasts."})
        return out
    H = min(len(run["forecast"]), *[len(b) for b in base.values()])
    if len(base) != len(meters):
        out.update({"available": False, "method": "UNAVAILABLE", "reason": "Not every meter has a forecast, so the hierarchy cannot be reconciled."})
        return out
    top = [run["forecast"][h]["p50_kwh"] for h in range(H)]
    bu = [sum(base[m][h]["p50_kwh"] for m in meters) for h in range(H)]
    short = run.get("vintage_kind") == "SHORT_HISTORY" or any(models[m]["method_class"] != "MODEL LAB FORECAST" for m in meters)
    rmse_top = (run["selected"].get("validation") or {}).get("rmse")
    if short or rmse_top is None or any(var[m] is None for m in meters):
        method = "BOTTOM-UP (no reconciliation: short histories have no reliable validation variances)"
        rec = {"top": bu, "bottoms": {m: [base[m][h]["p50_kwh"] for h in range(H)] for m in meters}}
    else:
        method = "WLS reconciliation (MinT with a diagonal matrix of validation MSEs)"
        rec = ev.reconcile_wls(top, {m: [base[m][h]["p50_kwh"] for h in range(H)] for m in meters}, float(rmse_top) ** 2, var)
        notes.append("Full MinT (shrunk covariance) is not used: ~45 validation errors per series at mixed horizons are too few to estimate a stable 7×7 error covariance.")
    for h in range(H):
        out["rows"].append({"target_month": run["forecast"][h]["target_month"], "target_label": run["forecast"][h]["target_label"],
                            "base_campus_kwh": round(top[h], 1), "bottom_up_kwh": round(bu[h], 1), "reconciled_campus_kwh": round(rec["top"][h], 1),
                            "incoherence_kwh": round(top[h] - bu[h], 1),
                            "meters": [{"meter": m, "base_kwh": base[m][h]["p50_kwh"], "reconciled_kwh": rec["bottoms"][m][h]} for m in meters]})
    out.update({"available": True, "method": method, "coherent": True,
                "explanation": "Campus = sum of meters by construction (facilities total row matches). Base forecasts are made separately, so they disagree; "
                               "reconciliation adjusts them so the meter forecasts add up to the campus forecast, trusting the series with lower validation error more."})
    return out


# ----------------------------------------------------------------------------- scenario demand + tools
def _scenario_demand(db: Session, campus: str, basis: str = "METERED", target_month: str | None = None) -> dict[str, Any]:
    v = _view(db, campus)
    run, through = v["run"], v["visible_through"]
    inv = inventory()["campuses"][campus]
    if run and run.get("status") == "OK":
        f = next((r for r in run["forecast"] if r["target_month"] == target_month), run["forecast"][0])
        d = {"low": f["interval_lo_kwh"] if f["interval_lo_kwh"] is not None else f["p50_kwh"], "expected": f["p50_kwh"],
             "high": f["interval_hi_kwh"] if f["interval_hi_kwh"] is not None else f["p50_kwh"], "month": f["target_month"],
             "basis": f"{run.get('method_class', 'MODEL LAB FORECAST')} for {f['target_label']} (ESTIMATED)"}
    elif run and run.get("scenario_fallback"):
        sf = run["scenario_fallback"]
        d = {"low": sf["low_kwh"], "expected": sf["median_kwh"], "high": sf["high_kwh"], "month": add_months(through, 1),
             "basis": "SCENARIO: recent observed monthly range (the short-history forecast abstained)"}
    elif through:
        ser = v["series"]
        recent = [x for m, x in zip(ser.months, ser.values) if month_index(m) <= month_index(through)][-12:]
        d = {"low": min(recent), "expected": float(sorted(recent)[len(recent) // 2]), "high": max(recent), "month": add_months(through, 1),
             "basis": "SCENARIO: recent observed monthly range"}
    else:
        raise KUError(409, "No monthly energy is available for this campus, so no scenario demand can be formed.")
    assets = [a for a in inv["assets"] if a["asset_id"] in set(v["series"].covered_asset_ids)]
    if basis == "FULL_CAMPUS_ESTIMATED":
        e = _unmetered_estimates(db, campus, d["month"], through)
        d = {**d, "low": d["low"] + e["low_kwh"], "expected": d["expected"] + e["expected_kwh"], "high": d["high"] + e["high_kwh"],
             "basis": d["basis"] + " + INFERRED unmetered energy (ESTIMATED)", "inferred_unmetered": e}
        assets = inv["assets"]
    d["assets"] = len(assets)
    d["listed_kw_total"] = sum(float(a["listed_kw"] or 0) for a in assets)
    d["scope"] = basis
    return d


def scenario_concurrency(db: Session, campus: str, body: dict[str, Any]) -> dict[str, Any]:
    campus = _campus(campus)
    d = _scenario_demand(db, campus, body.get("basis", "METERED"), body.get("target_month"))
    try:
        res = scen.concurrency(d, d["assets"], d["listed_kw_total"], body.get("assumptions"))
    except ValueError as exc:
        raise KUError(400, str(exc)) from exc
    res["campus"], res["target_month"], res["scope"] = campus, d["month"], d["scope"]
    return res


def scenario_occupancy(db: Session, campus: str, body: dict[str, Any]) -> dict[str, Any]:
    campus = _campus(campus)
    d = _scenario_demand(db, campus, body.get("basis", "METERED"), body.get("target_month"))
    try:
        res = scen.occupancy(d, d["assets"], body.get("assumptions"))
    except ValueError as exc:
        raise KUError(400, str(exc)) from exc
    res["campus"], res["target_month"], res["scope"] = campus, d["month"], d["scope"]
    return res


def scenario_electrical(db: Session, campus: str, body: dict[str, Any]) -> dict[str, Any]:
    campus = _campus(campus)
    conc = scenario_concurrency(db, campus, {"basis": body.get("basis", "FULL_CAMPUS_ESTIMATED"), "target_month": body.get("target_month"),
                                             "assumptions": body.get("concurrency_assumptions")})
    peak = {k: v["scenario_peak_power_kw"] for k, v in conc["cases"].items()}
    try:
        res = scen.electrical(peak, conc["listed_kw_total"], body.get("assumed_kw"), body.get("preset"))
    except ValueError as exc:
        raise KUError(400, str(exc)) from exc
    res["campus"], res["target_month"], res["concurrency"] = campus, conc["target_month"], {"cases": conc["cases"], "assumptions": conc["assumptions"]}
    return res


def cost_batch(db: Session, campus: str, body: dict[str, Any]) -> dict[str, Any]:
    """+1 / +2 / +4 chargers (or given counts) with cost sensitivity, shortfall, risk, utilisation and decision impact."""
    campus = _campus(campus)
    ci = inventory()["campuses"][campus]
    types = charger_types(ci)
    type_id = body.get("type_id") or (types[0]["type_id"] if types else None)
    counts = [int(c) for c in (body.get("counts") or [1, 2, 4])][:6]
    rows = []
    base = whatif(db, campus, {"changes": [], "assumptions": body.get("assumptions") or {}, "demand_scope": body.get("demand_scope", "METERED"),
                               "target_month": body.get("target_month")})
    for n in counts:
        r = whatif(db, campus, {"changes": [{"action": "add", "type_id": type_id, "count": n}], "assumptions": body.get("assumptions") or {},
                                "demand_scope": body.get("demand_scope", "METERED"), "target_month": body.get("target_month")})
        cost = scen.cost_breakdown(n, body.get("costs"))
        red = (r.get("comparison") or {}).get("cvar_reduction_kwh")
        rows.append({"added": n, "type_id": type_id, "status": r.get("status"),
                     "cvar_current_kwh": (r.get("current") or {}).get("cvar_shortfall_kwh"), "cvar_scenario_kwh": (r.get("scenario") or {}).get("cvar_shortfall_kwh"),
                     "cvar_reduction_kwh": red, "expected_shortfall_scenario_kwh": (r.get("scenario") or {}).get("expected_shortfall_kwh"),
                     "utilisation_current": (r.get("current") or {}).get("utilization_proxy_p50"), "utilisation_scenario": (r.get("scenario") or {}).get("utilization_proxy_p50"),
                     "deliverable_kw_scenario": (r.get("scenario") or {}).get("deliverable_kw"),
                     "decision_impact": (r.get("decision") or {}).get("impact"), "cost": cost,
                     "cost_per_kwh_cvar_reduction_aed": round(cost["capital_aed"] / red, 2) if cost.get("capital_aed") and red and red > 0 else None})
    return {"campus": campus, "label": "USER SCENARIO / SENSITIVITY", "evidence": "SCENARIO", "type_id": type_id,
            "type": next((t for t in types if t["type_id"] == type_id), None), "demand_scope": body.get("demand_scope", "METERED"),
            "baseline": {"cvar_kwh": (base.get("current") or {}).get("cvar_shortfall_kwh"), "decision": (base.get("decision") or {}).get("current")},
            "cost_fields": scen.COST_FIELDS, "rows": rows,
            "note": "Physical and risk comparisons are shown even when costs are UNKNOWN; costs appear once you enter sensitivity values."}


# ----------------------------------------------------------------------------- recommendation engine
def recommendation(db: Session, campus: str) -> dict[str, Any]:
    campus = _campus(campus)
    d = decision(db, campus)
    inv = inventory()["campuses"][campus]
    cov = coverage(db, campus)
    v = _view(db, campus)
    signals, reasons = [], []
    expl = d.get("explanation") or {}
    reasons.extend([w for w in expl.get("why", []) if not w.startswith("Port/connector") and not w.startswith("Electrical")][:3])
    full = None
    try:
        if cov.get("next_forecast") and cov["assets"]["unmetered"]:
            full = whatif(db, campus, {"changes": [], "assumptions": {}, "demand_scope": "FULL_CAMPUS_ESTIMATED"})
    except KUError:
        full = None
    if cov.get("latest") and cov["assets"]["unmetered"]:
        lt = cov["latest"]
        reasons.append(f"Estimated full-campus energy in {lt['month_label']} is {lt['estimated_full_low_kwh']:,.0f}–{lt['estimated_full_high_kwh']:,.0f} kWh vs "
                       f"{lt['measured_kwh']:,.0f} kWh directly measured (ESTIMATED).")
        if lt["coverage"]["measured_share"] is not None:
            reasons.append(f"Metering coverage is incomplete: {cov['assets']['metered_direct'] + cov['assets']['shared_meter']}/{cov['assets']['total']} listed assets metered; "
                           f"≈{lt['coverage']['measured_share']:.0%} of estimated energy is measured.")
    conc = None
    try:
        conc = scenario_concurrency(db, campus, {"basis": "FULL_CAMPUS_ESTIMATED" if cov["assets"]["unmetered"] else "METERED"})
    except KUError:
        conc = None
    if d.get("action") == "INVEST":
        signals.append("Metered What-If shows a material modeled shortfall (conditional INVEST signal).")
    if full and (full.get("decision") or {}).get("current") == "INVEST":
        signals.append("Estimated full-campus What-If shows a material modeled shortfall under default assumptions.")
    if conc and conc["cases"]["expected"]["peak_simultaneous_chargers"] > conc["listed_assets"]:
        signals.append(f"Concurrency scenario (expected case, default assumptions) needs {conc['cases']['expected']['peak_simultaneous_chargers']} simultaneous chargers vs {conc['listed_assets']} listed assets.")
    if conc:
        reasons.append(f"SCENARIO concurrency proxy: about {conc['cases']['expected']['peak_simultaneous']:.1f} simultaneous sessions at the busiest moment "
                       f"(high case {conc['cases']['high']['peak_simultaneous_chargers']}) vs {conc['listed_assets']} listed assets — assumption-driven.")
    reasons.append("Electrical (feeder/transformer) limit is not verified; port counts are UNKNOWN.")
    has_forecast = bool(v["run"] and v["run"].get("status") == "OK")
    if not has_forecast and not v.get("short_history"):
        action, priority = "ABSTAIN", "NORMAL"
    else:
        action = "MONITOR"
        priority = "HIGH" if signals else "NORMAL"
    display = "MONITOR — HIGH PRIORITY" if (action == "MONITOR" and priority == "HIGH") else action
    unmet = cov["assets"]["unmetered"]
    actions = []
    if unmet:
        actions.append(f"Install energy meters on the {n_of(unmet, 'unmetered listed charger')}")
    if cov["assets"]["shared_meter"]:
        actions.append("Add charger-level meters where several chargers share one feeder meter")
    actions += ["Collect session-level logs (arrival, duration, kWh) to measure concurrency and occupancy",
                "Confirm the feeder / transformer limit and base building load", "Confirm port configuration per charger",
                "Re-run the What-If and concurrency scenarios with the new evidence"]
    return {
        "campus": campus, "action": action, "priority": priority, "display_action": display,
        "evidence_class": "CONDITIONAL RESEARCH RESULT", "signals": signals, "reasons": reasons,
        "next_actions": [{"step": i + 1, "action": a} for i, a in enumerate(actions)],
        "why_not_invest": "INVEST requires a verified electrical limit, a verified port configuration and measured concurrency; none of these exist yet, so strong scenario signals raise priority instead.",
        "what_is": {
            "VERIFIED": [f"{inv['summary']['listed_assets']} listed assets and their listed kW (facilities spreadsheet)",
                         f"Monthly energy of {n_of(len(v['series'].meters), 'meter')}"],
            "ESTIMATED": ["Demand forecasts (Model Lab or short-history)"] + (["Energy of unmetered chargers (inferred from comparable metered assets)"] if unmet else [])
                         + (["Charger shares of shared feeder meters (allocated)"] if cov["assets"]["shared_meter"] else []),
            "SCENARIO": ["What-If shortfall and CVaR", "Concurrency / occupancy proxies", "Electrical capacity cases", "Cost sensitivity"],
            "UNKNOWN": ["Feeder / transformer limit", "Port configuration", "Installed costs", "Session-level behaviour (arrivals, durations)"],
        },
        "decision_detail": d, "concurrency": conc["cases"] if conc else None,
        "full_campus": ({"cvar_current_kwh": (full.get("current") or {}).get("cvar_shortfall_kwh"), "status": (full.get("decision") or {}).get("current"),
                         "utilisation_proxy": (full.get("current") or {}).get("utilization_proxy_p50")} if full else None),
    }

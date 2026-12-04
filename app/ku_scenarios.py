"""KU scenario tools (v18.3). Every output here is SCENARIO evidence.

Monthly kWh is energy, not power. These tools never derive a feeder peak kW
from monthly kWh directly; they apply an explicit, editable session model and
label results SCENARIO CONCURRENCY PROXY / DERIVED SCENARIO /
ESTIMATED PEAK — SCENARIO POWER / SCENARIO — ELECTRICAL LIMIT NOT VERIFIED.
"""
from __future__ import annotations

import math
from typing import Any
from app.wording import by_n

CONCURRENCY_DEFAULTS = {
    "avg_session_kwh": 15.0,          # energy delivered per charging session
    "avg_session_hours": 4.0,         # time a vehicle occupies the charger (dwell)
    "charging_power_kw": 7.0,         # average power drawn while charging (AC, vehicle-limited)
    "operating_days_per_month": 26,
    "operating_hours_per_day": 12.0,
    "peak_overlap_share": 0.35,       # share of a day's sessions overlapping at the busiest moment
}
CONCURRENCY_LABELS = {
    "avg_session_kwh": "Average energy per session (kWh)",
    "avg_session_hours": "Average plug-in (dwell) time (h)",
    "charging_power_kw": "Average charging power per session (kW)",
    "operating_days_per_month": "Days per month with charging",
    "operating_hours_per_day": "Charging hours per day",
    "peak_overlap_share": "Share of daily sessions overlapping at the busiest moment",
}
OCCUPANCY_DEFAULTS = {
    "avg_session_kwh": 15.0,
    "avg_dwell_hours": 4.0,
    "operating_days_per_month": 26,
    "operating_hours_per_day": 12.0,
    "charging_efficiency": 0.92,      # vehicle energy / metered energy
}
OCCUPANCY_LABELS = {
    "avg_session_kwh": "Average energy per session at the meter (kWh)",
    "avg_dwell_hours": "Average dwell time per session (h)",
    "operating_days_per_month": "Days per month with charging",
    "operating_hours_per_day": "Available hours per day",
    "charging_efficiency": "Charging efficiency (vehicle kWh ÷ metered kWh)",
}
ELECTRICAL_PRESETS = {
    "CONSERVATIVE": 0.50,             # share of the listed connected kW assumed available to EV charging
    "MODERATE": 0.75,
    "HIGH": 1.00,
}


def _merge(defaults: dict[str, Any], given: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(defaults)
    for k, v in (given or {}).items():
        if k not in defaults:
            raise ValueError(f"unknown assumption {k}")
        if v is None or (isinstance(v, (int, float)) and (not math.isfinite(float(v)) or float(v) <= 0)):
            raise ValueError(f"{k} must be a positive number")
        out[k] = float(v)
    return out


def _assumption_rows(a: dict[str, Any], defaults: dict[str, Any], labels: dict[str, str]) -> list[dict[str, Any]]:
    return [{"key": k, "label": labels[k], "value": a[k],
             "classification": "DECLARED ASSUMPTION" if a[k] == defaults[k] else "USER ASSUMPTION"} for k in defaults]


def poisson_quantile(mean: float, q: float) -> int:
    if mean <= 0:
        return 0
    k, p, cdf = 0, math.exp(-mean), math.exp(-mean)
    while cdf < q and k < 10_000:
        k += 1
        p *= mean / k
        cdf += p
    return k


def concurrency(demand: dict[str, float], assets: int, listed_kw_total: float, assumptions: dict[str, Any] | None = None) -> dict[str, Any]:
    """SCENARIO CONCURRENCY PROXY from monthly energy under an explicit session model.

    sessions/day = monthly kWh ÷ session kWh ÷ days
    average concurrency (Little's law) = sessions/day × dwell ÷ charging hours/day
    busiest-moment concurrency = sessions/day × overlap share (expected); High also takes the Poisson 95th percentile
    """
    a = _merge(CONCURRENCY_DEFAULTS, assumptions)
    out = {}
    for case in ("low", "expected", "high"):
        kwh = max(0.0, float(demand[case]))
        spd = kwh / a["avg_session_kwh"] / a["operating_days_per_month"]
        avg_conc = spd * a["avg_session_hours"] / a["operating_hours_per_day"]
        peak = spd * a["peak_overlap_share"]
        if case == "high":
            peak = max(peak, float(poisson_quantile(peak, 0.95)))
        out[case] = {"monthly_kwh": round(kwh, 1), "sessions_per_month": round(kwh / a["avg_session_kwh"], 1), "sessions_per_day": round(spd, 2),
                     "average_simultaneous": round(avg_conc, 2), "peak_simultaneous": round(peak, 2),
                     "peak_simultaneous_chargers": int(math.ceil(peak - 1e-9)),
                     "scenario_peak_power_kw": round(peak * a["charging_power_kw"], 1)}
    return {
        "label": "SCENARIO CONCURRENCY PROXY", "evidence": "SCENARIO",
        "not": "Not measured concurrency: KU has monthly energy only.",
        "method": "Sessions per day from monthly kWh ÷ assumed session kWh; average overlap by Little's law (arrivals × dwell ÷ hours); busiest moment = sessions/day × overlap share; High adds the Poisson 95th percentile.",
        "power_label": "ESTIMATED PEAK — SCENARIO POWER",
        "power_method": "busiest-moment simultaneous sessions × assumed average charging power (kW). Not a feeder measurement.",
        "assumptions": _assumption_rows(a, CONCURRENCY_DEFAULTS, CONCURRENCY_LABELS),
        "demand_basis": demand.get("basis"), "cases": out,
        "listed_assets": assets, "listed_kw_total": round(listed_kw_total, 1),
        "ports_note": "Port count is UNKNOWN, so simultaneous sessions are compared with listed assets, not ports.",
        "comparison": {case: ("exceeds listed assets" if out[case]["peak_simultaneous_chargers"] > assets else "within listed assets") for case in out},
    }


def occupancy(demand: dict[str, float], assets: int, assumptions: dict[str, Any] | None = None) -> dict[str, Any]:
    a = _merge(OCCUPANCY_DEFAULTS, assumptions)
    cap_hours = assets * a["operating_hours_per_day"] * a["operating_days_per_month"]
    out = {}
    for case in ("low", "expected", "high"):
        kwh = max(0.0, float(demand[case]))
        sessions = kwh / a["avg_session_kwh"]
        occ = sessions * a["avg_dwell_hours"]
        out[case] = {"monthly_kwh": round(kwh, 1), "sessions_per_month": round(sessions, 1),
                     "vehicle_kwh": round(kwh * a["charging_efficiency"], 1),
                     "occupied_charger_hours": round(occ, 1),
                     "utilisation": round(occ / cap_hours, 4) if cap_hours > 0 else None}
    warn = [c for c, v in out.items() if v["utilisation"] is not None and v["utilisation"] > 1.0]
    return {"label": "OCCUPANCY / UTILISATION — DERIVED SCENARIO", "evidence": "SCENARIO",
            "consistency_warning": (f"Assumptions imply more than 100% occupancy in the {', '.join(warn)} {by_n(len(warn), 'case', 'cases')}: either sessions are larger/shorter than assumed, "
                                    "chargers are available more hours/days, or demand exceeds what the listed assets can host." if warn else None),
            "method": "sessions = monthly kWh ÷ session kWh; occupied charger-hours = sessions × dwell; utilisation = occupied hours ÷ (assets × hours/day × days).",
            "assumptions": _assumption_rows(a, OCCUPANCY_DEFAULTS, OCCUPANCY_LABELS), "listed_assets": assets,
            "available_charger_hours": round(cap_hours, 1), "demand_basis": demand.get("basis"), "cases": out}


def electrical(peak_power: dict[str, float], listed_kw_total: float, assumed_kw: float | None = None, preset: str | None = None) -> dict[str, Any]:
    cases = []
    if assumed_kw is not None:
        if assumed_kw <= 0:
            raise ValueError("assumed_kw must be > 0")
        cases.append({"name": "USER", "available_kw": float(assumed_kw), "basis": "user-entered assumed available EV capacity"})
    presets = [preset] if preset else list(ELECTRICAL_PRESETS)
    for p in presets:
        if p not in ELECTRICAL_PRESETS:
            raise ValueError(f"preset must be one of {list(ELECTRICAL_PRESETS)}")
        cases.append({"name": p, "available_kw": round(ELECTRICAL_PRESETS[p] * listed_kw_total, 1),
                      "basis": f"{int(ELECTRICAL_PRESETS[p] * 100)}% of the listed connected kW ({listed_kw_total:g} kW) — sensitivity case"})
    for c in cases:
        c["headroom_kw"] = {k: round(c["available_kw"] - v, 1) for k, v in peak_power.items()}
        c["status"] = {k: ("WITHIN" if c["available_kw"] >= v else "EXCEEDS") for k, v in peak_power.items()}
    return {"label": "SCENARIO — ELECTRICAL LIMIT NOT VERIFIED", "evidence": "SCENARIO",
            "verified_limit": None, "verified_limit_evidence": "UNKNOWN",
            "note": "These cases are sensitivity assumptions, never KU engineering facts. Peak power comes from the concurrency scenario, not from monthly kWh.",
            "peak_power_kw": peak_power, "cases": cases}


COST_FIELDS = {
    "hardware_aed": "Charger hardware cost per added charger (AED)",
    "installation_aed": "Installation cost per added charger (AED)",
    "electrical_upgrade_aed": "Electrical upgrade cost per added charger (AED)",
    "annual_maintenance_aed": "Annual maintenance per added charger (AED/year)",
    "years": "Evaluation period (years)",
}


def cost_breakdown(n_added: int, costs: dict[str, Any] | None) -> dict[str, Any]:
    c = {k: (None if not costs or costs.get(k) in (None, "") else float(costs[k])) for k in COST_FIELDS}
    if c["years"] is None:
        c["years"] = 10.0
    per = [c["hardware_aed"], c["installation_aed"], c["electrical_upgrade_aed"]]
    if all(v is None for v in per) and c["annual_maintenance_aed"] is None:
        return {"evidence": "UNKNOWN", "label": "Cost evidence UNKNOWN", "inputs": c,
                "note": "No verified quotation. Enter hardware / installation / electrical upgrade / maintenance values to run a USER SCENARIO / SENSITIVITY."}
    unit_capital = sum(v or 0.0 for v in per)
    capital = n_added * unit_capital
    annual = n_added * (c["annual_maintenance_aed"] or 0.0)
    missing = [COST_FIELDS[k] for k in ("hardware_aed", "installation_aed", "electrical_upgrade_aed", "annual_maintenance_aed") if c[k] is None]
    return {"evidence": "SCENARIO", "label": "USER SCENARIO / SENSITIVITY", "currency": "AED", "inputs": c,
            "capital_aed": round(capital, 2), "annual_aed": round(annual, 2), "lifecycle_aed": round(capital + annual * c["years"], 2),
            "missing_inputs_treated_as_zero": missing}

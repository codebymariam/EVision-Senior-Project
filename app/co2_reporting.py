"""v19.2 — Estimated CO₂e from EV charging electricity, in three strictly separated categories.

    Estimated CO₂e (kg) = charging energy (kWh) × grid emissions factor (kg CO₂e/kWh)

1. HISTORICAL — recorded energy (virtual site: SIMULATED hourly energy; KU: measured monthly Facilities energy).
2. FORECAST   — forecasted energy of individual target periods (site: +1/+6/+24 h target hours, never summed;
                 KU: forecast months). Uses the forecast P50 and its 80 % range.
3. SCENARIO   — projected annual energy of the operator's saved EV growth scenario (assumption-driven, per year).

Pure functions; no database access.
"""

from __future__ import annotations

from typing import Any, Optional

FORMULA = "Estimated CO₂e (kg) = charging energy (kWh) × grid emissions factor (kg CO₂e/kWh)"
TITLE = "Estimated CO₂e from EV charging electricity"

LIMITATIONS = [
    "An estimate (energy × factor), not a direct measurement of CO₂.",
    "Covers only the electricity used for EV charging — not vehicle manufacturing, batteries or full lifecycle emissions.",
    "These are emissions associated with charging, not emissions saved or avoided. No comparison with petrol or diesel vehicles is "
    "made: that would need a justified counterfactual, which EVision does not have.",
    "The factor is an annual reference value for a past year; it does not reflect real-time or hour-by-hour grid generation.",
    "The UAE grid factor applies only as an assumption for sites supplied by the UAE grid. It is not applied as fact to datasets "
    "from other countries (ACN — USA, Norway, UrbanEV — China).",
]


def factor_block(settings_values: dict[str, Any], *, site_kind: str) -> dict[str, Any]:
    v = settings_values
    cls = v.get("emission_factor_class") or ("HYPOTHETICAL" if site_kind == "MALL" else "DOCUMENTED_ESTIMATE")
    applies = {
        "SITE": "Assumption: the virtual (simulated) site is supplied by the UAE grid. The energy is simulated, so the emissions are simulated too.",
        "KU": "Khalifa University campuses are supplied by the UAE grid; the factor is a dated annual reference, not verified for the campus feeders.",
        "MALL": "HYPOTHETICAL: the fictional mall is assumed to draw UAE-grid electricity. Energy, sessions and emissions are all simulated.",
    }[site_kind]
    return {"value_kg_per_kwh": v.get("emission_factor_kg_per_kwh"), "unit": "kg CO₂e per kWh", "year": v.get("emission_factor_year"),
            "source": v.get("emission_factor_source"), "evidence_class": cls,
            "evidence_label": {"DOCUMENTED_ESTIMATE": "Documented estimate (not verified for this site)",
                               "OPERATOR_DECLARED": "Operator-declared", "VERIFIED": "Verified",
                               "HYPOTHETICAL": "Hypothetical assumption (simulated workspace)"}.get(cls, cls),
            "configurable": True, "configure_where": ("Settings → Prices, costs & emissions (versioned; editable)" if site_kind == "MALL"
                                                      else "Settings → Costs, emissions & operating hours (versioned; editable)"),
            "applies_to": applies, "real_time": False}


def _kg(kwh: Optional[float], ef: float, nd: int = 3) -> Optional[float]:
    return None if kwh is None else round(float(kwh) * ef, nd)


def site_co2(settings_values: dict[str, Any], daily: list[dict[str, Any]], energy: dict[str, Any],
             forecasts: list[dict[str, Any]], outlook: Optional[dict[str, Any]]) -> dict[str, Any]:
    ef = float(settings_values["emission_factor_kg_per_kwh"])
    hist_daily = [{"date": d["date"], "kwh": d["kwh"], "co2_kg": _kg(d["kwh"], ef, 2), "complete": d.get("complete", True)} for d in daily]
    fc = [{"horizon_hours": f["horizon_hours"], "target_hour_end": f["target_hour_end"], "p50_kwh": f["p50_kwh"],
           "co2_kg_p50": _kg(f["p50_kwh"], ef), "co2_kg_lower": _kg(f["lower_kwh"], ef), "co2_kg_upper": _kg(f["upper_kwh"], ef)}
          for f in forecasts]
    return {
        "title": TITLE, "formula": FORMULA, "factor": factor_block(settings_values, site_kind="SITE"),
        "historical": {"category": "HISTORICAL_ESTIMATED", "label": "Historical estimated emissions",
                       "basis": "Recorded hourly energy of the virtual site (SIMULATED readings) × factor.",
                       "totals": {k: {"kwh": energy[k]["kwh"], "co2_kg": energy[k]["co2_kg"]} for k in ("today", "last24h", "last7d", "month_to_date")},
                       "daily": hist_daily, "unit": "kg CO₂e per day"},
        "forecast": {"category": "FORECAST_ESTIMATED", "label": "Forecasted estimated emissions",
                     "basis": "Forecast energy (P50 and 80 % range) of each separate target hour × factor. The three target hours are never added together.",
                     "target_hours": fc, "unit": "kg CO₂e in one target hour"},
        "scenario": _scenario_block(outlook),
        "limitations": LIMITATIONS,
    }


def ku_co2(settings_values: dict[str, Any], series: list[dict[str, Any]], forecast_rows: list[dict[str, Any]],
           forecast_note: Optional[str], outlook: Optional[dict[str, Any]], campus: str) -> dict[str, Any]:
    ef = float(settings_values["emission_factor_kg_per_kwh"])
    fc = [{"target_month": r["target_month"], "horizon_months": r.get("horizon_months"), "p50_kwh": r["p50_kwh"],
           "co2_kg_p50": _kg(r["p50_kwh"], ef, 1), "co2_kg_lower": _kg(r.get("interval_lo_kwh"), ef, 1),
           "co2_kg_upper": _kg(r.get("interval_hi_kwh"), ef, 1)} for r in forecast_rows]
    scope = ("the 6 individually metered Main-campus chargers only" if campus == "MAIN"
             else "SAN EV-labelled feeders (scope unverified)")
    return {
        "title": TITLE, "formula": FORMULA, "factor": factor_block(settings_values, site_kind="KU"),
        "historical": {"category": "HISTORICAL_ESTIMATED", "label": "Historical estimated emissions",
                       "basis": f"Measured MONTHLY Facilities energy ({scope}) × factor. Monthly only — no hourly values exist.",
                       "monthly": [{"month": x["month"], "kwh": x["kwh"], "co2_kg": x["co2_kg"]} for x in series], "unit": "kg CO₂e per month"},
        "forecast": {"category": "FORECAST_ESTIMATED", "label": "Forecasted estimated emissions",
                     "basis": "Forecast monthly energy (P50 and 80 % interval) of the current KU forecast × factor (estimated, not measured).",
                     "months": fc, "unit": "kg CO₂e per month", "note": forecast_note},
        "scenario": _scenario_block(outlook),
        "limitations": LIMITATIONS,
    }


def _scenario_block(outlook: Optional[dict[str, Any]]) -> dict[str, Any]:
    base = {"category": "SCENARIO_PROJECTED", "label": "Projected scenario emissions",
            "basis": "Annual energy of your saved EV growth scenario × factor (optionally with a declared yearly factor change). "
                     "Driven by assumptions; not a forecast.", "unit": "tonnes CO₂e per year"}
    if not outlook or outlook.get("error") or not outlook.get("co2_by_year"):
        return {**base, "available": False,
                "reason": (outlook or {}).get("error") or "No saved EV growth scenario yet (Insights → EV growth outlook)."}
    return {**base, "available": True, "scenario_name": outlook.get("name"), "years": outlook["co2_by_year"]}

"""EV Growth & Infrastructure Outlook — pure scenario engine (no database, no I/O).

A long-term PLANNING method, separate from operational forecasting. It never uses the +1/+6/+24 h forecasts.

Model (one value per scenario per planning year t = 1..H):
  activity  A_t = N_t · p_t · s_t · e_t                     kWh per operating day
            N fleet (vehicles), p on-site charging participation (fraction),
            s sessions per participating vehicle per operating day, e kWh per session
  energy    anchored:   E_t = E_base · A_t / A_0             kWh per year (today's EVs counted once)
            bottom-up:  E_t = A_t · D                        kWh per year (D operating days per year)
  load      typical-day energy  E_typ = E_t / (D − P + ρ·P)  (P peak days, ρ design-day factor; Σ days = E_t)
            design hour         H_t = ρ · E_typ · φ_max      kWh in one hour (= average kW over that hour)
  capacity  C(x) = min(a · (K + x·P_add), F − B) · 1 h       kWh per hour
  pressure  H_t / C(x)                                       > 1 means the design hour cannot be served
  utilization  E_t / (C(x) · H_op · D)                       energy over the capacity available in operating periods
  unserved  (D − P)·Σ_h max(0, E_typ·φ_h − C) + P·Σ_h max(0, ρ·E_typ·φ_h − C)     kWh per year
  cost      E_t · tariff (AED); demand charge only with a compatible convention (see below)
  CO2       E_t · EF · (1 + c)^t (kg CO2e)

Scenario weights are operator assumptions, not probabilities. Results are CONDITIONAL planning results;
the decision is MONITOR, EXPAND_CONDITIONAL or ABSTAIN — never an operationally validated INVEST.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from typing import Any, Optional

from app.team2_planning import cvar
from app.wording import n_of

KEYS = ("low", "base", "high")
LABELS = {"low": "Low", "base": "Baseline", "high": "High"}
CONDITIONAL_LABEL = ("CONDITIONAL PLANNING RESULT — based on operator-declared scenarios. Scenario weights are assumptions, "
                     "not probabilities. Not an operationally validated investment recommendation.")
SEPARATION_NOTE = ("Long-term outlook from adoption assumptions. It does not use the +1 h / +6 h / +24 h operational forecasts, "
                   "which describe individual hours and cannot be extended to years.")


class OutlookError(ValueError):
    pass


# ----------------------------------------------------------------------------- validation
def _num(d: dict, k: str, lo: float, hi: float, *, required: bool = True, integer: bool = False, default=None):
    v = d.get(k, default)
    if v is None or v == "":
        if required:
            raise OutlookError(f"{k} is required")
        return None
    try:
        v = int(v) if integer else float(v)
    except (TypeError, ValueError):
        raise OutlookError(f"{k} must be a number")
    if v != v or v < lo or v > hi:
        raise OutlookError(f"{k} must be between {lo} and {hi}")
    return v


def validate(raw: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    """Normalise a scenario. Missing optional blocks get explicit None (never invented values)."""
    r = copy.deepcopy(raw or {})
    out: dict[str, Any] = {"name": str(r.get("name") or "Untitled scenario")[:160], "is_example": bool(r.get("is_example"))}
    out["horizon_years"] = _num(r, "horizon_years", 1, 15, integer=True, default=10)
    out["start_year"] = _num(r, "start_year", 2000, 2100, integer=True, default=ctx.get("default_start_year"))

    b = r.get("baseline") or {}
    mode = (b.get("mode") or "MEASURED").upper()
    if mode not in ("MEASURED", "DECLARED", "BOTTOM_UP"):
        raise OutlookError("baseline.mode must be MEASURED, DECLARED or BOTTOM_UP")
    out["baseline"] = {"mode": mode,
                       "declared_annual_kwh": _num(b, "declared_annual_kwh", 1, 1e10, required=mode == "DECLARED"),
                       "declared_source": (str(b.get("declared_source") or "").strip()[:240] or None),
                       "scope_share": _num(b, "scope_share", 0.01, 1.0, required=False),
                       "reconciliation_tolerance": _num(b, "reconciliation_tolerance", 0.01, 1.0, default=0.25)}
    if mode == "DECLARED" and not out["baseline"]["declared_source"]:
        raise OutlookError("A declared baseline needs a source (e.g. utility bills 2025).")

    c = r.get("current") or {}
    out["current"] = {"fleet_vehicles": _num(c, "fleet_vehicles", 0.0, 1e7),
                      "participation": _num(c, "participation", 0.0, 1.0),
                      "sessions_per_vehicle_day": _num(c, "sessions_per_vehicle_day", 0.0, 10.0),
                      "kwh_per_session": _num(c, "kwh_per_session", 0.0, 500.0),
                      "operating_days_per_year": _num(c, "operating_days_per_year", 1, 366, integer=True),
                      "source": (str(c.get("source") or "").strip()[:240] or "Operator-declared")}
    if out["current"]["fleet_vehicles"] * out["current"]["participation"] * out["current"]["sessions_per_vehicle_day"] * out["current"]["kwh_per_session"] <= 0:
        raise OutlookError("Today's fleet, participation, sessions and energy per session must all be above zero.")

    sc = r.get("scenarios") or {}
    out["scenarios"] = {}
    for k in KEYS:
        s = sc.get(k) or {}
        ms = []
        for m in s.get("fleet_milestones") or []:
            ms.append({"year": _num(m, "year", out["start_year"] + 1, out["start_year"] + 15, integer=True),
                       "vehicles": _num(m, "vehicles", 0.0, 1e7)})
        g = _num(s, "fleet_growth_pct_per_year", -50.0, 200.0, required=not ms)
        out["scenarios"][k] = {
            "fleet_growth_pct_per_year": g, "fleet_milestones": sorted(ms, key=lambda m: m["year"]),
            "participation_end": _num(s, "participation_end", 0.0, 1.0, default=out["current"]["participation"]),
            "sessions_per_vehicle_day_end": _num(s, "sessions_per_vehicle_day_end", 0.0, 10.0, default=out["current"]["sessions_per_vehicle_day"]),
            "kwh_per_session_end": _num(s, "kwh_per_session_end", 0.0, 500.0, default=out["current"]["kwh_per_session"]),
            "note": (str(s.get("note") or "").strip()[:240] or None)}
    w = r.get("weights") or {}
    weights = {k: _num(w, k, 0.0, 1.0, default={"low": 0.25, "base": 0.5, "high": 0.25}[k]) for k in KEYS}
    if abs(sum(weights.values()) - 1.0) > 1e-6:
        raise OutlookError("Scenario weights must add up to 1.")
    out["weights"] = weights
    out["weights_declared"] = bool(r.get("weights"))

    ld = r.get("load") or {}
    pmode = (ld.get("profile_mode") or ("DERIVED" if ctx.get("derived_profile") else "UNKNOWN")).upper()
    if pmode not in ("DERIVED", "HYPOTHETICAL", "UNKNOWN"):
        raise OutlookError("load.profile_mode must be DERIVED, HYPOTHETICAL or UNKNOWN")
    shares = None
    if pmode == "DERIVED":
        if not ctx.get("derived_profile"):
            raise OutlookError("No profile can be derived from this context's data; choose HYPOTHETICAL or UNKNOWN.")
        shares = list(ctx["derived_profile"]["shares"])
    elif pmode == "HYPOTHETICAL":
        shares = ld.get("hourly_shares")
        if not isinstance(shares, list) or len(shares) != 24:
            raise OutlookError("A hypothetical profile needs 24 hourly shares.")
        try:
            shares = [float(x) for x in shares]
        except (TypeError, ValueError):
            raise OutlookError("Hourly shares must be numbers.")
        if any(x < 0 for x in shares) or sum(shares) <= 0:
            raise OutlookError("Hourly shares must be non-negative and not all zero.")
        tot = sum(shares)
        shares = [x / tot for x in shares]
    dd_default = (ctx.get("derived_profile") or {}).get("design_day_factor_suggested") if pmode == "DERIVED" else None
    out["load"] = {"profile_mode": pmode, "hourly_shares": shares,
                   "design_day_factor": _num(ld, "design_day_factor", 1.0, 5.0, default=dd_default or 1.0),
                   "design_day_factor_source": "derived from observed daily totals" if (pmode == "DERIVED" and ld.get("design_day_factor") is None and dd_default) else "operator-declared",
                   "peak_days_per_year": _num(ld, "peak_days_per_year", 0, 366, integer=True, default=0),
                   "pressure_threshold": _num(ld, "pressure_threshold", 0.3, 1.0, default=0.8)}
    if out["load"]["peak_days_per_year"] >= out["current"]["operating_days_per_year"]:
        raise OutlookError("peak_days_per_year must be fewer than operating days per year.")

    cap_def = ctx.get("capacity_defaults") or {}
    cp = {**cap_def, **(r.get("capacity") or {})}
    out["capacity"] = {"existing_kw": _num(cp, "existing_kw", 0.0, 1e6),
                       "existing_chargers": _num(cp, "existing_chargers", 0, 10000, integer=True),
                       "availability": _num(cp, "availability", 0.05, 1.0, default=1.0),
                       "added_charger_kw": _num(cp, "added_charger_kw", 0.1, 1000.0),
                       "max_additional_chargers": _num(cp, "max_additional_chargers", 0, 200, integer=True, default=10),
                       "electrical_limit_kw": _num(cp, "electrical_limit_kw", 0.1, 1e6, required=False),
                       "base_load_kw": _num(cp, "base_load_kw", 0.0, 1e6, required=False),
                       "source": str(cp.get("source") or "Operator-declared")[:240]}
    co = r.get("costs") or {}
    out["costs"] = {k: _num(co, k, lo, hi, required=False, integer=k in ("asset_life_years", "lead_time_months"))
                    for k, lo, hi in (("capex_per_charger_aed", 0, 1e8), ("install_per_charger_aed", 0, 1e8),
                                      ("opex_per_charger_year_aed", 0, 1e7), ("discount_rate", 0, 0.5),
                                      ("asset_life_years", 1, 40), ("lead_time_months", 0, 60),
                                      ("unserved_penalty_aed_per_kwh", 0, 1e4))}
    out["costs"]["source"] = str(co.get("source") or "Operator-declared (illustrative until quoted)")[:240]
    out["emissions_change_pct_per_year"] = _num(r, "emissions_change_pct_per_year", -30.0, 30.0, default=0.0)
    rk = r.get("risk") or {}
    out["risk"] = {"cvar_alpha": _num(rk, "cvar_alpha", 0.5, 0.99, default=0.9), "risk_weight": _num(rk, "risk_weight", 0.0, 10.0, default=0.5)}
    out["sensitivity_pct"] = _num(r, "sensitivity_pct", 1.0, 80.0, default=20.0)
    return out


def checksum(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


# ----------------------------------------------------------------------------- building blocks
def crf(rate: float, years: int) -> float:
    if rate <= 0:
        return 1.0 / years
    g = (1 + rate) ** years
    return rate * g / (g - 1)


def fleet_path(current: float, sc: dict, start: int, horizon: int) -> list[float]:
    if sc["fleet_milestones"]:
        pts = [(start, current)] + [(m["year"], m["vehicles"]) for m in sc["fleet_milestones"]]
        out = []
        for t in range(1, horizon + 1):
            y = start + t
            if y >= pts[-1][0]:
                out.append(pts[-1][1])
                continue
            for (y0, v0), (y1, v1) in zip(pts, pts[1:]):
                if y0 <= y <= y1:
                    out.append(v0 + (v1 - v0) * (y - y0) / (y1 - y0))
                    break
        return out
    g = sc["fleet_growth_pct_per_year"] / 100.0
    return [current * (1 + g) ** t for t in range(1, horizon + 1)]


def linear(v0: float, v_end: float, horizon: int) -> list[float]:
    return [v0 + (v_end - v0) * t / horizon for t in range(1, horizon + 1)]


def capacity_kwh(cap: dict, added: int) -> float:
    usable = cap["availability"] * (cap["existing_kw"] + added * cap["added_charger_kw"])
    if cap["electrical_limit_kw"] is not None:
        usable = min(usable, max(0.0, cap["electrical_limit_kw"] - (cap["base_load_kw"] or 0.0)))
    return usable * 1.0


def feasible(cap: dict, added: int) -> tuple[bool, Optional[str]]:
    if cap["electrical_limit_kw"] is None:
        return True, None
    load = cap["existing_kw"] + added * cap["added_charger_kw"] + (cap["base_load_kw"] or 0.0)
    if load <= cap["electrical_limit_kw"] + 1e-9:
        return True, None
    return False, f"nameplate {cap['existing_kw'] + added * cap['added_charger_kw']:g} kW + base load {cap['base_load_kw'] or 0:g} kW exceeds the {cap['electrical_limit_kw']:g} kW electrical limit"


def day_split(E: float, D: int, P: int, rho: float) -> float:
    """Typical-day energy so that (D − P) typical days + P design days (ρ × typical) add up to E."""
    return E / ((D - P) + rho * P)


def unserved(E: float, D: int, P: int, rho: float, shares: list[float], C: float) -> float:
    typ = day_split(E, D, P, rho)
    u_typ = sum(max(0.0, typ * s - C) for s in shares)
    u_pk = sum(max(0.0, rho * typ * s - C) for s in shares)
    return (D - P) * u_typ + P * u_pk


# ----------------------------------------------------------------------------- evaluation
def evaluate(raw: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    s = validate(raw, ctx)
    st = ctx["settings"]
    H, start = s["horizon_years"], s["start_year"]
    D = s["current"]["operating_days_per_year"]
    cur = s["current"]
    A0 = cur["fleet_vehicles"] * cur["participation"] * cur["sessions_per_vehicle_day"] * cur["kwh_per_session"]
    implied = A0 * D
    warnings: list[str] = []
    blockers: list[str] = []
    flags: list[str] = []

    # --- baseline & reconciliation
    mb = ctx.get("measured_baseline") or {"status": "UNAVAILABLE", "annual_kwh": None}
    bl = s["baseline"]
    base_status, E_base, note = None, None, None
    if bl["mode"] == "MEASURED":
        if mb.get("annual_kwh") is None or mb.get("status") == "UNAVAILABLE":
            blockers.append("No measured annual baseline is available; declare one (with its source) or use bottom-up mode.")
            base_status = "UNAVAILABLE"
        else:
            E_base = mb["annual_kwh"] / (bl["scope_share"] or 1.0)
            base_status = mb["status"]                  # MEASURED | PROVISIONAL
            note = mb.get("note")
            if bl["scope_share"]:
                note = (note or "") + f" Scaled to the whole organisation with a declared measured share of {bl['scope_share']:.0%}."
    elif bl["mode"] == "DECLARED":
        E_base, base_status, note = bl["declared_annual_kwh"], "DECLARED", f"Operator-declared baseline · {bl['declared_source']}"
    else:
        E_base, base_status, note = implied, "UNANCHORED", "Bottom-up from the declared drivers; not reconciled with observed energy."
    recon = {"implied_annual_kwh": round(implied, 1), "baseline_annual_kwh": None if E_base is None else round(E_base, 1),
             "ratio": None, "tolerance": bl["reconciliation_tolerance"], "status": "NOT_APPLICABLE", "message": None}
    if E_base and bl["mode"] != "BOTTOM_UP":
        ratio = implied / E_base
        recon["ratio"] = round(ratio, 4)
        if abs(ratio - 1) <= bl["reconciliation_tolerance"]:
            recon["status"] = "RECONCILED"
            recon["message"] = (f"Today's declared drivers imply {implied:,.0f} kWh/yr vs a {E_base:,.0f} kWh/yr baseline "
                                f"({ratio - 1:+.0%}, within ±{bl['reconciliation_tolerance']:.0%}). Projections scale the baseline by the change in activity.")
        else:
            recon["status"] = "MISMATCH"
            recon["message"] = (f"Your assumptions imply {implied:,.0f} kWh/yr but the baseline is {E_base:,.0f} kWh/yr ({ratio - 1:+.0%}). "
                                "Review fleet, participation, sessions or energy per session. Inputs are NOT rescaled automatically.")
            blockers.append("Declared drivers do not reconcile with the baseline (see reconciliation).")
    anchored = E_base is not None and bl["mode"] != "BOTTOM_UP" and recon["status"] == "RECONCILED"
    projection_basis = ("ANCHORED" if anchored else
                        "BOTTOM_UP_UNRECONCILED" if recon["status"] == "MISMATCH" else "BOTTOM_UP")
    if recon["status"] == "RECONCILED":
        recon["calibration_factor"] = round(E_base / implied, 4)
    if base_status == "PROVISIONAL":
        warnings.append("Baseline is PROVISIONAL: " + (mb.get("note") or "less than a full year of observations; seasonality not covered."))

    # --- scenario paths
    shares = s["load"]["hourly_shares"]
    P, rho, thr = s["load"]["peak_days_per_year"], s["load"]["design_day_factor"], s["load"]["pressure_threshold"]
    cap = s["capacity"]
    win = (st["operating_start_hour"], st["operating_end_hour"])
    H_op = _op_hours(*win)
    if shares is not None and H_op < 24:
        outside = sum(sh for h, sh in enumerate(shares) if not _in_window(h, *win))
        if outside > 0.01:
            warnings.append(f"{outside:.0%} of the load profile falls outside the operating window; utilization treats all energy as delivered in operating hours.")
    C0 = capacity_kwh(cap, 0)
    ok0, why0 = feasible(cap, 0)
    if not ok0:
        warnings.append("Existing chargers already exceed the declared electrical limit: " + why0)
    if cap["electrical_limit_kw"] is None:
        flags.append("ELECTRICAL_LIMIT_UNKNOWN")
    ef0, efc = st["emission_factor_kg_per_kwh"], s["emissions_change_pct_per_year"] / 100.0
    tariff = st.get("tariff_aed_per_kwh")
    dc_ok = (st.get("demand_charge_aed_per_kw_month") is not None and st.get("demand_charge_basis") == "HOURLY_AVERAGE_KW"
             and shares is not None)
    dc_reason = ("Not set." if st.get("demand_charge_aed_per_kw_month") is None else
                 "Load profile unknown — no compatible peak estimate." if shares is None else
                 None if dc_ok else "Utility measures peak over a shorter interval than the hourly estimate; not applied.")

    def path(sk: str, sc: dict) -> dict[str, Any]:
        N = fleet_path(cur["fleet_vehicles"], sc, start, H)
        p = linear(cur["participation"], sc["participation_end"], H)
        ss = linear(cur["sessions_per_vehicle_day"], sc["sessions_per_vehicle_day_end"], H)
        e = linear(cur["kwh_per_session"], sc["kwh_per_session_end"], H)
        rows = []
        for t in range(H):
            A = N[t] * p[t] * ss[t] * e[t]
            E = (E_base * A / A0) if anchored else A * D
            row = {"year": start + t + 1, "fleet_vehicles": round(N[t], 2), "participation": round(p[t], 4),
                   "sessions_per_vehicle_day": round(ss[t], 4), "kwh_per_session": round(e[t], 3),
                   "annual_kwh": round(E, 1), "average_day_kwh": round(E / D, 2),
                   "cost_aed": None if tariff is None else round(E * tariff, 0),
                   "co2_t": round(E * ef0 * (1 + efc) ** (t + 1) / 1000.0, 3),
                   "design_hour_kwh": None, "capacity_kwh_per_hour": round(C0, 3), "capacity_pressure": None,
                   "utilization": round(E / (C0 * H_op * D), 4) if C0 > 0 else None,
                   "unserved_kwh": None, "chargers_needed": None, "demand_charge_aed_upper": None}
            if shares is not None:
                typ = day_split(E, D, P, rho)
                Hh = rho * typ * max(shares)
                row["design_hour_kwh"] = round(Hh, 3)
                row["capacity_pressure"] = round(Hh / C0, 4) if C0 > 0 else None
                row["unserved_kwh"] = round(unserved(E, D, P, rho, shares, C0), 1)
                row["chargers_needed"] = chargers_needed(cap, Hh)
                if dc_ok:
                    row["demand_charge_aed_upper"] = round(Hh * st["demand_charge_aed_per_kw_month"] * 12, 0)
            rows.append(row)
        exh = next((r["year"] for r in rows if r["capacity_pressure"] is not None and r["capacity_pressure"] > thr), None)
        return {"key": sk, "label": LABELS[sk], "weight": s["weights"][sk], "rows": rows, "pressure_threshold_year": exh,
                "fleet_end": rows[-1]["fleet_vehicles"], "annual_kwh_end": rows[-1]["annual_kwh"], "note": sc.get("note")}

    paths = [path(k, s["scenarios"][k]) for k in KEYS]
    if shares is None:
        blockers.append("Capacity results need an hourly load profile (UNKNOWN). Annual energy, cost and CO₂ are still shown.")

    # --- expansion comparison
    expansion = expansion_compare(s, paths, shares, D, P, rho, cap)
    if expansion["status"] != "COMPUTED" and shares is not None:
        any_pressure = any(r["capacity_pressure"] and r["capacity_pressure"] > thr for pth in paths if pth["key"] in ("base", "high") for r in pth["rows"])
        if any_pressure:
            blockers.append(expansion["reason"])

    decision = decide(s, paths, expansion, blockers, base_status, flags, cap)
    sens = sensitivity(s, ctx, E_base if anchored else None, A0)
    E_now = E_base if anchored else implied
    now_pressure = None
    if shares is not None and C0 > 0:
        now_pressure = round(rho * day_split(E_now, D, P, rho) * max(shares) / C0, 4)

    result = {
        "label": CONDITIONAL_LABEL, "separation_note": SEPARATION_NOTE, "context_label": ctx.get("label"),
        "scenario": s, "input_checksum": checksum({"s": s, "ctx": {k: ctx.get(k) for k in ("measured_baseline", "derived_profile", "settings", "capacity_defaults")}}),
        "baseline": {"mode": bl["mode"], "status": base_status, "annual_kwh": None if E_base is None else round(E_base, 1),
                     "measured": mb, "note": note, "projection_basis": projection_basis,
                     "projection_basis_label": {"ANCHORED": "Anchored to the baseline (today's EVs counted once)",
                                                "BOTTOM_UP": "Bottom-up from declared drivers (not anchored)",
                                                "BOTTOM_UP_UNRECONCILED": "Bottom-up from declared drivers — they do NOT reconcile with the baseline (not rescaled)"}[projection_basis]},
        "reconciliation": recon,
        "capacity": {"current_kwh_per_hour": round(C0, 3), "current_pressure": now_pressure, "available_kw": round(cap["availability"] * cap["existing_kw"], 3),
                     "electrical_headroom_kw": None if cap["electrical_limit_kw"] is None else max(0.0, cap["electrical_limit_kw"] - (cap["base_load_kw"] or 0.0)),
                     "operating_hours_per_day": H_op, "existing_feasible": ok0, "source": cap["source"]},
        "load": {"profile_mode": s["load"]["profile_mode"], "peak_share": None if shares is None else round(max(shares), 4),
                 "peak_hour": None if shares is None else int(max(range(24), key=lambda h: shares[h])),
                 "design_day_factor": rho, "design_day_factor_source": s["load"]["design_day_factor_source"],
                 "peak_days_per_year": P, "pressure_threshold": thr},
        "financial": {"tariff_aed_per_kwh": tariff, "tariff_label": "Tariff not set" if tariff is None else f"{tariff:g} AED/kWh (operator-entered)",
                      "demand_charge_applied": dc_ok, "demand_charge_reason": dc_reason or "Upper bound: the design-hour peak applied to all 12 months.",
                      "emission_factor_kg_per_kwh": ef0, "emission_factor_label": ctx.get("emission_label"),
                      "emissions_change_pct_per_year": s["emissions_change_pct_per_year"]},
        "scenarios": paths, "expansion": expansion, "decision": decision, "sensitivity": sens,
        "warnings": warnings, "flags": flags,
        "units": {"annual_kwh": "kWh per year", "design_hour_kwh": "kWh in the design hour (= average kW over that hour)",
                  "capacity_kwh_per_hour": "kWh per hour", "capacity_pressure": "design-hour energy ÷ hourly capacity",
                  "utilization": "annual energy ÷ (hourly capacity × operating hours per day × operating days)",
                  "unserved_kwh": "kWh per year that the declared capacity could not deliver under the load profile",
                  "cost_aed": "AED per year at the operator tariff", "co2_t": "tonnes CO₂e per year"},
    }
    return result


def chargers_needed(cap: dict, design_hour_kwh: float) -> Optional[int]:
    """Additional chargers so the design hour fits (pressure ≤ 1), honouring the electrical limit; None if not achievable."""
    for x in range(0, 501):
        ok, _ = feasible(cap, x)
        if not ok:
            return None
        if capacity_kwh(cap, x) >= design_hour_kwh - 1e-9:
            return x
    return None


def expansion_compare(s: dict, paths: list[dict], shares: Optional[list[float]], D: int, P: int, rho: float, cap: dict) -> dict[str, Any]:
    co = s["costs"]
    needed = ["capex_per_charger_aed", "install_per_charger_aed", "opex_per_charger_year_aed", "discount_rate",
              "asset_life_years", "lead_time_months", "unserved_penalty_aed_per_kwh"]
    if shares is None:
        return {"status": "UNAVAILABLE", "reason": "Expansion comparison needs an hourly load profile.", "candidates": []}
    missing = [k for k in needed if co[k] is None]
    if missing:
        return {"status": "UNAVAILABLE", "reason": "Expansion comparison needs costs: " + ", ".join(m.replace("_", " ") for m in missing) + ".",
                "candidates": []}
    r, L, lead = co["discount_rate"], co["asset_life_years"], co["lead_time_months"]
    t_avail = 1 + math.ceil(lead / 12)
    k_ann = (co["capex_per_charger_aed"] + co["install_per_charger_aed"]) * crf(r, L) + co["opex_per_charger_year_aed"]
    disc = [1 / (1 + r) ** t for t in range(1, s["horizon_years"] + 1)]
    weights = [s["weights"][k] for k in KEYS]
    alpha, lam = s["risk"]["cvar_alpha"], s["risk"]["risk_weight"]
    C0 = capacity_kwh(cap, 0)
    cands = []
    for x in range(0, cap["max_additional_chargers"] + 1):
        ok, why = feasible(cap, x)
        cx = capacity_kwh(cap, x)
        pv_k = sum(x * k_ann * disc[t] for t in range(s["horizon_years"]) if t + 1 >= t_avail)
        by = []
        for pth in paths:
            unserved_total, pv_u = 0.0, 0.0
            for t, row in enumerate(pth["rows"]):
                C = cx if t + 1 >= t_avail else C0
                u = unserved(row["annual_kwh"], D, P, rho, shares, C)
                unserved_total += u
                pv_u += co["unserved_penalty_aed_per_kwh"] * u * disc[t]
            by.append({"key": pth["key"], "unserved_kwh_total": round(unserved_total, 1), "pv_unserved_aed": round(pv_u, 0),
                       "objective_alone_aed": round(pv_k + pv_u, 0)})
        losses = [b["pv_unserved_aed"] for b in by]
        exp_u = sum(w * l for w, l in zip(weights, losses))
        tail = cvar(losses, weights, alpha)
        cands.append({"added_chargers": x, "feasible": ok, "infeasible_reason": why, "capacity_kwh_per_hour": round(cx, 3),
                      "pv_capital_aed": round(pv_k, 0), "by_scenario": by, "expected_pv_unserved_aed": round(exp_u, 0),
                      "cvar_pv_unserved_aed": round(tail, 0), "objective_aed": round(pv_k + exp_u + lam * tail, 0)})
    feas = [c for c in cands if c["feasible"]]
    if not feas:
        return {"status": "INFEASIBLE", "reason": "No candidate satisfies the declared electrical limit.", "candidates": cands}
    best = min(feas, key=lambda c: (c["objective_aed"], c["added_chargers"]))
    per = []
    for i, k in enumerate(KEYS):
        b = min(feas, key=lambda c: (c["by_scenario"][i]["objective_alone_aed"], c["added_chargers"]))
        per.append({"key": k, "label": LABELS[k], "added_chargers": b["added_chargers"]})
    from app.site_optimizer import alpha_tail_report
    return {"status": "COMPUTED", "reason": None, "candidates": cands,
            "choice": {"added_chargers": best["added_chargers"]}, "per_scenario_choice": per,
            "tail": alpha_tail_report(weights, [b["pv_unserved_aed"] for b in best["by_scenario"]]),
            "first_year_with_added_capacity": s["start_year"] + t_avail,
            "convention": (f"Present value over {s['horizon_years']} years at {r:.1%}: added chargers cost "
                           f"(capex + installation) × CRF({r:.1%}, {L} y) + O&M = {k_ann:,.0f} AED per charger-year, from the first full year "
                           f"after the {lead}-month lead time; unserved energy × {co['unserved_penalty_aed_per_kwh']:g} AED/kWh. "
                           f"Objective = capital + Σ weight·unserved cost + λ·CVaR_{alpha:.2f} (λ = {lam:g}).")}


def decide(s, paths, expansion, blockers, base_status, flags, cap) -> dict[str, Any]:
    thr = s["load"]["pressure_threshold"]
    base = next(p for p in paths if p["key"] == "base")
    high = next(p for p in paths if p["key"] == "high")
    reasons, out_flags = [], list(flags)
    trigger = _trigger(base, thr)
    lead = s["costs"]["lead_time_months"]
    if blockers:
        return {"action": "ABSTAIN", "label": CONDITIONAL_LABEL, "reasons": blockers, "flags": out_flags,
                "robustness": None, "trigger": trigger, "procure_by_year": None}
    pressure_base = base["pressure_threshold_year"]
    pressure_high = high["pressure_threshold_year"]
    if expansion["status"] != "COMPUTED":
        if pressure_base is None and pressure_high is None:
            return {"action": "MONITOR", "label": CONDITIONAL_LABEL, "flags": out_flags, "robustness": None, "trigger": trigger, "procure_by_year": None,
                    "reasons": [f"Baseline and high scenarios stay below {thr:.0%} capacity pressure over the horizon."]}
        return {"action": "ABSTAIN", "label": CONDITIONAL_LABEL, "flags": out_flags, "robustness": None, "trigger": trigger, "procure_by_year": None,
                "reasons": [expansion["reason"]]}
    x = expansion["choice"]["added_chargers"]
    per = {p["key"]: p["added_chargers"] for p in expansion["per_scenario_choice"]}
    robust = ("ROBUST" if (x > 0 and all(v > 0 for v in per.values())) or (x == 0 and all(v == 0 for v in per.values()))
              else "ASSUMPTION_DEPENDENT")
    lead_years = math.ceil((lead or 0) / 12)
    procure_by = None if pressure_base is None else pressure_base - lead_years - 1
    if x == 0:
        reasons.append("The risk-weighted comparison prefers the current chargers over the horizon.")
        if pressure_base:
            reasons.append(f"Baseline scenario passes {thr:.0%} capacity pressure in {pressure_base}; keep monitoring against the trigger.")
        return {"action": "MONITOR", "label": CONDITIONAL_LABEL, "reasons": reasons, "flags": out_flags, "robustness": robust,
                "trigger": trigger, "procure_by_year": procure_by, "added_chargers": 0}
    reasons.append(f"The risk-weighted comparison prefers +{n_of(x, 'charger')} (per scenario: low +{per['low']}, baseline +{per['base']}, high +{per['high']}).")
    if base_status == "PROVISIONAL":
        reasons.append("Not escalated to EXPAND: the baseline is provisional (less than a year of observations). Establish a full-year baseline first.")
        return {"action": "MONITOR", "label": CONDITIONAL_LABEL, "reasons": reasons, "flags": out_flags + ["PROVISIONAL_BASELINE"],
                "robustness": robust, "trigger": trigger, "procure_by_year": procure_by, "added_chargers": x}
    first_avail = expansion["first_year_with_added_capacity"]
    urgent = pressure_base is not None and pressure_base <= first_avail
    if not urgent:
        when = (f"Baseline pressure passes {thr:.0%} in {pressure_base}; with a {lead}-month lead time, start procurement by {procure_by}."
                if pressure_base else f"Baseline scenario stays below {thr:.0%} pressure; the case for expansion rests on the high scenario.")
        reasons.append("Not yet urgent. " + when)
        return {"action": "MONITOR", "label": CONDITIONAL_LABEL, "reasons": reasons, "flags": out_flags, "robustness": robust,
                "trigger": trigger, "procure_by_year": procure_by, "added_chargers": x}
    reasons.append(f"Baseline pressure passes {thr:.0%} in {pressure_base}, no later than the first year new chargers could be in service ({first_avail}).")
    if robust == "ASSUMPTION_DEPENDENT":
        reasons.append("The preferred size differs between scenarios — verify the adoption assumptions before committing.")
    if cap["electrical_limit_kw"] is None:
        out_flags.append("ENGINEERING_REVIEW_REQUIRED")
        reasons.append("Electrical limit UNKNOWN: an engineering review must confirm supply capacity.")
    return {"action": "EXPAND_CONDITIONAL", "label": CONDITIONAL_LABEL, "reasons": reasons, "flags": out_flags, "robustness": robust,
            "trigger": trigger, "procure_by_year": procure_by, "added_chargers": x}


def _trigger(base: dict, thr: float) -> Optional[dict[str, Any]]:
    rows = base["rows"]
    prev = None
    for r in rows:
        p = r["capacity_pressure"]
        if p is not None and p > thr:
            if prev is None or prev["capacity_pressure"] is None:
                return {"year": r["year"], "fleet_vehicles": r["fleet_vehicles"], "annual_kwh": r["annual_kwh"],
                        "average_month_kwh": round(r["annual_kwh"] / 12, 0), "already_above": True,
                        "text": f"The baseline scenario is already above {thr:.0%} capacity pressure in its first projected year ({r['year']})."}
            else:
                f = (thr - prev["capacity_pressure"]) / (p - prev["capacity_pressure"])
                n = prev["fleet_vehicles"] + f * (r["fleet_vehicles"] - prev["fleet_vehicles"])
                e = prev["annual_kwh"] + f * (r["annual_kwh"] - prev["annual_kwh"])
            return {"year": r["year"], "fleet_vehicles": round(n, 1), "annual_kwh": round(e, 0), "average_month_kwh": round(e / 12, 0),
                    "already_above": False, "text": f"Re-evaluate when the fleet reaches about {n:,.0f} vehicles or charging energy reaches about {e / 12:,.0f} kWh in an average month "
                            f"(baseline scenario crosses {thr:.0%} capacity pressure in {r['year']})."}
        prev = r
    return None


def sensitivity(s: dict, ctx: dict, E_base: Optional[float], A0: float) -> list[dict[str, Any]]:
    """One-at-a-time ±pct on the baseline scenario's end-of-horizon drivers; final-year energy and pressure."""
    pct = s["sensitivity_pct"] / 100.0
    D = s["current"]["operating_days_per_year"]
    shares = s["load"]["hourly_shares"]
    cap = s["capacity"]
    C0 = capacity_kwh(cap, 0)
    H = s["horizon_years"]

    def final(sc: dict, rho: float) -> tuple[float, Optional[float]]:
        N = fleet_path(s["current"]["fleet_vehicles"], sc, s["start_year"], H)[-1]
        A = N * sc["participation_end"] * sc["sessions_per_vehicle_day_end"] * sc["kwh_per_session_end"]
        E = E_base * A / A0 if E_base is not None else A * D
        if shares is None or C0 <= 0:
            return E, None
        Hh = rho * day_split(E, D, s["load"]["peak_days_per_year"], rho) * max(shares)
        return E, Hh / C0

    base_sc = s["scenarios"]["base"]
    rho0 = s["load"]["design_day_factor"]
    e0, p0 = final(base_sc, rho0)
    out = []
    params = [("Fleet size (end of horizon)", "fleet"), ("Participation", "participation_end"),
              ("Sessions per vehicle per day", "sessions_per_vehicle_day_end"), ("Energy per session", "kwh_per_session_end")]
    if shares is not None:
        params.append(("Design-day factor", "rho"))
    for label, key in params:
        vals = []
        for sign in (-1, 1):
            sc = copy.deepcopy(base_sc)
            rho = rho0
            if key == "fleet":
                if sc["fleet_milestones"]:
                    for m in sc["fleet_milestones"]:
                        m["vehicles"] *= (1 + sign * pct)
                else:
                    end = s["current"]["fleet_vehicles"] * (1 + sc["fleet_growth_pct_per_year"] / 100) ** H * (1 + sign * pct)
                    sc["fleet_growth_pct_per_year"] = ((end / s["current"]["fleet_vehicles"]) ** (1 / H) - 1) * 100
            elif key == "rho":
                rho = max(1.0, rho0 * (1 + sign * pct))
            else:
                sc[key] = min(1.0, sc[key] * (1 + sign * pct)) if key == "participation_end" else sc[key] * (1 + sign * pct)
            vals.append(final(sc, rho))
        out.append({"parameter": label, "change_pct": s["sensitivity_pct"],
                    "annual_kwh_low": round(vals[0][0], 0), "annual_kwh_high": round(vals[1][0], 0), "annual_kwh_base": round(e0, 0),
                    "pressure_low": None if vals[0][1] is None else round(vals[0][1], 4),
                    "pressure_high": None if vals[1][1] is None else round(vals[1][1], 4),
                    "pressure_base": None if p0 is None else round(p0, 4)})
    out.sort(key=lambda r: -abs(r["annual_kwh_high"] - r["annual_kwh_low"]))
    return out


def _in_window(h: int, start: int, end: int) -> bool:
    if (start, end) == (0, 24) or start == end:
        return True
    return start <= h < end if start < end else (h >= start or h < end)


def _op_hours(start: int, end: int) -> int:
    if (start, end) == (0, 24) or start == end:
        return 24
    return end - start if start < end else 24 - start + end


def example_template(ctx: dict[str, Any]) -> dict[str, Any]:
    """Demonstration template ONLY. Generic round numbers, not any real organisation; must be replaced before use."""
    return {
        "name": "Example only — replace before use", "is_example": True, "horizon_years": 10,
        "start_year": ctx.get("default_start_year"),
        "baseline": {"mode": "BOTTOM_UP"},
        "current": {"fleet_vehicles": 50, "participation": 0.6, "sessions_per_vehicle_day": 0.4, "kwh_per_session": 15,
                    "operating_days_per_year": 300, "source": "EXAMPLE VALUES — not data about any organisation"},
        "scenarios": {"low": {"fleet_growth_pct_per_year": 5, "note": "Example"},
                      "base": {"fleet_growth_pct_per_year": 15, "note": "Example"},
                      "high": {"fleet_growth_pct_per_year": 30, "participation_end": 0.7, "note": "Example"}},
        "load": {"profile_mode": "DERIVED" if ctx.get("derived_profile") else "UNKNOWN", "peak_days_per_year": 20,
                 "design_day_factor": (ctx.get("derived_profile") or {}).get("design_day_factor_suggested") or 1.3, "pressure_threshold": 0.8},
        "capacity": {**(ctx.get("capacity_defaults") or {}), "max_additional_chargers": 6},
        "costs": {"capex_per_charger_aed": None, "install_per_charger_aed": None, "opex_per_charger_year_aed": None,
                  "discount_rate": 0.0, "asset_life_years": 8, "lead_time_months": 6, "unserved_penalty_aed_per_kwh": None,
                  "source": "Enter quoted costs to compare expansion options"},
    }

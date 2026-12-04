#!/usr/bin/env python3
"""Independent validation of the virtual-site planning outputs (v18.4.1).

Does NOT import app.site_optimizer. It re-derives every number from the SDP
manuscript equations and compares them with what the running API returns:

  * capacity       C(n)  = min(a·P·n, max(0, F − B)) · 1 h,  P = min(ports·port_kW, charger_kW)
  * design         P·n + B ≤ F                               (only when F is declared)
  * capital        (capex + install) · CRF(r, L) / 8760 per added charger, opex / 8760
  * recourse       Q_s = c_u · max(0, d_s − C) + c_e · 1[d_s > C]
  * CVaR_α(Q)      Rockafellar–Uryasev: min_t { t + Σ p_s · max(0, Q_s − t) / (1 − α) }
  * objective      K + Σ p_s Q_s + λ · CVaR_α
  * choice         argmin objective among feasible candidates (ties → fewer chargers)

and checks the stored forecasts never used future information.
Requires the backend. Writes evidence/runtime/v18_4_1/site_independent_check.json.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import requests
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get("EVISION_API_BASE", "http://127.0.0.1:8000")
ENV = {}
for line in (ROOT / ".env").read_text().splitlines():
    if "=" in line and not line.lstrip().startswith("#"):
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip().strip("\"'")

WEIGHTS = {"legacy_0.2_0.6_0.2": [0.2, 0.6, 0.2], "swanson_0.3_0.4_0.3": [0.3, 0.4, 0.3]}
RESULTS: list[tuple[str, bool, str]] = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{(' — ' + detail) if detail else ''}")


def login(org):
    r = requests.post(BASE + "/api/v1/auth/login", json={"email": ENV[f"{org}_LOGIN_EMAIL"], "password": ENV[f"{org}_LOGIN_PASSWORD"],
                                                         "organization": org}, timeout=30)
    r.raise_for_status()
    return {"Authorization": "Bearer " + r.json()["access_token"]}


H = login("OTHERCOMPANY")


def demo(horizon, overrides):
    r = requests.post(BASE + "/api/v1/site/research-demo", headers=H, json={"horizon": horizon, "overrides": overrides}, timeout=120)
    r.raise_for_status()
    return r.json()


# ---------------------------------------------------------------- independent re-derivation
def crf(r, n):
    return 1.0 / n if r == 0 else r * (1 + r) ** n / ((1 + r) ** n - 1)


def cvar_ru(losses, p, alpha):
    """Rockafellar–Uryasev; the minimiser is attained at one of the scenario losses."""
    return min(t + sum(pi * max(0.0, q - t) for q, pi in zip(losses, p)) / (1 - alpha) for t in losses)


def expected(cfg, f):
    P = min(cfg["ports_per_charger"] * cfg["port_kw"], cfg["charger_kw"])
    lo, hi = ("interval80_lower_kwh", "interval80_upper_kwh") if cfg["scenario_basis"] == "calibrated_interval" else ("p10_kwh", "p90_kwh")
    d = [f[lo], f["p50_kwh"], f[hi]]
    p = WEIGHTS[cfg["scenario_weights"]]
    F, B = cfg["electrical_limit_kw"], cfg["base_load_kw"] or 0.0
    rows = []
    for x in range(cfg["max_additional_chargers"] + 1):
        n = cfg["chargers"] + x
        cap = cfg["availability"] * P * n
        if F is not None:
            cap = min(cap, max(0.0, F - B))
        feasible = F is None or P * n + B <= F + 1e-9
        k = x * ((cfg["capex_per_charger"] + cfg["installation_per_charger"]) * crf(cfg["discount_rate"], cfg["planning_years"])
                 + cfg["opex_per_charger_year"]) / 8760.0
        Q = [cfg["unserved_penalty_per_kwh"] * max(0.0, di - cap) + cfg["overload_penalty_per_event"] * (1 if di - cap > 1e-9 else 0) for di in d]
        EQ = sum(a * b for a, b in zip(p, Q))
        CV = cvar_ru(Q, p, cfg["cvar_alpha"])
        rows.append({"x": x, "cap": cap, "feasible": feasible, "EQ": EQ, "CVaR": CV, "obj": k + EQ + cfg["risk_weight"] * CV})
    feas = [r for r in rows if r["feasible"]]
    pick = min(feas, key=lambda r: (round(r["obj"], 9), r["x"]))["x"] if feas else None
    return rows, pick


CASES = [
    ("defaults (F unknown, r = 0)", 6, {}),
    ("discount rate 8 %", 6, {"discount_rate": 0.08}),
    ("limit F = 40, B = 25 (headroom 15 kW; caps the infeasible larger options)", 24, {"electrical_limit_kw": 40, "base_load_kw": 25, "chargers": 1}),
    ("availability 0.6, 1 charger", 1, {"availability": 0.6, "chargers": 1}),
    ("raw quantiles, Swanson weights, λ = 2", 24, {"scenario_basis": "raw_quantiles", "scenario_weights": "swanson_0.3_0.4_0.3", "risk_weight": 2}),
    ("α = 0.5 (tail includes the central scenario)", 6, {"cvar_alpha": 0.5, "chargers": 1}),
    ("infeasible: F − B below one charger", 6, {"electrical_limit_kw": 5, "base_load_kw": 4}),
]


def main():
    print("Independent optimizer validation")
    for name, h, ov in CASES:
        res = demo(h, ov)
        if res.get("status") == "UNAVAILABLE":
            check(f"{name}: forecast available", False, res.get("reason", ""))
            continue
        cfg, f = res["config"], res["target"]
        mine, pick = expected(cfg, f)
        api = res["candidates"]
        worst = 0.0
        for m, a in zip(mine, api):
            worst = max(worst, abs(m["cap"] - a["hourly_capacity_kwh"]), abs(m["EQ"] - a["expected_recourse"]),
                        abs(m["CVaR"] - a["cvar_recourse"]), abs(m["obj"] - a["objective_cvar"]))
        feas_ok = all(m["feasible"] == a["feasible"] for m, a in zip(mine, api))
        api_pick = (res.get("hypothetical_choice") or {}).get("added_chargers")
        check(f"{name}: capacity, E[Q], CVaR, objective match", worst < 1e-4 and len(mine) == len(api), f"max |Δ| {worst:.2e}")
        check(f"{name}: feasibility and choice match", feas_ok and pick == api_pick, f"independent +{pick} / API +{api_pick} ({res['status']})")
        check(f"{name}: non-operational, no action", res["operational"] is False and "action" not in res)

    # α degeneracy: with 0.2/0.6/0.2 and α ≥ 0.8 the tail is just the worst scenario
    res = demo(6, {"chargers": 0})
    q = [res["candidates"][0]["scenarios"][s]["recourse_cost"] for s in ("low", "central", "high")]
    vals = {a: cvar_ru(q, [0.2, 0.6, 0.2], a) for a in (0.8, 0.9, 0.95)}
    check("CVaR at α = 0.80 / 0.90 / 0.95 identical with 3-point 0.2/0.6/0.2 weights (worst scenario)",
          max(vals.values()) - min(vals.values()) < 1e-9 and abs(vals[0.9] - max(q)) < 1e-9, str({k: round(v, 4) for k, v in vals.items()}))
    check("API flags that identical tail", res["candidates"][0]["tail"]["identical_tail"] is True)

    print("Forecast leakage (database)")
    eng = create_engine(ENV["OTHERCOMPANY_DATABASE_URL"])
    with eng.connect() as c:
        hrs = {r.timestamp_hour: r.received_at for r in c.execute(text("select timestamp_hour, received_at from team1_simulator_hours"))}
        fcs = c.execute(text("select origin, issued_at, target_hour_end, horizon_hours, training_origin, last_fit_target_iso, "
                             "last_calibration_target_iso from team1_simulator_forecasts")).fetchall()
    latest = max(hrs)
    bad_origin = [f for f in fcs if f.origin not in hrs]
    bad_issue = [f for f in fcs if f.origin in hrs and f.issued_at < hrs[f.origin]]
    bad_target = [f for f in fcs if f.target_hour_end - f.origin != timedelta(hours=f.horizon_hours)]
    bad_train = [f for f in fcs if f.training_origin > f.origin]
    bad_fit = [f for f in fcs if datetime.fromisoformat(f.last_fit_target_iso) > f.origin
               or datetime.fromisoformat(f.last_calibration_target_iso) > f.origin]
    check("Every forecast origin is a stored reading", not bad_origin, f"{len(fcs)} forecasts")
    check("Every forecast issued after its origin reading was received", not bad_issue)
    check("target = origin + horizon", not bad_target)
    check("Model trained only on data up to the origin (training_origin ≤ origin)", not bad_train)
    check("Last fitted / calibration target ≤ origin (no future targets in training)", not bad_fit)
    check("No forecast origin beyond the latest reading", all(f.origin <= latest for f in fcs), str(latest))

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"RESULT: {'PASS' if passed == len(RESULTS) else 'FAIL'} ({passed}/{len(RESULTS)})")
    out = ROOT / "evidence" / "runtime" / "v18_4_1"
    out.mkdir(parents=True, exist_ok=True)
    (out / "site_independent_check.json").write_text(json.dumps(
        {"checked_at": datetime.now().astimezone().isoformat(), "passed": passed, "total": len(RESULTS),
         "results": [{"check": n, "passed": ok, "detail": d} for n, ok, d in RESULTS]}, indent=1))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())

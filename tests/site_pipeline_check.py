"""End-to-end check of the virtual charging site pipeline against a RUNNING EVision (backend + simulator service).

    ./EVision.command start --no-xcode --no-browser
    .venv/bin/python tests/site_pipeline_check.py

Steps (v18.4 spec §10): start → two completed hours stored exactly once → forecasts update with correct issue/target
timestamps → no future exposure → earlier forecasts matched with later observations → intervals and metrics →
optimizer units, CVaR and alternatives → traceable decision → pause / service restart / recovery.
Writes evidence/runtime/v18_4_1/site_pipeline_check.json.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get("EVISION_API_BASE", "http://127.0.0.1:8000")
ENV = {}
for line in (ROOT / ".env").read_text().splitlines():
    if "=" in line and not line.lstrip().startswith("#"):
        k, v = line.split("=", 1)
        ENV[k.strip()] = v.strip().strip("\"'")

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{(' — ' + detail) if detail else ''}")
    return ok


def login(org: str) -> dict:
    r = requests.post(BASE + "/api/v1/auth/login", json={"email": ENV[f"{org}_LOGIN_EMAIL"], "password": ENV[f"{org}_LOGIN_PASSWORD"], "organization": org}, timeout=30)
    r.raise_for_status()
    return {"Authorization": "Bearer " + r.json()["access_token"]}


H = login("OTHERCOMPANY")


def get(path, **params):
    r = requests.get(BASE + path, headers=H, params=params, timeout=120)
    r.raise_for_status()
    return r.json()


def post(path, body):
    r = requests.post(BASE + path, headers=H, json=body, timeout=120)
    r.raise_for_status()
    return r.json()


def hours():
    return get("/api/v1/team1/simulator/hours", site_id="OTHERCOMPANY_MAIN", limit=5000)


def wait(predicate, timeout=180, every=1.5):
    end = time.time() + timeout
    while time.time() < end:
        v = predicate()
        if v:
            return v
        time.sleep(every)
    return None


def main() -> int:
    print("Virtual charging site — end-to-end pipeline check")
    ku = login("KU")
    check("KU login is refused by site routes (separation)", requests.get(BASE + "/api/v1/site/overview", headers=ku, timeout=30).status_code == 403)

    # 1. Simulator running, paused for a controlled test. The 24-hour forecast path needs ≥17 live hours
    #    (+7…+23 h targets come from +24 h forecasts issued earlier), so make sure 24 exist first.
    post("/api/v1/site/control", {"action": "speed", "seconds_per_hour": 2})
    post("/api/v1/site/control", {"action": "pause"})
    time.sleep(4)
    need = 24 - get("/api/v1/site/control")["live_hours"]
    if need > 0:
        post("/api/v1/site/control", {"action": "step", "steps": min(24, need)})
        wait(lambda: get("/api/v1/site/control")["pending_steps"] == 0, timeout=300)
        time.sleep(6)
    c0 = get("/api/v1/site/control")
    check("Simulator has a synthetic history", c0["history_hours"] >= 2000, f"{c0['history_hours']} history hours")
    clock0 = c0["simulated_clock"]
    n0 = len(hours())
    time.sleep(5)
    check("Paused clock does not advance", get("/api/v1/site/control")["simulated_clock"] == clock0, clock0)

    # 2–3. Two completed hours, stored exactly once
    post("/api/v1/site/control", {"action": "step", "steps": 2})
    ok = wait(lambda: len(hours()) >= n0 + 2 and get("/api/v1/site/control")["pending_steps"] == 0)
    time.sleep(6)
    rows = hours()
    new = [r for r in rows if r["timestamp_hour"] > clock0]
    t0 = datetime.fromisoformat(clock0)
    check("Exactly two new simulated hours", ok is not None and len(new) == 2, ", ".join(r["timestamp_hour"] for r in new))
    check("New hours are consecutive after the old clock",
          [datetime.fromisoformat(r["timestamp_hour"]) for r in new] == [t0 + timedelta(hours=1), t0 + timedelta(hours=2)])
    stamps = [r["timestamp_hour"] for r in rows]
    check("Every hour stored once (no duplicates)", len(stamps) == len(set(stamps)), f"{len(stamps)} rows")
    check("New hours labelled SIMULATED", all(r["data_mode"] == "SIMULATED" and not r["is_bootstrap"] for r in new))
    dup = requests.post(BASE + "/api/v1/team1/simulator/hours", headers=H, timeout=30, json={
        "site_id": "OTHERCOMPANY_MAIN", "source_id": "ALIA_LOGGER_SIMULATOR",
        "record": {"timestamp_hour": new[-1]["timestamp_hour"], "energy_kwh": new[-1]["energy_kwh"], "drift_offset": new[-1]["drift_offset"],
                   "data_kind": "SIMULATED_LOGGER_SERVICE", "data_source": "pipeline-check duplicate"}}).json()
    check("Re-sent hour is ignored as a duplicate", dup.get("validation_result") == "DUPLICATE_IGNORED")

    # 4–5. Forecast update, timestamps, no future exposure
    ov = get("/api/v1/site/overview")
    clock = ov["simulated_clock"]
    fc = ov["forecasts"]
    check("Forecast batch issued at the new clock", bool(fc) and all(f["origin"] == clock for f in fc), clock)
    check("Horizons are +1, +6 and +24 h", sorted(f["horizon_hours"] for f in fc) == [1, 6, 24])
    check("target = origin + horizon for every forecast",
          all(datetime.fromisoformat(f["target_hour_end"]) - datetime.fromisoformat(f["origin"]) == timedelta(hours=f["horizon_hours"]) for f in fc))
    latest_received = datetime.fromisoformat(ov["latest"]["received_at"])
    check("Forecast issued after the reading it uses arrived",
          all(datetime.fromisoformat(f["issued_at"]) >= latest_received for f in fc))
    check("P10 ≤ P50 ≤ P90 and calibrated interval ordered",
          all(f["p10_kwh"] <= f["p50_kwh"] <= f["p90_kwh"] and f["interval80_lower_kwh"] <= f["interval80_upper_kwh"] for f in fc))
    check("No reading exists beyond the simulated clock", max(r["timestamp_hour"] for r in hours()) == clock)
    tl = get("/api/v1/site/timeline", hours=168)
    th = tl.get("target_hours") or []
    check("Timeline shows only the individual target hours of the batch at the clock (no stitched path)",
          "path" not in tl and len(th) == 3 and all(p["origin"] == clock for p in th), f"{len(th)} target hours")
    check("Timeline marks where live updates began", tl["live_start"] is not None, str(tl["live_start"]))

    # 6–7. Earlier forecasts matched with later observations; intervals and metrics
    perf0 = get("/api/v1/site/performance")["horizons"]["1"]["all"]["n"]
    post("/api/v1/site/control", {"action": "step", "steps": 3})
    wait(lambda: get("/api/v1/site/control")["pending_steps"] == 0)
    time.sleep(6)
    perf = get("/api/v1/site/performance")
    h1 = perf["horizons"]["1"]
    check("+1 h forecasts matured into forecast-vs-actual pairs", h1["all"]["n"] >= perf0 + 3, f"{perf0} → {h1['all']['n']}")
    pr = h1["recent_pairs"][-1] if h1["recent_pairs"] else None
    check("Each pair is an earlier issue compared with a later observation",
          pr is not None and datetime.fromisoformat(pr["target_hour_end"]) - datetime.fromisoformat(pr["origin"]) == timedelta(hours=1))
    s = h1["all"]
    check("MAE, RMSE and 80% coverage computed", s["mae_kwh"] is not None and s["rmse_kwh"] >= s["mae_kwh"] and 0 <= s["coverage80"] <= 1,
          f"MAE {s['mae_kwh']} RMSE {s['rmse_kwh']} coverage {s['coverage80']}")

    # 8. Trust (adapted rule)
    tr = get("/api/v1/site/trust")
    check("Trust action is LOCAL / ABSTAIN / NOT_EVALUATED, TRANSFER not reused",
          tr["overall"] in ("LOCAL", "ABSTAIN", "NOT_EVALUATED") and tr["transfer"]["action"] == "NOT_AVAILABLE", f"{tr['overall']}: {tr['overall_reason']}")

    # 9. Target-hour awareness (operational) — never INVEST
    cfg = get("/api/v1/site/config")["values"]
    aw = get("/api/v1/site/recommendation")
    tgt = aw.get("target_hours") or []
    check("Awareness mode, one row per target hour at the clock",
          aw["mode"] == "TARGET_HOUR_AWARENESS" and sorted(t["horizon_hours"] for t in tgt) == [1, 6, 24] and all(t["origin"] == aw["simulated_clock"] for t in tgt),
          aw["simulated_clock"])
    check("Awareness action is MONITOR / ABSTAIN, never INVEST", aw["action"] in ("MONITOR", "ABSTAIN") and aw["investment_recommendation"] is None,
          f"{aw['action']} · {aw['rule']}")
    check("Trust result and final action shown separately", bool(aw.get("trust_to_action")) and aw["trust_action"] == tr["overall"], aw.get("trust_to_action"))
    check("Full-day / annual recommendation explicitly withheld", "withhold" in (aw.get("withheld") or "").lower() or "withheld" in (aw.get("withheld") or "").lower())
    P = min(cfg["ports_per_charger"] * cfg["port_kw"], cfg["charger_kw"])
    cap_expected = cfg["availability"] * P * cfg["chargers"]
    if cfg["electrical_limit_kw"] is not None:
        cap_expected = min(cap_expected, max(0.0, cfg["electrical_limit_kw"] - (cfg.get("base_load_kw") or 0.0)))
    check("Hourly capacity = min(a·P·n, F − B) × 1 h (kWh)", abs(aw["capacity"]["hourly_capacity_kwh"] - cap_expected) < 1e-3, f"{cap_expected:.3f} kWh")
    check("Shortfall per target hour = max(0, bound − capacity)",
          all(abs(t["shortfall_kwh"]["upper"] - max(0.0, t["interval80_upper_kwh"] - cap_expected)) < 1e-3 for t in tgt))

    # 10. Research demonstration (hypothetical, non-operational)
    demo = post("/api/v1/site/research-demo", {"horizon": 6, "overrides": {"chargers": 1}})
    cand = demo.get("candidates") or []
    check("Research demo is non-operational and has no action", demo["operational"] is False and "action" not in demo and demo["mode"] == "RESEARCH_DEMONSTRATION",
          demo.get("status"))
    check("Demo override did not save the configuration", get("/api/v1/site/config")["values"]["chargers"] == cfg["chargers"])
    dcfg = demo["config"]
    Pd = min(dcfg["ports_per_charger"] * dcfg["port_kw"], dcfg["charger_kw"])
    def capn(n):
        c = dcfg["availability"] * Pd * n
        return c if dcfg["electrical_limit_kw"] is None else min(c, max(0.0, dcfg["electrical_limit_kw"] - (dcfg.get("base_load_kw") or 0.0)))
    check("Demo candidate capacities follow min(a·P·n, F − B)", cand and all(abs(c["hourly_capacity_kwh"] - capn(c["total_chargers"])) < 1e-3 for c in cand))
    check("CVaR ≥ expected recourse for every candidate", all(c["cvar_recourse"] + 1e-6 >= c["expected_recourse"] for c in cand))
    check("Objective = K + E[Q] + λ·CVaR",
          all(abs(c["objective_cvar"] - (c["capital_cost"] + c["opex_cost"] + c["expected_recourse"] + dcfg["risk_weight"] * c["cvar_recourse"])) < 1e-4 for c in cand))
    sens = demo.get("sensitivity") or []
    alpha_rows = [r for r in sens if r["variant"].startswith("α")]
    tail_ident = (demo.get("tail") or {}).get("identical_tail")
    check("Identical CVaR tails are reported once, not as separate α results",
          (tail_ident and len(alpha_rows) == 1 and alpha_rows[0]["identical"]) or (not tail_ident and len(alpha_rows) == 3), f"identical_tail={tail_ident}")
    inf = post("/api/v1/site/research-demo", {"horizon": 6, "overrides": {"electrical_limit_kw": 5, "base_load_kw": 4, "charger_kw": 7.2, "port_kw": 7.2}})
    check("Electrical limit + base load can make every candidate infeasible", inf["status"] == "INFEASIBLE", inf.get("reason"))
    bad = requests.post(BASE + "/api/v1/site/research-demo", headers=H, json={"horizon": 6, "overrides": {"availability": 5}}, timeout=30)
    check("Invalid assumption rejected (422)", bad.status_code == 422)

    # 11. Traceable records
    ra = post("/api/v1/site/awareness/record", {})
    rd = post("/api/v1/site/research-demo", {"horizon": 1, "record": True})
    d = get("/api/v1/site/decisions")
    ids = {x["decision_run_id"]: x for x in d}
    check("Awareness and demo runs recorded with scenario ID, checksum, mode",
          ra["decision_run_id"] in ids and rd["decision_run_id"] in ids and len(ids[ra["decision_run_id"]]["input_checksum"]) == 64
          and ids[rd["decision_run_id"]]["operational"] is False and ids[ra["decision_run_id"]]["mode"] == "TARGET_HOUR_AWARENESS",
          f"{ra['scenario_id']} / {rd['scenario_id']}")
    check("Recorded awareness uses the three forecasts issued at the clock", len(ra["forecast_ids"]) == 3)
    check("Removed stitched-day endpoints are gone", requests.post(BASE + "/api/v1/site/optimize", headers=H, json={}, timeout=30).status_code in (404, 405))

    # 12. KU cannot read External Research simulator data through legacy routes
    for path in ("/api/v1/team1/simulator/summary", "/api/v1/team1/simulator/hours", "/api/v1/team1/simulator/forecasts",
                 "/api/v1/team1/simulator/evaluation"):
        code = requests.get(BASE + path, headers=ku, timeout=30).status_code
        check(f"KU token refused on {path}", code == 403, str(code))

    # 13. Service restart and recovery
    before = get("/api/v1/site/control")
    subprocess.run([str(ROOT / "EVision.command"), "restart", "--no-xcode", "--no-browser"], cwd=ROOT, capture_output=True, timeout=300)
    H.update(login("OTHERCOMPANY"))
    time.sleep(8)
    after = get("/api/v1/site/control")
    check("After restart: same clock, still paused", after["simulated_clock"] == before["simulated_clock"] and after["status"] == "PAUSED",
          after["simulated_clock"])
    stamps = [r["timestamp_hour"] for r in hours()]
    check("After restart: no duplicate hours", len(stamps) == len(set(stamps)))
    post("/api/v1/site/control", {"action": "step", "steps": 1})
    ok = wait(lambda: get("/api/v1/site/control")["simulated_clock"] > after["simulated_clock"])
    check("After restart: stepping resumes from the same hour", ok is not None,
          f"{after['simulated_clock']} → {get('/api/v1/site/control')['simulated_clock']}")

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"RESULT: {'PASS' if passed == len(RESULTS) else 'FAIL'} ({passed}/{len(RESULTS)})")
    out = ROOT / "evidence" / "runtime" / "v18_4_1"
    out.mkdir(parents=True, exist_ok=True)
    (out / "site_pipeline_check.json").write_text(json.dumps(
        {"checked_at": datetime.now().astimezone().isoformat(), "passed": passed, "total": len(RESULTS),
         "results": [{"check": n, "passed": ok, "detail": dt} for n, ok, dt in RESULTS]}, indent=1))
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())

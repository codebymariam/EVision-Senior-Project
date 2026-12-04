#!/usr/bin/env python3
"""Demo C — simulator path: completed hour -> validation -> PostgreSQL ->
forecast + calibrated interval -> emissions proxy -> API (-> iPad refresh).

Runs the Team 2 simulator service in bounded mode twice (two new completed
hours each), checks exact target-hour joins, duplicate protection on restart,
quarantine of invalid readings, and a visible forecast failure + recovery.
Writes evidence/runtime/demo_simulator.json.

Stop any continuously running simulator service before running this demo.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "simulator"))
from _api_client import PROJECT_ROOT, Api, Checks, save_evidence  # noqa: E402

PY = sys.executable
SERVICE = [PY, str(PROJECT_ROOT / "simulator" / "team1_simulator_service.py"), "--organization", "OTHERCOMPANY"]


def utc(text):
    return datetime.fromisoformat(text).astimezone(timezone.utc)


def service(*extra) -> str:
    completed = subprocess.run(SERVICE + list(extra), capture_output=True, text=True, timeout=900)
    return completed.stdout + completed.stderr


def main() -> int:
    api = Api()
    checks = Checks()
    evidence = {}
    print("Demo C: Simulator (SIMULATED DATA — UPDATING LIVE)")
    boot_log = service("--bootstrap-only")
    before = api.ok(api.get("/api/v1/team1/simulator/summary"))
    checks.check("Summary is labelled SIMULATED DATA — UPDATING LIVE", before["display_label"] == "SIMULATED DATA — UPDATING LIVE")
    start_reading = before["latest_reading"]
    start_forecasts = before["latest_forecasts"]
    start_count, start_fc_count = before["readings_count"], before["forecasts_count"]
    print(f"  start: latest simulated hour {start_reading['timestamp_hour']} = {start_reading['energy_kwh']} kWh; "
          f"{start_count} hours, {start_fc_count} forecasts")
    h1_before = next(f for f in start_forecasts if f["horizon_hours"] == 1)

    log = service("--max-hours", "2", "--tick-seconds", "2")
    after = api.ok(api.get("/api/v1/team1/simulator/summary"))
    hours = api.ok(api.get("/api/v1/team1/simulator/hours", limit=3))
    new_hours = [h for h in hours if utc(h["timestamp_hour"]) > utc(start_reading["timestamp_hour"])]
    checks.check("Two new completed simulated hours were ingested and ACCEPTED", len(new_hours) == 2 and after["readings_count"] == start_count + 2,
                 ", ".join(f"{h['timestamp_hour']}={h['energy_kwh']} kWh" for h in new_hours))
    checks.check("New hours are consecutive completed-hour interval ends",
                 len(new_hours) == 2 and utc(new_hours[0]["timestamp_hour"]) == utc(start_reading["timestamp_hour"]) + timedelta(hours=1)
                 and utc(new_hours[1]["timestamp_hour"]) == utc(start_reading["timestamp_hour"]) + timedelta(hours=2))
    checks.check("One forecast batch (1h/6h/24h) per new hour", after["forecasts_count"] == start_fc_count + 6,
                 f"{start_fc_count} -> {after['forecasts_count']}")
    latest_fc = after["latest_forecasts"]
    checks.check("Latest forecasts originate at the latest simulated hour", after["forecast_matches_latest_reading"])
    checks.check("Issue time advanced (no old forecast presented as new)",
                 utc(latest_fc[0]["issued_at"]) > utc(h1_before["issued_at"]))
    for forecast in latest_fc:
        target_ok = utc(forecast["target_hour_end"]) == utc(forecast["origin"]) + timedelta(hours=forecast["horizon_hours"])
        emissions_ok = abs(forecast["emissions_proxy"]["p50_kg_co2"] - forecast["p50_kwh"] * 0.243) < 1e-9 and \
            abs(forecast["emissions_proxy"]["interval80_upper_kg_co2"] - forecast["interval80_upper_kwh"] * 0.243) < 1e-9
        checks.check(f"+{forecast['horizon_hours']}h targets one hour at origin + {forecast['horizon_hours']} h; emissions = kWh x 0.243",
                     target_ok and emissions_ok,
                     f"target {forecast['target_hour_end']} P50 {forecast['p50_kwh']:.2f} kWh [{forecast['interval80_lower_kwh']:.2f}–{forecast['interval80_upper_kwh']:.2f}] -> {forecast['emissions_proxy']['p50_kg_co2']:.3f} kg CO2")
        checks.check(f"+{forecast['horizon_hours']}h P50 distinct from calibrated interval", forecast["interval80_lower_kwh"] <= forecast["p10_kwh"] <= forecast["p50_kwh"] <= forecast["p90_kwh"] <= forecast["interval80_upper_kwh"])

    series = api.ok(api.get("/api/v1/research/simulator/series", horizon=1, lookback_hours=12))
    target = utc(h1_before["target_hour_end"])
    point = next((p for p in series["forecast_points"] if utc(p["target_hour_end"]) == target), None)
    observed = next((o for o in series["observed"] if utc(o["timestamp_hour"]) == target), None)
    checks.check("The pre-existing +1h forecast now joins the simulated observation at the SAME target hour",
                 point is not None and observed is not None and point["matched"] and abs(point["observed"] - observed["energy_kwh"]) < 1e-12,
                 f"target {h1_before['target_hour_end']}: forecast {point['p50']:.2f} kWh vs simulated observed {observed['energy_kwh']:.2f} kWh, error {point['error']:+.2f} kWh" if point and observed and point["matched"] else "")
    future = [p for p in series["forecast_points"] if p["is_future_target"]]
    checks.check("Newer forecast points remain ahead of the observed line", len(future) >= 1)
    checks.check("Series labels say 'Simulated observed', never 'Actual'/'Measured'", series["observed_label"] == "Simulated observed")
    evidence["after_two_hours"] = {"summary": after, "series_h1": series, "service_log": log[-3000:]}

    restart_log = service("--bootstrap-only")
    restart = api.ok(api.get("/api/v1/team1/simulator/summary"))
    checks.check("Restart/catch-up does not duplicate readings or forecasts",
                 restart["readings_count"] == after["readings_count"] and restart["forecasts_count"] == after["forecasts_count"],
                 "Bootstrap: " + next((line.split("INFO ")[-1] for line in restart_log.splitlines() if "Bootstrap" in line), ""))
    checks.check("Restart reports the persisted issue time (not a fresh one)",
                 restart["service"]["last_successful_update_at"] == after["latest_forecasts"][0]["issued_at"]
                 or utc(restart["service"]["last_successful_update_at"]) == utc(after["latest_forecasts"][0]["issued_at"]))

    import simulator_fault_injector  # noqa: E402
    faults = simulator_fault_injector.run(api)
    post_fault = api.ok(api.get("/api/v1/team1/simulator/summary"))
    by_case = {item["case"]: item for item in faults}
    for case in ("negative energy", "implausible energy", "timestamp without UTC offset", "not a completed-hour boundary",
                 "late / replayed timestamp", "conflicting duplicate of latest hour"):
        checks.check(f"Invalid reading quarantined: {case}", by_case[case]["result"] == "QUARANTINED", str(by_case[case]["reasons"]))
    checks.check("Identical duplicate ignored (idempotent)", by_case["identical duplicate (must be ignored)"]["result"] == "DUPLICATE_IGNORED")
    checks.check("Quarantined readings never enter accepted history", post_fault["readings_count"] == restart["readings_count"])
    quarantine = api.ok(api.get("/api/v1/research/simulator/quarantine"))
    alerts = api.ok(api.get("/api/v1/alerts", limit=50))
    checks.check("Quarantine creates security/data-quality alerts", any(a["alert_type"].startswith("SIMULATOR_") for a in alerts))
    evidence["faults"] = {"results": faults, "quarantine": quarantine[:10]}

    failure_log = service("--max-hours", "1", "--tick-seconds", "2", "--fail-forecast-once")
    failed = api.ok(api.get("/api/v1/team1/simulator/summary"))
    system = api.ok(api.get("/api/v1/research/alerts/system"))
    checks.check("Forecast failure is visible (service ERROR, warning shown)", failed["service"]["service_status"] == "ERROR" and failed["warning"],
                 failed["warning"])
    checks.check("Latest hour has no forecast and the old one is not shown as fresh", not failed["forecast_matches_latest_reading"])
    checks.check("System alerts include the forecasting failure", any(a["category"] == "Forecasting" for a in system["alerts"]),
                 "; ".join(a["title"] for a in system["alerts"]))
    recover_log = service("--max-hours", "1", "--tick-seconds", "2")
    recovered = api.ok(api.get("/api/v1/team1/simulator/summary"))
    checks.check("Service recovers on the next completed hour", recovered["forecast_matches_latest_reading"] and recovered["service"]["service_status"] == "STOPPED")
    evidence["failure"] = {"summary_after_failure": failed, "system_alerts": system, "log": failure_log[-2000:], "recovery_log": recover_log[-2000:]}

    run = api.ok(api.post("/api/v1/research/planning/runs", {
        "dataset_id": "SIMULATOR", "simulator": {"horizon_hours": 1},
        "infrastructure_profile_id": "RESEARCH_SCENARIO_2x11KW", "cost_basis": "NORMALIZED",
        "capital_cost_per_added_charger": 2.0, "unserved_penalty_per_kwh": 1.0, "optimizer_method": "cvar",
    }))
    checks.check("Simulator planning run cannot issue INVEST (no trust evaluation, synthetic data)", run["infrastructure_action"] != "INVEST",
                 f"{run['infrastructure_action']} / {run['action_rule_id']}")
    realized_before = api.ok(api.get(f"/api/v1/research/planning/runs/{run['decision_run_id']}/realized"))
    checks.check("Realized planning loss waits for the target hour", realized_before["status"] == "OUTCOME_NOT_YET_OBSERVED")
    service("--max-hours", "1", "--tick-seconds", "2")
    realized_after = api.ok(api.get(f"/api/v1/research/planning/runs/{run['decision_run_id']}/realized"))
    checks.check("Realized loss and regret computed after the simulated target hour arrives", realized_after["status"] == "EVALUATED",
                 f"loss {realized_after.get('realized_loss')}, regret {realized_after.get('regret')}")
    evidence["planning"] = {"run": run, "realized": realized_after}
    path = save_evidence("demo_simulator", {"checks": checks.items, **evidence, "bootstrap_log": boot_log[-1500:]})
    print(f"Evidence: {path}")
    print("RESULT:", "PASS" if checks.all_passed else "FAIL")
    return 0 if checks.all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

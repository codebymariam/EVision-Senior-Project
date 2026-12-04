#!/usr/bin/env python3
"""Demo B — UrbanEV Trust Study and a NEW Team 2 infrastructure scenario run.

  select zone/history/task -> LOCAL candidate -> TRANSFER candidate ->
  apply the imported Team 1 gate_action -> selected forecast ->
  create a Team 2 SCENARIO planning run (separate decision layer).

Checks TRANSFER/LOCAL column selection, ABSTAIN handling (no INVEST), the
historical Monitor/Invest join, and that no UrbanEV actual is fabricated.
Writes evidence/runtime/demo_urbanev_trust.json.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _api_client import Api, Checks, save_evidence  # noqa: E402


def find_case(api: Api, zone: str, history: int, task: str, action: str):
    series = api.ok(api.get("/api/v1/research/urbanev/series", zone=zone, history_days=history, task=task))
    for point in series["points"]:
        if point["gate_action"] == action:
            return point["origin_source_clock"]
    return None


def main() -> int:
    api = Api()
    checks = Checks()
    options = api.ok(api.get("/api/v1/research/urbanev/options"))
    zone = options["zones"][0]
    print(f"Demo B: UrbanEV Trust Study — {zone}; history budgets delivered: {options['history_days']}; tasks: {[t['task'] for t in options['tasks']]}")
    checks.check("Only delivered history budgets are listed", options["history_days"] == [14, 28], str(options["history_days"]))
    evidence = {"zone": zone, "cases": {}}
    profile = "RESEARCH_SCENARIO_2x11KW"
    for action, history, task in (("TRANSFER", 14, "h1"), ("LOCAL", 28, "h24"), ("ABSTAIN", 14, "h1")):
        origin = find_case(api, zone, history, task, action)
        if origin is None:
            checks.check(f"Found a {action} case", False)
            continue
        record = api.ok(api.get("/api/v1/research/urbanev/record", zone=zone, history_days=history, task=task, origin=origin))
        local, transfer, gate = record["candidates"]["LOCAL"], record["candidates"]["TRANSFER"], record["gate"]
        print(f"\n  {zone} · {history} d history · {task} · origin {origin} (source clock, TZ unverified)")
        print(f"    LOCAL    P50 {local['p50_kwh']:.2f} kWh  [{local['fixed_interval_lower_kwh']:.2f}–{local['fixed_interval_upper_kwh']:.2f}]")
        print(f"    TRANSFER P50 {transfer['p50_kwh']:.2f} kWh  [{transfer['fixed_interval_lower_kwh']:.2f}–{transfer['fixed_interval_upper_kwh']:.2f}]")
        print(f"    Team 1 trust action: {gate['trust_action']} -> selected source {gate['selected_source']}")
        if action in ("TRANSFER", "LOCAL"):
            chosen = record["candidates"][action]
            checks.check(f"{action} uses {action}_p50 and {action}_fixed_lo/hi",
                         gate["selected_source"] == action
                         and gate["selected"]["p50_kwh"] == chosen["p50_kwh"]
                         and gate["selected"]["interval_lower_kwh"] == chosen["fixed_interval_lower_kwh"]
                         and gate["selected"]["interval_upper_kwh"] == chosen["fixed_interval_upper_kwh"])
        else:
            checks.check("ABSTAIN selects no trusted forecast", gate["selected"] is None and gate["selected_source"] is None,
                         gate["status"][:70])
            fallback = gate.get("fallback")
            checks.check("Seasonal24 fallback (if shown) is UNTRUSTED with no interval",
                         fallback is None or (fallback["trusted"] is False and fallback["interval"] is None))
        checks.check("No UrbanEV actual is shown or inferred", record["outcome"]["status"] == "NOT_IN_EXPORT")
        run = api.ok(api.post("/api/v1/research/planning/runs", {
            "dataset_id": "URBANEV",
            "urbanev": {"zone": zone, "history_days": history, "task": task, "origin": origin},
            "infrastructure_profile_id": profile,
            "cost_basis": "NORMALIZED",
            "capital_cost_per_added_charger": 2.0,
            "unserved_penalty_per_kwh": 1.0,
            "cvar_alpha": 0.9, "risk_weight": 0.25,
            "optimizer_method": "cvar",
        }))
        print(f"    Team 2 infrastructure decision: {run['infrastructure_action']} ({run['action_rule_id']}) · {run['result_label']}")
        checks.check(f"{action}: Team 2 run has its own decision_run_id and planning_scenario_id",
                     run["decision_run_id"].startswith("t2run-") and run["planning_scenario_id"].startswith("T2-URBANEV-"))
        checks.check(f"{action}: infrastructure evidence is SCENARIO", run["infrastructure_evidence_type"] == "SCENARIO")
        if action == "ABSTAIN":
            checks.check("ABSTAIN never yields INVEST", run["infrastructure_action"] != "INVEST",
                         f"{run['infrastructure_action']} / {run['action_rule_id']}")
            checks.check("ABSTAIN run used no rejected interval", run["method_results"] == {} and run["forecast_values_used"] == {})
        else:
            checks.check(f"{action}: deterministic, stochastic and CVaR all evaluated",
                         set(run["method_results"]) == {"deterministic", "stochastic", "cvar"})
        evidence["cases"][action] = {"record": record, "decision_run": run}

    # Historical Monitor/Invest scenario demonstration (Team 1, separate panel)
    episodes = api.ok(api.get("/api/v1/research/scenarios/episodes", zone=zone, history_days=14))
    invest_episode = next((e for e in episodes["episodes"] if e["actions"]["INVEST"] > 0), episodes["episodes"][0])
    detail = api.ok(api.get(f"/api/v1/research/scenarios/episodes/{invest_episode['scenario_episode_id']}"))
    checks.check("Scenario episode is labelled HISTORICAL SCENARIO DEMONSTRATION", detail["label"] == "HISTORICAL SCENARIO DEMONSTRATION")
    checks.check("Each scenario event joins to the matching UrbanEV forecast",
                 all(event["joined_forecast"] is not None and event["joined_forecast"]["task"] == detail["parameters"]["forecast_task"]
                     for event in detail["events"]))
    checks.check("No historical INVEST event sits on an ABSTAIN forecast",
                 not any(event["historical_action"] == "INVEST" and event["joined_forecast"]["gate_action"] == "ABSTAIN" for event in detail["events"]))
    print(f"\n  HISTORICAL SCENARIO DEMONSTRATION {detail['scenario_episode_id']}: "
          + ", ".join(f"{event['source_clock_time'][:10]} {event['historical_action']}" for event in detail["events"]))
    unknown = api.post("/api/v1/research/planning/runs", {
        "dataset_id": "ACN", "infrastructure_profile_id": profile, "cost_basis": "NORMALIZED",
        "capital_cost_per_added_charger": 1, "unserved_penalty_per_kwh": 1,
    })
    checks.check("ACN planning is refused (decisions UNAVAILABLE)", unknown.status_code == 422)
    missing_costs = api.post("/api/v1/research/planning/runs", {"dataset_id": "URBANEV", "cost_basis": "NORMALIZED"})
    checks.check("Planning without explicit costs/capacity is rejected", missing_costs.status_code == 422)
    evidence["scenario_episode"] = detail
    path = save_evidence("demo_urbanev_trust", {"checks": checks.items, **evidence})
    print(f"\nEvidence: {path}")
    print("RESULT:", "PASS" if checks.all_passed else "FAIL")
    return 0 if checks.all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

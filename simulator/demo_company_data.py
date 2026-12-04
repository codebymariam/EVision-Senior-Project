"""Populate the configured second tenant with labelled sample data and attacks."""

import math
import random
from datetime import datetime, timedelta, timezone

import requests

from auth_client import API_BASE, login_headers, tenant_site_id


ORGANIZATION = "OTHERCOMPANY"
SITE_ID = tenant_site_id(ORGANIZATION)
HEADERS = login_headers(ORGANIZATION)


def post(path, payload):
    response = requests.post(
        f"{API_BASE}{path}", json=payload, headers=HEADERS, timeout=10
    )
    response.raise_for_status()
    return response.json()


def main():
    import sys

    if "--legacy-demo" not in sys.argv:
        raise SystemExit(
            "Refused: this legacy generic demo writes OTHERCOMPANY_CHARGER_* rows into External Research "
            "(evision_othercompany), which is reserved for the Team 1 handoff. Run with --legacy-demo only "
            "for a throwaway database."
        )
    now = datetime.now(timezone.utc)
    sequence = int(now.timestamp()) % 1_000_000_000  # fits the INTEGER sequence_id column
    device_id = f"{SITE_ID}_SIMULATED_CHARGER_01"
    for index in range(48):
        timestamp = now - timedelta(minutes=(47 - index) * 5)
        power = max(3.8, round(6.4 + 1.15 * math.sin(index / 5) + random.uniform(-0.35, 0.35), 2))
        payload = {
            "device_id": device_id,
            "site_id": SITE_ID,
            "timestamp": timestamp.isoformat(),
            "sequence_id": sequence + index,
            "energy_kwh": round(random.uniform(0.15, 0.7), 3),
            "energy_kind": "incremental",
            "power_kw": power,
            "voltage_v": round(random.uniform(228.0, 232.5), 2),
            "current_a": round(random.uniform(27.0, 34.0), 2),
            "session_id": f"{device_id}_DEMO_SESSION",
            "data_mode": "SIMULATED",
            "data_source": "simulator/demo_company_data.py",
        }
        post("/api/v1/measurements", payload)

    for offset, bad_power in enumerate([999.0, 750.0]):
        attack = {
            "device_id": f"{SITE_ID}_SIM_ATTACK_DEVICE",
            "site_id": SITE_ID,
            "timestamp": (now + timedelta(milliseconds=offset + 1)).isoformat(),
            "sequence_id": sequence + 100 + offset,
            "energy_kwh": 400.0,
            "energy_kind": "incremental",
            "power_kw": bad_power,
            "voltage_v": 230.0,
            "current_a": 31.0,
            "session_id": "SIMULATED_ATTACK_SESSION",
            "data_mode": "SIMULATED",
            "data_source": "simulator/demo_company_data.py attack test",
        }
        verdict = post("/api/v1/measurements", attack)
        if verdict.get("status") != "quarantined":
            raise SystemExit("Attack sample was not quarantined; demo seed stopped.")
        print("Verified attack verdict:", verdict)

    for horizon in (1, 6, 24):
        p50 = 7.0 * horizon
        forecast = {
            "site_id": SITE_ID,
            "forecast_time": (now + timedelta(hours=horizon)).isoformat(),
            "horizon_hours": horizon,
            "p10": round(p50 * 0.8, 3),
            "p50": round(p50, 3),
            "p90": round(p50 * 1.25, 3),
            "model_name": "OTHERCOMPANY_SIMULATOR_DEMO",
            "model_version": "demo-1.0",
            "transfer_decision": "ABSTAIN",
            "data_mode": "SIMULATED",
            "data_source": "simulator/demo_company_data.py; illustrative only",
        }
        post("/api/v1/forecasts", forecast)

    optimization = post("/api/v1/optimize", {
        "site_id": SITE_ID,
        "current_chargers": 6,
        "max_additional_chargers": 10,
        "capacity_kwh_per_charger": 120.0,
        "charger_cost_aed": 15000.0,
        "unserved_penalty_aed_per_kwh": 500.0,
        "overload_penalty_aed": 2500.0,
        "risk_alpha": 0.90,
        "risk_weight": 0.25,
        "monitor_uncertainty_threshold": 0.60,
    })

    print(f"Seeded {ORGANIZATION} / {SITE_ID} with 48 simulated readings, 2 verified quarantines, and 3 simulated forecasts.")
    print("Optimizer output is stored with ABSTAIN because these are simulator forecasts:", optimization["infrastructure_decision"])


if __name__ == "__main__":
    main()

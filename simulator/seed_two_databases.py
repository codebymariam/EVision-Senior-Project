"""Seed clearly labelled starter data into both EVision databases."""

from datetime import datetime, timedelta, timezone

import requests

from auth_client import API_BASE, login_headers, tenant_site_id


TENANTS = {
    "KU": {
        "device_prefix": "KU_MAIN_CHARGER",
        "base_power": 7.2,
        "forecast": (72.5, 94.8, 126.3),
    },
    "OTHERCOMPANY": {
        "device_prefix": "OTHERCOMPANY_CHARGER",
        "base_power": 11.0,
        "forecast": (105.0, 132.0, 171.0),
    },
}


import sys

INCLUDE_EXTERNAL = "--include-legacy-external-demo" in sys.argv

for organization, config in TENANTS.items():
    if organization == "OTHERCOMPANY" and not INCLUDE_EXTERNAL:
        print(
            "Skipped OTHERCOMPANY: External Research (evision_othercompany) is reserved for the Team 1 "
            "handoff. Pass --include-legacy-external-demo only if you really want the old generic demo rows."
        )
        continue
    headers = login_headers(organization)
    site_id = tenant_site_id(organization)
    now = datetime.now(timezone.utc)
    sequence_base = int(now.timestamp()) % 1_000_000_000  # fits the INTEGER sequence_id column

    for index in range(24):
        timestamp = now - timedelta(hours=23 - index)
        power = config["base_power"] + ((index % 6) - 2) * 0.35
        payload = {
            "device_id": f"{config['device_prefix']}_{(index % 3) + 1:02d}",
            "site_id": site_id,
            "timestamp": timestamp.isoformat(),
            "sequence_id": sequence_base + index,
            "energy_kwh": round(power * 0.5, 2),
            "power_kw": round(power, 2),
            "voltage_v": 230.0,
            "current_a": round(power * 1000 / 230, 2),
            "session_id": f"{organization}_SEED_{index:03d}",
            "energy_kind": "incremental",
            "data_mode": "SIMULATED",
            "data_source": "simulator/seed_two_databases.py (starter sample)",
        }
        response = requests.post(
            f"{API_BASE}/api/v1/measurements",
            json=payload,
            headers=headers,
            timeout=5,
        )
        response.raise_for_status()

    p10, p50, p90 = config["forecast"]
    forecast = {
        "site_id": site_id,
        "forecast_time": (now + timedelta(hours=24)).isoformat(),
        "horizon_hours": 24,
        "p10": p10,
        "p50": p50,
        "p90": p90,
        "model_name": "EVISION_STARTER_MODEL",
        "model_version": "demo-1.0",
        "data_mode": "SIMULATED",
        "data_source": "simulator/seed_two_databases.py; starter forecast",
        "transfer_decision": "ABSTAIN",
    }
    response = requests.post(
        f"{API_BASE}/api/v1/forecasts",
        json=forecast,
        headers=headers,
        timeout=5,
    )
    response.raise_for_status()
    print(f"Seeded {organization}: 24 measurements + 1 forecast")

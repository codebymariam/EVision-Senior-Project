"""Send simulator forecasts through the Team 1 contract (not a real ML model)."""

import argparse
from datetime import datetime, timedelta, timezone

import requests

from auth_client import API_BASE, login_headers, selected_organization, tenant_site_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-id", default=None)
    parser.add_argument("--horizons", nargs="+", type=int, choices=[1, 6, 24], default=[1, 6, 24])
    parser.add_argument("--p50-kw", type=float, default=None, help="Optional demo average power; otherwise latest accepted power is used")
    args = parser.parse_args()

    organization = selected_organization()
    site_id = args.site_id or tenant_site_id(organization)
    headers = login_headers(organization)
    if args.p50_kw is None:
        latest_response = requests.get(
            f"{API_BASE}/api/v1/measurements/latest",
            params={"site_id": site_id}, headers=headers, timeout=5,
        )
        latest_response.raise_for_status()
        latest = latest_response.json()
        average_power_kw = float(latest["power_kw"]) if latest else 7.0
    else:
        average_power_kw = args.p50_kw
    if average_power_kw < 0:
        raise SystemExit("--p50-kw must be non-negative")

    for horizon in args.horizons:
        p50 = average_power_kw * horizon
        payload = {
            "site_id": site_id,
            "forecast_time": (datetime.now(timezone.utc) + timedelta(hours=horizon)).isoformat(),
            "horizon_hours": horizon,
            "p10": round(p50 * 0.8, 4),
            "p50": round(p50, 4),
            "p90": round(p50 * 1.25, 4),
            "model_name": "TEAM1_SIMULATOR_DEMO",
            "model_version": "demo-1.0",
            "transfer_decision": "ABSTAIN",
            "data_mode": "SIMULATED",
            "data_source": "simulator/team1_forecast_sender.py; illustrative contract test, not Team 1 ML output",
            "explanation_method": "simulator_contract_example_not_model_attribution",
            "explanations": [{
                "feature": "Demo contract feature",
                "value": round(average_power_kw, 3),
                "contribution": 0.0,
                "unit": "kWh over horizon",
                "direction": "NEUTRAL",
                "human_text": "Example metadata only; replace with Team 1 model explanation.",
            }],
            "explanation_text": "Simulator contract example; no real Team 1 model inference was performed.",
        }
        response = requests.post(
            f"{API_BASE}/api/v1/forecasts", json=payload, headers=headers, timeout=10,
        )
        response.raise_for_status()
        print(f"Stored {horizon}h simulated forecast:", response.json())


if __name__ == "__main__":
    main()


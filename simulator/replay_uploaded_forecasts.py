import argparse
import json
import time
from pathlib import Path

import requests
from auth_client import API_BASE, login_headers, selected_organization, tenant_site_id

DATA = Path(__file__).resolve().parents[1] / "data" / "demo_synthetic" / "monthly_forecasts.json"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default=API_BASE)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--loop", action="store_true")
    args = parser.parse_args()
    organization = selected_organization()
    headers = login_headers(organization)
    site_id = tenant_site_id(organization)

    rows = [
        r for r in json.loads(DATA.read_text(encoding="utf-8"))
        if r["device_id"] == "ALL_CHARGERS"
    ]

    while True:
        for i, row in enumerate(rows, 1):
            payload = {
                "site_id": site_id,
                "forecast_time": f"{row['forecast_month']}-01T00:00:00Z",
                "horizon_hours": int(row["horizon_months"] * 30 * 24),
                "p10": row["p10_kwh"],
                "p50": row["p50_kwh"],
                "p90": row["p90_kwh"],
                "model_name": row["model_name"],
                "model_version": "uploaded-dataset-replay",
                "data_mode": "SIMULATED",
                "data_source": "data/demo_synthetic/monthly_forecasts.json (DEMO / SYNTHETIC portfolio — fictional KU locations, not VERIFIED infrastructure)",
                "transfer_decision": row["transfer_decision"],
            }
            r = requests.post(
                f"{args.api.rstrip('/')}/api/v1/forecasts",
                json=payload,
                headers=headers,
                timeout=10
            )
            r.raise_for_status()
            print(
                f"[{i:02}/{len(rows)}] {row['forecast_month']} | "
                f"P10 {row['p10_kwh']:.0f} | P50 {row['p50_kwh']:.0f} | "
                f"P90 {row['p90_kwh']:.0f} | {row['transfer_decision']} | "
                f"HTTP {r.status_code}"
            )
            if args.interval:
                time.sleep(args.interval)
        if not args.loop:
            break

if __name__ == "__main__":
    main()

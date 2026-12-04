import argparse
import json
import time
from pathlib import Path

import requests
from auth_client import API_BASE, login_headers, selected_organization, tenant_site_id

DATA = Path(__file__).resolve().parents[1] / "data" / "demo_synthetic" / "replay_sample.json"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default=API_BASE)
    parser.add_argument("--interval", type=float, default=0.5)
    parser.add_argument("--loop", action="store_true")
    parser.add_argument("--data-mode", choices=["SIMULATED", "REPLAYED EXTERNAL", "HISTORICAL"], default="SIMULATED")
    args = parser.parse_args()

    rows = json.loads(DATA.read_text(encoding="utf-8"))
    organization = selected_organization()
    headers = login_headers(organization)
    site_id = tenant_site_id(organization)

    while True:
        for i, row in enumerate(rows, 1):
            payload = dict(row)
            payload.update({
                "site_id": site_id,
                "data_mode": args.data_mode,
                "data_source": "data/demo_synthetic/replay_sample.json (DEMO / SYNTHETIC — not KU telemetry)",
                "energy_kind": "incremental",
            })
            r = requests.post(
                f"{args.api.rstrip('/')}/api/v1/measurements",
                json=payload,
                headers=headers,
                timeout=10
            )
            r.raise_for_status()
            verdict = r.json()
            print(
                f"[{i:03}/{len(rows)}] {payload['device_id']} | "
                f"{payload['site_id']} | {payload['power_kw']:.2f} kW | "
                f"{verdict.get('status')}"
            )
            if args.interval:
                time.sleep(args.interval)
        if not args.loop:
            break

if __name__ == "__main__":
    main()

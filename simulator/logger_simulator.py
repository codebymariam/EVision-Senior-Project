"""Authenticated, explicitly labelled sample logger; default mode is SIMULATED."""

import argparse
import random
import time
from datetime import datetime, timezone

import requests

from auth_client import API_BASE, login_headers, selected_organization, tenant_site_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=0, help="0 runs until Ctrl+C")
    parser.add_argument("--interval", type=float, default=3.0)
    parser.add_argument("--energy-kind", choices=["incremental", "cumulative"], default="incremental")
    args = parser.parse_args()

    organization = selected_organization()
    headers = login_headers(organization)
    site_id = tenant_site_id(organization)
    device_id = f"{site_id}_SIMULATED_CHARGER_01"
    data_mode = "SIMULATED"
    sequence_id = int(time.time())
    cumulative_energy = 0.0
    sent = 0

    print(f"Sending {data_mode} logger data to {API_BASE} for {site_id}; Ctrl+C to stop.")
    while args.count == 0 or sent < args.count:
        power_kw = round(random.uniform(5.0, 8.0), 2)
        voltage_v = round(random.uniform(225.0, 235.0), 2)
        current_a = round(random.uniform(25.0, 35.0), 2)
        increment = round(random.uniform(0.15, 0.7), 3)
        cumulative_energy += increment
        energy = cumulative_energy if args.energy_kind == "cumulative" else increment
        reading = {
            "device_id": device_id,
            "site_id": site_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sequence_id": sequence_id,
            "energy_kwh": energy,
            "energy_kind": args.energy_kind,
            "power_kw": power_kw,
            "voltage_v": voltage_v,
            "current_a": current_a,
            "session_id": f"{device_id}_SESSION_001",
            "data_mode": data_mode,
            "data_source": "simulator/logger_simulator.py",
        }
        try:
            response = requests.post(
                f"{API_BASE}/api/v1/measurements",
                json=reading,
                headers=headers,
                timeout=5,
            )
            response.raise_for_status()
            result = response.json()
            print(
                f"seq={sequence_id} power={power_kw:.2f} kW "
                f"status={result.get('status')} "
                f"energy_increment={result.get('energy_delta_kwh')} kWh "
                f"CO2e={result.get('co2e_kg')} kg"
            )
        except requests.RequestException as error:
            print("Could not send measurement:", error)
        sequence_id += 1
        sent += 1
        if args.count == 0 or sent < args.count:
            time.sleep(max(0.0, args.interval))


if __name__ == "__main__":
    main()

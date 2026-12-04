import csv
import time
from pathlib import Path
import requests
from auth_client import API_BASE, login_headers, selected_organization, tenant_site_id


API_URL = f"{API_BASE}/api/v1/measurements"
CSV_FILE = Path(__file__).resolve().parents[1] / "data" / "demo_synthetic" / "sample_replay.csv"


organization = selected_organization()
headers = login_headers(organization)
site_id = tenant_site_id(organization)

with open(CSV_FILE, newline="") as file:
    reader = csv.DictReader(file)

    for row in reader:
        measurement = {
            "device_id": row["device_id"],
            "site_id": row["site_id"],
            "timestamp": row["timestamp"],
            "sequence_id": int(row["sequence_id"]),
            "energy_kwh": float(row["energy_kwh"]),
            "power_kw": float(row["power_kw"]),
            "voltage_v": float(row["voltage_v"]),
            "current_a": float(row["current_a"]),
            "session_id": row["session_id"],
            "energy_kind": "incremental",
            "data_mode": "SIMULATED",
            "data_source": "data/demo_synthetic/sample_replay.csv (DEMO / SYNTHETIC)",
        }
        measurement["site_id"] = site_id

        try:
            response = requests.post(
                API_URL,
                json=measurement,
                headers=headers,
                timeout=5
            )

            print(
                f"Sequence {measurement['sequence_id']} | "
                f"Power {measurement['power_kw']} kW | "
                f"{response.json()}"
            )

        except requests.RequestException as error:
            print("Replay error:", error)

        time.sleep(1)

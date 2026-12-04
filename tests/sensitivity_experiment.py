import csv
from pathlib import Path

import requests
import runtime_support  # adds simulator/ so the shared authenticated client resolves
from auth_client import API_BASE, login_headers, selected_organization, tenant_site_id


ORGANIZATION = selected_organization()
SITE_ID = tenant_site_id(ORGANIZATION)
HEADERS = login_headers(ORGANIZATION)
API = API_BASE
OUT = Path("optimization_sensitivity.csv")

payload = {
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
}

response = requests.post(
    f"{API}/api/v1/optimize/sensitivity",
    json=payload,
    headers=HEADERS,
    timeout=15,
)
response.raise_for_status()

rows = response.json()["rows"]

with OUT.open("w", newline="") as file:
    writer = csv.DictWriter(file, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)

for row in rows:
    print(row)

print()
print("Saved:", OUT)

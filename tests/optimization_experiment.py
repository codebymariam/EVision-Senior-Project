import csv
from pathlib import Path

import requests
import runtime_support  # adds simulator/ so the shared authenticated client resolves
from auth_client import API_BASE, login_headers, selected_organization, tenant_site_id


ORGANIZATION = selected_organization()
SITE_ID = tenant_site_id(ORGANIZATION)
HEADERS = login_headers(ORGANIZATION)
API = API_BASE
OUT = Path("optimization_method_comparison.csv")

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
    f"{API}/api/v1/optimize/compare",
    json=payload,
    headers=HEADERS,
    timeout=15,
)
response.raise_for_status()

data = response.json()["results"]
rows = []

for method, result in data.items():
    rows.append({
        "method": method,
        "recommended_chargers": result["recommended_chargers"],
        "added_chargers": result["added_chargers"],
        "expected_cost_aed": result["expected_cost_aed"],
        "expected_unserved_kwh": result["expected_unserved_kwh"],
        "overload_probability": result["overload_probability"],
        "cvar_aed": result["cvar_aed"],
        "risk_adjusted_objective": result[
            "risk_adjusted_objective"
        ],
        "decision": result["infrastructure_decision"],
    })

with OUT.open("w", newline="") as file:
    writer = csv.DictWriter(file, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)

print()
print("METHOD COMPARISON")
for row in rows:
    print(row)

print()
print("Saved:", OUT)

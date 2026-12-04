import statistics
import time
from datetime import datetime, timezone

import requests
import runtime_support  # adds simulator/ so the shared authenticated client resolves
from auth_client import API_BASE, login_headers, selected_organization, tenant_site_id


ITERATIONS = 20

ORGANIZATION = selected_organization()
SITE_ID = tenant_site_id(ORGANIZATION)
HEADERS = login_headers(ORGANIZATION)
API_URL = f"{API_BASE}/api/v1/measurements"
latencies_ms = []

for i in range(ITERATIONS):
    measurement = {
        "device_id": "LATENCY_TEST_CHARGER",
        "site_id": SITE_ID,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "sequence_id": 500000 + i,
        "energy_kwh": 5.0,
        "power_kw": 7.0,
        "voltage_v": 230.0,
        "current_a": 30.0,
        "session_id": "LATENCY_TEST",
        "energy_kind": "incremental",
        "data_mode": "SIMULATED",
        "data_source": "tests/end_to_end_latency.py",
    }

    started = time.perf_counter()

    response = requests.post(
        API_URL,
        json=measurement,
        headers=HEADERS,
        timeout=5
    )

    response.raise_for_status()
    if response.json().get("status") != "accepted":
        raise RuntimeError(f"Latency reading was not accepted: {response.json()}")

    elapsed_ms = (
        time.perf_counter() - started
    ) * 1000

    latencies_ms.append(elapsed_ms)

sorted_values = sorted(latencies_ms)

p95_index = min(
    len(sorted_values) - 1,
    int(0.95 * len(sorted_values))
)

print(f"Iterations: {ITERATIONS}")
print(f"Mean latency: {statistics.mean(latencies_ms):.2f} ms")
print(f"Median latency: {statistics.median(latencies_ms):.2f} ms")
print(f"P95 latency: {sorted_values[p95_index]:.2f} ms")
print(f"Max latency: {max(latencies_ms):.2f} ms")
print("Dashboard refresh interval configured at: 5000 ms")

import statistics
import time
import requests
import runtime_support  # adds simulator/ so the shared authenticated client resolves
from auth_client import API_BASE, login_headers, selected_organization, tenant_site_id


ORGANIZATION = selected_organization()
SITE_ID = tenant_site_id(ORGANIZATION)
HEADERS = login_headers(ORGANIZATION)
ENDPOINTS = [
    f"{API_BASE}/api/v1/measurements?limit=200&site_id={SITE_ID}",
    f"{API_BASE}/api/v1/alerts?limit=100&site_id={SITE_ID}",
    f"{API_BASE}/api/v1/forecasts/latest?site_id={SITE_ID}",
    f"{API_BASE}/api/v1/optimizations/latest?site_id={SITE_ID}",
    f"{API_BASE}/api/v1/provenance/latest?site_id={SITE_ID}",
    f"{API_BASE}/api/v1/sustainability/summary?site_id={SITE_ID}",
]

ITERATIONS = 10
fetch_times_ms = []

for iteration in range(ITERATIONS):
    started = time.perf_counter()

    for endpoint in ENDPOINTS:
        response = requests.get(endpoint, headers=HEADERS, timeout=5)
        response.raise_for_status()

    elapsed_ms = (
        time.perf_counter() - started
    ) * 1000

    fetch_times_ms.append(elapsed_ms)
    print(
        f"Refresh {iteration + 1}: "
        f"{elapsed_ms:.2f} ms backend fetch time"
    )

    time.sleep(1)

print()
print(f"Mean refresh fetch time: {statistics.mean(fetch_times_ms):.2f} ms")
print(f"Max refresh fetch time: {max(fetch_times_ms):.2f} ms")
print("Dashboard automatic refresh interval: 5000 ms")

import math
import random
from datetime import datetime, timedelta, timezone

import requests
from auth_client import API_BASE, login_headers, selected_organization, tenant_site_id


API = API_BASE
ORGANIZATION = selected_organization()
HEADERS = login_headers(ORGANIZATION)
SITE_ID = tenant_site_id(ORGANIZATION)
DEVICE_ID = f"{SITE_ID}_HISTORICAL_DEMO"


def post_measurement(payload):
    response = requests.post(
        f"{API}/api/v1/measurements",
        json=payload,
        headers=HEADERS,
        timeout=10,
    )
    response.raise_for_status()
    return response.json()


random.seed(42)
now = datetime.now(timezone.utc)
sequence = int(now.timestamp()) % 1_000_000_000  # fits the INTEGER sequence_id column

print("Seeding one year of demo measurements...")

# Two measurements per day for the previous 365 days.
for days_ago in range(365, 0, -1):
    day = now - timedelta(days=days_ago)

    # seasonal component + slow growth + weekend-like variation
    seasonal = 1.2 * math.sin((2 * math.pi * day.timetuple().tm_yday) / 365)
    growth = (365 - days_ago) / 365 * 0.8
    weekday_factor = 0.75 if day.weekday() >= 5 else 1.0

    for hour in (10, 16):
        timestamp = day.replace(
            hour=hour,
            minute=0,
            second=0,
            microsecond=0,
        )

        daytime = 1.0 if hour == 10 else 1.45
        power = max(
            2.0,
            (
                5.4
                + seasonal
                + growth
                + daytime
                + random.uniform(-0.55, 0.55)
            ) * weekday_factor,
        )

        payload = {
            "device_id": DEVICE_ID,
            "site_id": SITE_ID,
            "timestamp": timestamp.isoformat(),
            "sequence_id": sequence,
            "energy_kwh": round(power * random.uniform(0.65, 1.45), 2),
            "power_kw": round(power, 2),
            "voltage_v": round(random.uniform(228.0, 232.0), 2),
            "current_a": round(random.uniform(26.0, 35.0), 2),
            "session_id": "HISTORICAL_YEAR_DEMO",
            "energy_kind": "incremental",
            "data_mode": "HISTORICAL",
            "data_source": "simulator/seed_historical_year.py",
        }
        post_measurement(payload)
        sequence += 1

# Populate the last 24 hours densely for the Day graph.
for hours_ago in range(23, -1, -1):
    timestamp = now - timedelta(hours=hours_ago)

    hour = timestamp.hour
    daytime_shape = 1.8 * math.sin(
        max(0, min(12, hour - 6)) / 12 * math.pi
    )
    power = max(
        2.0,
        5.2 + daytime_shape + random.uniform(-0.4, 0.4),
    )

    payload = {
        "device_id": DEVICE_ID,
        "site_id": SITE_ID,
        "timestamp": timestamp.isoformat(),
        "sequence_id": sequence,
        "energy_kwh": round(power * random.uniform(0.6, 1.2), 2),
        "power_kw": round(power, 2),
        "voltage_v": round(random.uniform(228.0, 232.0), 2),
        "current_a": round(random.uniform(26.0, 35.0), 2),
        "session_id": "HISTORICAL_DAY_DEMO",
        "energy_kind": "incremental",
        "data_mode": "HISTORICAL",
        "data_source": "simulator/seed_historical_year.py",
    }
    post_measurement(payload)
    sequence += 1

print("Done.")
print("Day / Month / Year dashboard graphs now have history.")

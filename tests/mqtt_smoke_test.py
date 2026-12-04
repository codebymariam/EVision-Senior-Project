"""End-to-end MQTT smoke test: publish then verify accepted REST data."""

import json
import os
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt
import requests

import runtime_support  # adds simulator/ so the shared authenticated client resolves
from auth_client import API_BASE, login_headers, selected_organization, tenant_site_id


BROKER = os.getenv("EVISION_MQTT_BROKER", "localhost")
PORT = int(os.getenv("EVISION_MQTT_PORT", "1883"))
TOPIC = os.getenv("EVISION_MQTT_TOPIC", "ev/measurements")


def main():
    organization = selected_organization()
    site_id = tenant_site_id(organization)
    headers = login_headers(organization)
    sequence_id = int(time.time()) % 1_000_000_000
    device_id = f"{site_id}_MQTT_SMOKE_{sequence_id}"
    message = {
        "device_id": device_id,
        "site_id": site_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "sequence_id": sequence_id,
        "energy_kwh": 0.2,
        "energy_kind": "incremental",
        "power_kw": 7.2,
        "voltage_v": 230.0,
        "current_a": 31.0,
        "session_id": "MQTT_SMOKE_TEST",
        "data_mode": "SIMULATED",
        "data_source": "tests/mqtt_smoke_test.py",
    }
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:
        client = mqtt.Client()
    client.connect(BROKER, PORT, 60)
    client.loop_start()
    info = client.publish(TOPIC, json.dumps(message))
    info.wait_for_publish()
    client.loop_stop()
    client.disconnect()

    deadline = time.time() + 10
    while time.time() < deadline:
        response = requests.get(
            f"{API_BASE}/api/v1/measurements",
            params={"limit": 5000, "site_id": site_id},
            headers=headers,
            timeout=5,
        )
        response.raise_for_status()
        if any(row.get("device_id") == device_id for row in response.json()):
            print("PASS: MQTT message was ingested and stored as an accepted measurement.")
            return
        time.sleep(0.5)
    raise SystemExit("FAIL: MQTT publish completed, but no accepted measurement appeared through the authenticated REST API.")


if __name__ == "__main__":
    main()

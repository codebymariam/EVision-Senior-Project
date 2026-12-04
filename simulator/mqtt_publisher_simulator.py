"""Publish explicitly SIMULATED readings through a local MQTT broker."""

import json
import os
import random
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt
from dotenv import load_dotenv

from auth_client import selected_organization, tenant_site_id


load_dotenv()
BROKER = os.getenv("EVISION_MQTT_BROKER", "localhost")
PORT = int(os.getenv("EVISION_MQTT_PORT", "1883"))
TOPIC = os.getenv("EVISION_MQTT_TOPIC", "ev/measurements")
ORGANIZATION = selected_organization()
SITE_ID = tenant_site_id(ORGANIZATION)


def main():
    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    except AttributeError:
        client = mqtt.Client()
    client.connect(BROKER, PORT, 60)
    client.loop_start()
    sequence_id = int(time.time())
    device_id = f"{SITE_ID}_MQTT_SIMULATED_CHARGER_01"
    try:
        while True:
            message = {
                "device_id": device_id,
                "site_id": SITE_ID,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "sequence_id": sequence_id,
                "energy_kwh": round(random.uniform(0.15, 0.7), 3),
                "energy_kind": "incremental",
                "power_kw": round(random.uniform(5.0, 8.0), 2),
                "voltage_v": round(random.uniform(225.0, 235.0), 2),
                "current_a": round(random.uniform(25.0, 35.0), 2),
                "session_id": f"{device_id}_SESSION_001",
                "data_mode": "SIMULATED",
                "data_source": "simulator/mqtt_publisher_simulator.py",
            }
            client.publish(TOPIC, json.dumps(message))
            print(f"Published SIMULATED sequence {sequence_id} to {TOPIC}")
            sequence_id += 1
            time.sleep(3)
    except KeyboardInterrupt:
        print("Stopping MQTT publisher.")
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()

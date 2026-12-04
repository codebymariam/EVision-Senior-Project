"""Authenticated MQTT-to-REST bridge for the tenant selected in .env."""

import json
import os

import paho.mqtt.client as mqtt
import requests
from dotenv import load_dotenv

from auth_client import API_BASE, login_headers, selected_data_mode, selected_organization, tenant_site_id


load_dotenv()
BROKER = os.getenv("EVISION_MQTT_BROKER", "localhost")
PORT = int(os.getenv("EVISION_MQTT_PORT", "1883"))
TOPIC = os.getenv("EVISION_MQTT_TOPIC", "ev/measurements")
API_URL = f"{API_BASE}/api/v1/measurements"
ORGANIZATION = selected_organization()
HEADERS = login_headers(ORGANIZATION)
SITE_ID = tenant_site_id(ORGANIZATION)
DATA_MODE = selected_data_mode("SIMULATED")


def on_connect(client, userdata, flags, reason_code, properties=None):
    print(f"Connected to MQTT broker {BROKER}:{PORT}; result={reason_code}")
    client.subscribe(TOPIC)
    print(f"Subscribed to: {TOPIC}; REST target site: {SITE_ID}")


def on_message(client, userdata, message):
    try:
        payload = json.loads(message.payload.decode("utf-8"))
        payload.setdefault("site_id", SITE_ID)
        payload.setdefault("data_mode", DATA_MODE)
        payload.setdefault("data_source", f"MQTT topic {message.topic}")
        payload.setdefault("energy_kind", "incremental")
        response = requests.post(API_URL, json=payload, headers=HEADERS, timeout=5)
        response.raise_for_status()
        verdict = response.json()
        print(
            f"MQTT -> REST | topic={message.topic} | "
            f"site={payload['site_id']} | result={verdict.get('status')} | "
            f"database_id={verdict.get('database_id')}"
        )
    except Exception as error:
        print("MQTT ingestion error:", error)


try:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
except AttributeError:
    client = mqtt.Client()
client.on_connect = on_connect
client.on_message = on_message
client.connect(BROKER, PORT, 60)
client.loop_forever()


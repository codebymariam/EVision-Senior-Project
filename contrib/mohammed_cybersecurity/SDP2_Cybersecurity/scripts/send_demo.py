"""Verified HTTPS logger plus bounded local attacker simulation; never targets remote hosts."""
import argparse
import json
import ssl
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
from evguard.core import iso_time, parse_time, sign_packet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=Path(__file__).resolve().parents[1] / "runtime")
    parser.add_argument("--url", default="https://127.0.0.1:8443")
    args = parser.parse_args()
    parsed = urlparse(args.url)
    if (parsed.scheme != "https" or parsed.hostname not in ("127.0.0.1", "localhost") or
            parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        parser.error("Only an HTTPS loopback origin is permitted")
    base = args.url.rstrip("/")
    runtime = args.runtime.resolve()
    config = json.loads((runtime / "config.json").read_text(encoding="utf-8"))
    identity, device = next(iter(config["devices"].items()))
    context = ssl.create_default_context(cafile=str(runtime / config["certificate"]))
    admin_headers = {"Authorization": "Bearer " + config["admin_token"]}
    with httpx.Client(verify=context, trust_env=False, timeout=10, follow_redirects=False) as client:
        # The demo credential has local administrative read access only through this
        # separate request. A real logger must receive only its own device credentials.
        prior = client.get(base + "/v1/accepted", headers=admin_headers).raise_for_status().json()["measurements"]
        source = parse_time(prior[-1]["measurement_timestamp_utc"]) + timedelta(hours=1) if prior else datetime(2022, 1, 1, tzinfo=timezone.utc)
        # Private client counter persists all used sequence numbers, including attacks.
        state_path = runtime / "demo_client_state.json"
        sequence = json.loads(state_path.read_text())["last_sequence"] + 1 if state_path.exists() else 1
        sequence = max(sequence, max((r["sequence"] for r in prior if r["device_id"] == identity), default=0) + 1)

        def send(label, packet, signature=None, token=None):
            result = client.post(base + "/v1/measurements", json={"packet": packet,
                "signature": signature or sign_packet(packet, device["secret"])},
                headers={"Authorization": "Bearer " + (token or device["api_token"])})
            print(json.dumps({"scenario": label, "http_status": result.status_code, **result.json()}))
            return result.json()

        def packet(seq, stamp, energy=12.5):
            return {"schema_version": "1.0", "device_id": identity, "stream_id": device["stream_id"],
                "message_id": str(uuid.uuid4()), "sequence": seq, "sent_at_utc": iso_time(datetime.now(timezone.utc)),
                "measurement_timestamp_utc": iso_time(stamp), "site_id": device["site_id"],
                "source_dataset": device["source_dataset"], "interval_seconds": 3600, "energy_kwh": energy}

        # Reserve locally before transmission so a client crash cannot reuse sequences.
        temporary = state_path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"last_sequence": sequence + 4}))
        temporary.replace(state_path)
        clean = packet(sequence, source)
        send("clean", clean)
        send("benign_retry", clean)
        tampered = packet(sequence + 1, source + timedelta(hours=1))
        original_mac = sign_packet(tampered, device["secret"])
        tampered["energy_kwh"] = 200.0
        send("unsigned_tamper", tampered, original_mac)
        negative = packet(sequence + 2, source + timedelta(hours=1), -20.0)
        send("signed_negative", negative)
        spike = packet(sequence + 3, source + timedelta(hours=1), 450.0)
        spike_result = send("signed_statistical_spike", spike)
        print(json.dumps({"demonstration_note": "A signed in-range spike may be accepted. This is a detection miss, "
            "not proof of legitimate demand; the trust score is an uncalibrated policy."}))
        # In rules-only mode a plausible signed spike may enter accepted storage.
        # Continue from the actual accepted source watermark in either mode.
        next_hour = 2 if spike_result["status"] == "accepted" else 1
        clean_again = packet(sequence + 4, source + timedelta(hours=next_hour))
        send("recovery", clean_again)
        result = client.get(base + "/v1/gate", params={"site_id": device["site_id"],
            "expected_latest": clean_again["measurement_timestamp_utc"], "required_hours": 2}, headers=admin_headers)
        print(json.dumps({"gate": result.raise_for_status().json()}))


if __name__ == "__main__":
    main()

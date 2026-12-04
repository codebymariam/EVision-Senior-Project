#!/usr/bin/env python3
"""Inspect authorized cloud locations/channels. Never writes a circuit mapping.

Uses the same request budget as the backend. No credentials are printed.
Run from the EVision folder after adding server-only credentials to .env.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parents[1] / ".env")
from app.smappee import CloudClient, LoggerError, Store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--location", type=int, help="Inspect a confirmed Smappee service-location ID")
    args = parser.parse_args()
    client = CloudClient(Store())
    try:
        if not client.ready():
            raise LoggerError("API credentials are not configured. Add them on the server when access arrives.")
        if args.location is None:
            value = client.get("/servicelocation")
            # Show only identifiers/names needed for setup, not full location metadata.
            locations = value.get("serviceLocations", [])
            print(json.dumps({"locations": [{"id": x.get("serviceLocationId"), "name": x.get("name")}
                                             for x in locations]}, indent=2))
        else:
            if args.location <= 0:
                raise LoggerError("Choose a positive service-location ID.")
            value = client.get(f"/servicelocation/{args.location}/meteringconfiguration")
            print(json.dumps({"service_location_id": value.get("serviceLocationId"),
                              "timezone": value.get("timezone"),
                              "measurements": [{"id": m.get("id"), "name": m.get("name"), "type": m.get("type"),
                                 "channels": [{"name": c.get("name"), "phase": c.get("phase"),
                                               "consumption_index": c.get("consumptionIndex")}
                                              for c in m.get("channels", [])]}
                                               for m in value.get("measurements", [])]}, indent=2))
        return 0
    except LoggerError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

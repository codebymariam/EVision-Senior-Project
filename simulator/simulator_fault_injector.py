#!/usr/bin/env python3
"""Send deliberately invalid SIMULATED hours to prove accepted/quarantined handling.

None of these payloads can become accepted data, so the generator's
continuity and drift state are never disturbed:

  negative energy, implausible energy, timestamp without UTC offset,
  timestamp not on a completed-hour boundary, late/replayed timestamp,
  conflicting duplicate of the latest hour, and an identical duplicate
  (which must be ignored without creating a row or an alert).
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from _api_client import Api  # noqa: E402

SOURCE_ID = "ALIA_LOGGER_SIMULATOR"
SITE_ID = "OTHERCOMPANY_MAIN"


def send(api: Api, timestamp: str, energy, label: str):
    payload = {
        "site_id": SITE_ID,
        "source_id": SOURCE_ID,
        "record": {
            "timestamp_hour": timestamp,
            "energy_kwh": energy,
            "data_kind": "SIMULATED_LOGGER_SERVICE",
            "data_source": f"simulator_fault_injector.py ({label})",
        },
    }
    response = api.post("/api/v1/team1/simulator/hours", payload)
    body = response.json() if response.headers.get("content-type", "").startswith("application/json") else response.text
    return {"case": label, "http": response.status_code, "result": body.get("validation_result") if isinstance(body, dict) else None,
            "reasons": body.get("reasons") if isinstance(body, dict) else None}


def run(api: Api) -> list[dict]:
    hours = api.ok(api.get("/api/v1/team1/simulator/hours", site_id=SITE_ID, limit=2))
    if not hours:
        raise SystemExit("No simulator hours yet; start the simulator service first.")
    latest = hours[-1]
    latest_stamp = datetime.fromisoformat(latest["timestamp_hour"]).astimezone(timezone.utc)
    nxt = latest_stamp + timedelta(hours=1)
    first = api.ok(api.get("/api/v1/team1/simulator/hours", site_id=SITE_ID, limit=5000))[0]
    before_first = datetime.fromisoformat(first["timestamp_hour"]).astimezone(timezone.utc) - timedelta(hours=1)
    cases = [
        (nxt.isoformat(), -4.2, "negative energy"),
        (nxt.isoformat(), 999.0, "implausible energy"),
        (nxt.replace(tzinfo=None).isoformat(), 5.0, "timestamp without UTC offset"),
        ((nxt + timedelta(minutes=30)).isoformat(), 5.0, "not a completed-hour boundary"),
        (before_first.isoformat(), 5.0, "late / replayed timestamp"),
        (latest["timestamp_hour"], float(latest["energy_kwh"]) + 3.0, "conflicting duplicate of latest hour"),
        (latest["timestamp_hour"], float(latest["energy_kwh"]), "identical duplicate (must be ignored)"),
    ]
    return [send(api, *case) for case in cases]


def main() -> int:
    results = run(Api())
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

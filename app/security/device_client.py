"""Packet signing for backend-side simulated devices.

The EVGuard schema uses HMAC-SHA256 over a fixed domain and canonical JSON.
The signature domain is part of the contract, independent of the gateway URL.
Device secrets and tokens are never sent to the iPad application."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from app.security.evguard_v1.core import iso_time, sign_packet

UTC = timezone.utc


def make_packet(*, device_id: str, stream_id: str, sequence: int, measurement_start: datetime, energy_kwh: float,
                site_id: str, source_dataset: str, sent_at: Optional[datetime] = None, message_id: Optional[str] = None) -> dict[str, Any]:
    start = measurement_start.astimezone(UTC)
    return {"schema_version": "1.0", "device_id": device_id, "stream_id": stream_id,
            "message_id": message_id or f"{stream_id}:{iso_time(start)}", "sequence": int(sequence),
            "sent_at_utc": iso_time(sent_at or datetime.now(UTC)), "measurement_timestamp_utc": iso_time(start),
            "site_id": site_id, "source_dataset": source_dataset, "interval_seconds": 3600, "energy_kwh": float(energy_kwh)}


def envelope(packet: dict[str, Any], secret: str) -> dict[str, Any]:
    return {"packet": packet, "signature": sign_packet(packet, secret)}

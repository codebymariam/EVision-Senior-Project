"""Device-side helpers for the simulated device clients (Mall simulator, security-lab demonstration, scripts).

Packets follow Mohammed's schema 1.0 exactly (11 fields) and are signed with his ``sign_packet`` (HMAC-SHA256 over
the fixed domain ``POST\\n/v1/measurements\\n`` + canonical JSON). The domain string is part of the signature
contract, not the URL, so packets signed for his gateway verify unchanged in EVision.

These helpers run in backend-side processes only. The SwiftUI app never receives a device secret or token.
"""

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

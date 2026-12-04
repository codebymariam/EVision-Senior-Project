"""Mall Use Case (Simulated) ⇄ security gateway (v20.1).

Pipeline for every completed simulated hour:
  simulated meter (one per charger) → signed schema-1.0 packet → POST /api/v1/security/device/measurements[/batch]
  → authentication, integrity, replay, timestamp and sanity checks (Mohammed's order) → ACCEPTED or QUARANTINED
  → POST /api/v1/mall/ingest/hours stores a meter reading ONLY if an ACCEPTED, non-test security record of that
    charger, hour and current reset generation carries exactly the same energy; otherwise the reading is quarantined
    in the Mall database (SECURITY_RECORD_MISSING / SECURITY_VERDICT / SECURITY_VALUE_MISMATCH) and left MISSING.

Streams: ``mall-<charger>-g<reset generation>``. A reset of the simulated clock starts a new generation, so the replay
and source-time checks stay strict inside a generation while a rewound simulation can be replayed honestly.
Sequence = simulated hour index since the history start + 1; message id = ``<stream>:<hour start>``.

Mall history generated before v20.1 has no signed records and stays labelled "unsigned (pre-v20.1)".
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from sqlalchemy import select

from app.security import config

UTC = timezone.utc
HOUR = timedelta(hours=1)
_STREAM = re.compile(r"^(?P<base>.+)-g(?P<gen>\d{1,9})$")


def device_for(charger_id: str) -> str:
    return f"mall-meter-{charger_id}"


def stream_for(charger_id: str, generation: int) -> str:
    return f"mall-{charger_id}-g{int(generation)}"


def current_generation() -> int:
    from app.mall import ops, store as mstore
    with mstore.session_scope() as m:
        return int(ops.control(m).reset_generation)


def sequence_for(hour_end: datetime) -> int:
    from app.mall import config as mcfg
    start = hour_end.astimezone(UTC) - HOUR
    return int((start - mcfg.HISTORY_START.astimezone(UTC)) / HOUR) + 1


def generation_stream_allowed(device, stream_id: str) -> bool:
    m = _STREAM.fullmatch(stream_id or "")
    if not m or m.group("base") != device.stream_base:
        return False
    try:
        return int(m.group("gen")) == current_generation()
    except Exception:  # noqa: BLE001 — Mall database unavailable: refuse rather than guess
        return False


def signed_envelopes(hour_pkt: dict[str, Any], generation: int, credentials: Callable[[str], Optional[dict]],
                     sent_at: Optional[datetime] = None) -> list[dict[str, Any]]:
    """Client side (Mall simulator): one signed envelope per reported charger reading of a completed hour."""
    from app.mall import config as mcfg
    from app.security.device_client import envelope, make_packet
    hour_end = datetime.fromisoformat(str(hour_pkt["hour_end"]).replace("Z", "+00:00")).astimezone(UTC)
    out = []
    for r in hour_pkt.get("readings") or []:
        if r.get("missing"):
            continue
        dev = device_for(r["charger_id"])
        cred = credentials(dev)
        if cred is None:
            raise RuntimeError(f"No device credentials for {dev} (run the backend once so var/security/device_secrets.json exists)")
        pkt = make_packet(device_id=dev, stream_id=stream_for(r["charger_id"], generation), sequence=sequence_for(hour_end),
                          measurement_start=hour_end - HOUR, energy_kwh=float(r["energy_kwh"]), site_id=mcfg.SITE_ID,
                          source_dataset="MALL_SIM", sent_at=sent_at)
        out.append({**envelope(pkt, cred["secret"]), "token": cred["api_token"]})
    return out


def make_verifier(mall_db) -> Callable[[datetime, list[dict[str, Any]], bool], dict[str, str]]:
    """Server side: returns verifier(hour_end, readings, is_test) -> {charger_id: reason} for the Mall ingest."""
    from app.mall import ops
    from app.security import audit, store
    from app.security.models import SecAccepted, SecQuarantine
    generation = int(ops.control(mall_db).reset_generation)

    def verify(hour_end: datetime, readings: list[dict[str, Any]], is_test: bool) -> dict[str, str]:
        start = hour_end.astimezone(UTC) - HOUR
        bad: dict[str, str] = {}
        try:
            sdb = store.open_session()
        except Exception:  # noqa: BLE001
            return {r["charger_id"]: "SECURITY_SERVICE_UNAVAILABLE" for r in readings}
        try:
            for r in readings:
                cid = r["charger_id"]
                dev, stream = device_for(cid), stream_for(cid, generation)
                acc = sdb.execute(select(SecAccepted).where(SecAccepted.tenant == config.LEGACY_MALL_TENANT, SecAccepted.device_id == dev,
                                                            SecAccepted.stream_id == stream, SecAccepted.source_time == start,
                                                            SecAccepted.is_test.is_(False))).scalars().first()
                if acc is not None:
                    if abs(acc.energy_kwh - float(r["energy_kwh"])) > 1e-9:
                        bad[cid] = "SECURITY_VALUE_MISMATCH"
                    continue
                q = sdb.execute(select(SecQuarantine).where(SecQuarantine.tenant == config.LEGACY_MALL_TENANT, SecQuarantine.device_id == dev,
                                                            SecQuarantine.source_time == start)
                                .order_by(SecQuarantine.id.desc())).scalars().first()
                bad[cid] = ("SECURITY_VERDICT:" + "+".join(q.reasons or ["QUARANTINED"])) if q is not None else "SECURITY_RECORD_MISSING"
            for cid, reason in bad.items():
                audit.record(config.LEGACY_MALL_TENANT, "mall_ingest", "reading_excluded", "quarantined", reasons=[reason], severity="HIGH",
                             detection_method="Device-signed record check (Mall ingest)",
                             action_taken="Reading quarantined; hour stored with this reading MISSING (excluded from forecasting)",
                             requires_review=True, is_test=is_test, device_id=device_for(cid), stream_id=stream_for(cid, generation),
                             site_id="MALL_SIM_SITE", source_time=start,
                             energy_kwh=next((float(x["energy_kwh"]) for x in readings if x["charger_id"] == cid), None),
                             summary=(f"{cid} reading for the hour ending {hour_end.isoformat()} was reported to the Mall ingest without a "
                                      f"matching accepted device-signed record ({reason}) — excluded"),
                             db=sdb)
            sdb.commit()
        finally:
            sdb.close()
        return bad

    return verify

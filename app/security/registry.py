"""Device registry (v20.1).

Secrets stay on the backend: each device's HMAC secret and API token are generated once into
``var/security/device_secrets.json`` (file mode 0600, never in the ZIP, never sent to the iPad). The database keeps
only the SHA-256 digest of the token plus non-secret metadata (tenant, site, stream policy, origin, energy limit).
Existing secrets are never regenerated (Mohammed: "setup refuses to overwrite existing credentials").

Registered devices:
* Mall Use Case (Simulated): one simulated meter per charger (``mall-meter-MALL-01`` …). The energy limit is the
  charger rating × 1 h (a simulation assumption, but a physical bound for that simulated charger).
* Security Test Labs (v20.2): External Research replays the archived ACN aggregate (``lab-logger-OTHERCOMPANY``); the
  Mall has its own lab meters ``mall-lab-MALL-0x`` with synthetic Mall data. No lab crosses workspaces.
* KU: none. No authenticated KU logger exists; KU monthly Facilities imports remain UNSIGNED HISTORICAL IMPORTS.

v21.0: the fictional Mall meters move to the hidden legacy tenant; every workspace has its own Security Test Lab devices
(KU: one virtual test logger; Mall / Bus Station / Government Agency: one test device per real charging post; External
Research: the ACN replay logger). Lab devices only accept TEST streams of a RUNNING lab run of their own workspace.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from app.security import config

LAB_SITE = "SECURITY_LAB_ACN"
MALL_LAB_SITE = "MALL_SECURITY_LAB"          # v20.2 synthetic six-charger lab (retired in v21.0)
RETIRED_DEVICES = {"lab-logger-MALL"} | {f"mall-lab-MALL-0{i}" for i in range(1, 7)}
KU_LAB_SITE = "KU_SECURITY_LAB"
KU_LAB_DEVICE = "lab-ku-logger"


def session_lab_device(workspace: str, post_id: int) -> str:
    return f"lab-{workspace.lower().replace('_', '-')}-post-{post_id}"


def session_lab_site(workspace: str) -> str:
    return f"{workspace}_SECURITY_LAB"


def session_lab_dataset(workspace: str) -> str:
    return f"{workspace}_HIST_TESTCOPY"


def ku_lab_rating() -> tuple[float, str]:
    """Rating of the virtual KU test logger: the most common listed kW of KU Main Campus chargers (verified inventory)."""
    try:
        from app import ku_service as svc
        assets = svc.inventory()["campuses"]["MAIN"]["assets"]
        vals = [a["listed_kw"] for a in assets if a.get("listed_kw")]
        kw = float(max(set(vals), key=vals.count))
        return kw, f"most common listed rating of KU Main Campus chargers ({kw:g} kW, verified KU inventory) × 1 h"
    except Exception:  # noqa: BLE001
        return 22.0, "22 kW configured TEST-device rating (KU inventory unavailable)"


@dataclass(frozen=True)
class DeviceSpec:
    tenant: str
    device_id: str
    site_id: str
    source_dataset: str
    stream_base: str
    stream_policy: str
    data_origin: str
    clock_policy: str
    max_energy_kwh: float
    max_energy_basis: str
    purpose: str
    note: str


def device_specs() -> list[DeviceSpec]:
    """v20.2: every device belongs to exactly one workspace, and every lab replays data of its own workspace only.

    * MALL production: one simulated meter per charger (signed Mall readings).
    * MALL Security Test Lab: one lab meter per charger (synthetic Mall charging data from the Mall simulator with a
      separate seed; TEST streams only). Limit = that charger's rating x 1 h.
    * OTHERCOMPANY (External Research) Security Test Lab: the ACN replay logger (archived EVGuard experiment data).
    * KU: none (KU readings are unsigned historical imports).
    The v20.1 device ``lab-logger-MALL`` (an ACN replay registered under the Mall) is retired by migration
    2026-10-28-reclassify-acn-lab-records and is no longer created.
    """
    from app.mall import config as mcfg
    from app.platform.workspaces import WORKSPACES, SESSION_WORKSPACES
    legacy = config.LEGACY_MALL_TENANT
    out = [DeviceSpec(legacy, f"mall-meter-{c.charger_id}", mcfg.SITE_ID, "MALL_SIM", f"mall-{c.charger_id}", "mall_generation",
                      "simulated", "simulation", float(c.rated_kw),
                      f"{c.charger_id} rating {c.rated_kw:g} kW × 1 h (simulation assumption of the fictional charger)",
                      "production_simulated", f"Retired v20 fictional Mall simulator meter of {c.charger_id} (legacy test utility).")
           for c in mcfg.CHARGERS]
    out.append(DeviceSpec("OTHERCOMPANY", "lab-logger-OTHERCOMPANY", LAB_SITE, "ACN", "lab-acn", "lab_run", "external_replay", "wall",
                          500.0, "illustrative 500 kWh aggregate limit of the archived ACN experiment (not a verified site capacity)",
                          "security_lab", "Security Test Lab — replays the archived external ACN aggregate; TEST data."))
    kw, basis = ku_lab_rating()
    out.append(DeviceSpec("KU", KU_LAB_DEVICE, KU_LAB_SITE, "KU_SYNTHETIC_TEST", KU_LAB_DEVICE, "lab_run", "synthetic_test", "wall",
                          kw, basis, "security_lab",
                          "Virtual KU test logger — SYNTHETIC signed TEST packets only. No KU charging logger exists; KU meter "
                          "records are never touched."))
    rating = config.SESSION_LAB_DEVICE_RATING_KW
    for ws in SESSION_WORKSPACES:
        for pid in WORKSPACES[ws]["post_ids"]:
            dev = session_lab_device(ws, pid)
            out.append(DeviceSpec(ws, dev, session_lab_site(ws), session_lab_dataset(ws), dev, "lab_run", "replay_derived_test", "wall",
                                  rating, f"configured TEST-device rating {rating:g} kW × 1 h (the source does not provide charger ratings)",
                                  "security_lab", f"Security Test Lab device for charging post {pid} — signed TEST packets derived from "
                                                  f"a TEST copy of the post's recorded sessions; the historical records are never modified."))
    return out


def token_digest(token: Any) -> str:
    raw = token if isinstance(token, str) else ""
    return hashlib.sha256(raw.encode("utf-8", "surrogatepass")).hexdigest()


def _read_secrets(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"version": 1, "devices": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def _write_secrets(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def ensure_device_secrets(path: Optional[Path] = None) -> dict[str, Any]:
    """Create secrets for devices that do not have them yet. Never overwrites an existing secret."""
    path = Path(path or config.SECRETS_PATH)
    data = _read_secrets(path)
    changed = False
    for spec in device_specs():
        if spec.device_id not in data["devices"]:
            data["devices"][spec.device_id] = {"tenant": spec.tenant, "secret": secrets.token_urlsafe(48),
                                               "api_token": secrets.token_urlsafe(32)}
            changed = True
    if changed or not path.is_file():
        _write_secrets(path, data)
    return data


def sync_registry(db, path: Optional[Path] = None) -> int:
    """Upsert non-secret device metadata and token digests into sec_devices."""
    from app.security.models import SecDevice
    data = ensure_device_secrets(path)
    n = 0
    for spec in device_specs():
        sec = data["devices"][spec.device_id]
        row = db.get(SecDevice, (spec.tenant, spec.device_id))
        if row is None:
            row = SecDevice(tenant=spec.tenant, device_id=spec.device_id)
            db.add(row)
        row.site_id, row.source_dataset, row.stream_base = spec.site_id, spec.source_dataset, spec.stream_base
        row.stream_policy, row.data_origin, row.clock_policy = spec.stream_policy, spec.data_origin, spec.clock_policy
        row.max_energy_kwh, row.max_energy_basis, row.purpose, row.note = spec.max_energy_kwh, spec.max_energy_basis, spec.purpose, spec.note
        row.token_sha256 = token_digest(sec["api_token"])
        n += 1
    db.commit()
    return n


def device_secret(device_id: str, path: Optional[Path] = None) -> Optional[str]:
    """Backend-only lookup of a device's HMAC key (never returned by any API)."""
    data = _read_secrets(Path(path or config.SECRETS_PATH))
    entry = data["devices"].get(device_id)
    return entry["secret"] if entry else None


def client_credentials(device_id: str, path: Optional[Path] = None) -> Optional[dict[str, str]]:
    """For the co-located simulated device clients (Mall simulator, lab demo) only — read from the private file."""
    data = _read_secrets(Path(path or config.SECRETS_PATH))
    entry = data["devices"].get(device_id)
    return {"secret": entry["secret"], "api_token": entry["api_token"]} if entry else None

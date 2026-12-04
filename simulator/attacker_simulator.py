"""Send a tampered power value and verify quarantine and alert semantics."""

from datetime import datetime, timezone

import requests

from auth_client import API_BASE, login_headers, selected_organization, tenant_site_id


def main():
    organization = selected_organization()
    site_id = tenant_site_id(organization)
    payload = {
        "device_id": f"{site_id}_SIM_ATTACK_DEVICE",
        "site_id": site_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "sequence_id": int(datetime.now(timezone.utc).timestamp()) % 1_000_000_000,
        "energy_kwh": 500.0,
        "power_kw": 999.0,
        "voltage_v": 230.0,
        "current_a": 30.0,
        "session_id": "SIM_ATTACK_SESSION",
        "energy_kind": "incremental",
        "data_mode": "SIMULATED",
        "data_source": "simulator/attacker_simulator.py",
    }
    response = requests.post(
        f"{API_BASE}/api/v1/measurements",
        json=payload,
        headers=login_headers(organization),
        timeout=5,
    )
    response.raise_for_status()
    verdict = response.json()
    print("Backend ingestion verdict:", verdict)
    if verdict.get("status") != "quarantined":
        raise SystemExit("FAIL: anomalous reading was not quarantined")
    if "POWER_OUT_OF_RANGE" not in verdict.get("reason", []):
        raise SystemExit("FAIL: expected POWER_OUT_OF_RANGE validation reason")
    if not verdict.get("alert_id"):
        raise SystemExit("FAIL: quarantine response did not identify a security alert")
    print("PASS: anomalous value was quarantined and linked to a security alert.")


if __name__ == "__main__":
    main()


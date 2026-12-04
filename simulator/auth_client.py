"""Shared authenticated client configuration for the simulator tools."""

from __future__ import annotations

import os
from pathlib import Path

import requests
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

API_BASE = os.getenv("EVISION_API_BASE", "http://127.0.0.1:8000").rstrip("/")

ORGANIZATION_SITES = {
    "KU": "KU_MAIN",
    "OTHERCOMPANY": "OTHERCOMPANY_MAIN",
    "MALL": "MALL_SIM_SITE",
}


def selected_organization(organization=None):
    selected = (organization or os.getenv("EVISION_ORGANIZATION", "KU")).upper()
    if selected not in ORGANIZATION_SITES:
        raise ValueError("EVISION_ORGANIZATION must be KU, OTHERCOMPANY or MALL")
    return selected


def login_headers(organization=None, api_base=None):
    organization = selected_organization(organization)
    prefix = organization
    email = os.getenv(f"{prefix}_LOGIN_EMAIL", "")
    password = os.getenv(f"{prefix}_LOGIN_PASSWORD", "")
    if not email or not password:
        raise RuntimeError(
            f"Set {prefix}_LOGIN_EMAIL and {prefix}_LOGIN_PASSWORD in .env first."
        )
    response = requests.post(
        f"{(api_base or API_BASE).rstrip('/')}/api/v1/auth/login",
        json={"organization": organization, "email": email, "password": password},
        timeout=5,
    )
    response.raise_for_status()
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def tenant_site_id(organization=None):
    organization = selected_organization(organization)
    return ORGANIZATION_SITES[organization]


def selected_data_mode(default="SIMULATED"):
    mode = os.getenv("EVISION_DATA_MODE", default).strip().upper()
    aliases = {"LIVE_KU": "LIVE KU", "KU_INFERRED": "KU INFERRED", "REPLAYED_EXTERNAL": "REPLAYED EXTERNAL"}
    mode = aliases.get(mode, mode)
    allowed = {"LIVE KU", "REPLAYED EXTERNAL", "SIMULATED", "HISTORICAL", "KU INFERRED"}
    if mode not in allowed:
        raise ValueError("EVISION_DATA_MODE must be one of the documented EVision data modes")
    return mode

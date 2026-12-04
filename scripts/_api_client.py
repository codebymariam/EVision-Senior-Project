"""Small authenticated client used by the demo/acceptance scripts."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")
API_BASE = os.getenv("EVISION_API_BASE", "http://127.0.0.1:8000").rstrip("/")
EVIDENCE_DIR = PROJECT_ROOT / "evidence" / "runtime"


class Api:
    def __init__(self, organization: str = "OTHERCOMPANY"):
        prefix = "KU" if organization == "KU" else "OTHERCOMPANY"
        email = os.getenv(f"{prefix}_LOGIN_EMAIL", "")
        password = os.getenv(f"{prefix}_LOGIN_PASSWORD", "")
        if not email or not password:
            sys.exit(f"Set {prefix}_LOGIN_EMAIL / {prefix}_LOGIN_PASSWORD in .env (run scripts/configure_local_auth.py --show).")
        response = requests.post(f"{API_BASE}/api/v1/auth/login",
                                 json={"organization": organization, "email": email, "password": password}, timeout=10)
        if response.status_code != 200:
            sys.exit(f"Login failed ({response.status_code}): {response.text}")
        self.headers = {"Authorization": f"Bearer {response.json()['access_token']}"}

    def get(self, path, **params):
        response = requests.get(f"{API_BASE}{path}", params=params, headers=self.headers, timeout=60)
        return response

    def post(self, path, payload):
        return requests.post(f"{API_BASE}{path}", json=payload, headers=self.headers, timeout=60)

    def ok(self, response):
        if response.status_code >= 400:
            raise SystemExit(f"HTTP {response.status_code} {response.request.method} {response.url}: {response.text[:500]}")
        return response.json()


def save_evidence(name: str, payload: dict) -> Path:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"generated_at": datetime.now(timezone.utc).isoformat(), "api_base": API_BASE, **payload}
    path = EVIDENCE_DIR / f"{name}.json"
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return path


class Checks:
    def __init__(self):
        self.items = []

    def check(self, name, condition, detail=""):
        self.items.append({"check": name, "result": "PASS" if condition else "FAIL", "detail": detail})
        mark = "PASS" if condition else "FAIL"
        print(f"  [{mark}] {name}" + (f" — {detail}" if detail else ""))
        return condition

    @property
    def all_passed(self):
        return all(item["result"] == "PASS" for item in self.items)

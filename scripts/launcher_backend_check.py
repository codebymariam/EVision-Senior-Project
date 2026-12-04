#!/usr/bin/env python3
"""Identify what is serving the EVision port, and check that this copy's .env credentials are accepted.

Used by EVision.command. Prints KEY=VALUE lines only; never prints e-mail addresses, passwords or tokens.

  --probe        STATE=FREE | CURRENT | OTHER_EVISION | OTHER_APP, plus RELEASE= / INSTANCE= when known
  --login-check  LOGIN_OTHERCOMPANY= / LOGIN_KU= / LOGIN_MALL= / LOGIN_BUS_STATION= / LOGIN_GOV_AGENCY= OK | REJECTED | NOT_CONFIGURED | ERROR:<reason>
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.instance import EVISION_RELEASE, instance_id  # noqa: E402


def _env() -> dict[str, str]:
    try:
        from dotenv import dotenv_values
        return {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    except Exception:  # noqa: BLE001
        return {}


def probe(base: str, root: Path = ROOT) -> dict[str, str]:
    try:
        with urllib.request.urlopen(base + "/health", timeout=3) as r:
            body = r.read(65536).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return {"STATE": "OTHER_APP", "DETAIL": f"HTTP {exc.code} on /health"}
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, ConnectionRefusedError) or "refused" in str(reason).lower():
            return {"STATE": "FREE"}
        return {"STATE": "OTHER_APP", "DETAIL": f"no HTTP answer ({type(reason).__name__})"}
    try:
        data = json.loads(body)
    except ValueError:
        return {"STATE": "OTHER_APP", "DETAIL": "/health did not return JSON"}
    if not isinstance(data, dict) or data.get("api") != "healthy":
        return {"STATE": "OTHER_APP", "DETAIL": "/health is not an EVision health response"}
    release = str(data.get("release") or "before-19.2")
    inst = str(data.get("instance_id") or "unknown")
    if data.get("service") == "EVision" and inst == instance_id(root):
        state = "CURRENT"
    elif "databases" in data or data.get("service") == "EVision":
        state = "OTHER_EVISION"          # an EVision backend from another folder / older version
    else:
        state = "OTHER_APP"
    out = {"STATE": state, "RELEASE": release, "INSTANCE": inst, "THIS_RELEASE": EVISION_RELEASE, "THIS_INSTANCE": instance_id(root)}
    return out


def login_check(base: str) -> dict[str, str]:
    env = _env()
    out = {}
    for org, prefix in (("OTHERCOMPANY", "OTHERCOMPANY"), ("KU", "KU"), ("MALL", "MALL"), ("BUS_STATION", "BUS_STATION"),
                        ("GOV_AGENCY", "GOV_AGENCY")):
        email, password = env.get(f"{prefix}_LOGIN_EMAIL"), env.get(f"{prefix}_LOGIN_PASSWORD")
        if not email or not password or password.startswith("REPLACE_WITH_"):
            out[f"LOGIN_{org}"] = "NOT_CONFIGURED"
            continue
        req = urllib.request.Request(base + "/api/v1/auth/login", method="POST",
                                     data=json.dumps({"organization": org, "email": email, "password": password}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                ok = r.status == 200 and "access_token" in json.loads(r.read().decode() or "{}")
                out[f"LOGIN_{org}"] = "OK" if ok else "ERROR:unexpected-response"
        except urllib.error.HTTPError as exc:
            out[f"LOGIN_{org}"] = "REJECTED" if exc.code in (401, 403) else f"ERROR:HTTP{exc.code}"
        except Exception as exc:  # noqa: BLE001
            out[f"LOGIN_{org}"] = f"ERROR:{type(exc).__name__}"
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--login-check", action="store_true")
    a = ap.parse_args()
    base = f"http://127.0.0.1:{a.port}"
    res = {}
    if a.probe:
        res.update(probe(base))
    if a.login_check:
        res.update(login_check(base))
    for k, v in res.items():
        print(f"{k}={v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Create private local demo credentials when .env still has placeholders."""

from __future__ import annotations

import argparse
import secrets
import shutil
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values, set_key


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = PROJECT_ROOT / ".env"
EXAMPLE_PATH = PROJECT_ROOT / ".env.example"
DEFAULT_EMAILS = {
    "KU_LOGIN_EMAIL": "ku@evision.ae",
    "OTHERCOMPANY_LOGIN_EMAIL": "research@evision.ae",
    "MALL_LOGIN_EMAIL": "mall@evision.ae",
    "BUS_STATION_LOGIN_EMAIL": "bus@evision.ae",
    "GOV_AGENCY_LOGIN_EMAIL": "gov@evision.ae",
}
# v21.0: database URLs added once to an older .env (existing values are never changed).
EXTRA_DATABASES = {
    "MALL_HISTORY_DATABASE_URL": "evision_mall_history",
    "BUS_STATION_DATABASE_URL": "evision_bus_station",
    "GOV_AGENCY_DATABASE_URL": "evision_government_agency",
    "PLATFORM_DATABASE_URL": "evision_platform",
}
ORGS = (("KU", "KU_LOGIN_EMAIL", "KU_LOGIN_PASSWORD"),
        ("OTHERCOMPANY", "OTHERCOMPANY_LOGIN_EMAIL", "OTHERCOMPANY_LOGIN_PASSWORD"),
        ("MALL", "MALL_LOGIN_EMAIL", "MALL_LOGIN_PASSWORD"),
        ("BUS_STATION", "BUS_STATION_LOGIN_EMAIL", "BUS_STATION_LOGIN_PASSWORD"),
        ("GOV_AGENCY", "GOV_AGENCY_LOGIN_EMAIL", "GOV_AGENCY_LOGIN_PASSWORD"))


@dataclass
class AuthSetupResult:
    values: dict[str, str]
    generated_passwords: dict[str, str]
    generated_token_secret: bool


def _is_placeholder(value: str | None) -> bool:
    return value is None or not value.strip() or value.strip().startswith("REPLACE_WITH_")


def _write_value(env_path: Path, key: str, value: str, values: dict[str, str]) -> None:
    set_key(str(env_path), key, value, quote_mode="always")
    values[key] = value


def configure_local_auth(
    env_path: Path = ENV_PATH,
    example_path: Path = EXAMPLE_PATH,
) -> AuthSetupResult:
    env_path = Path(env_path)
    example_path = Path(example_path)
    if not env_path.exists():
        if not example_path.is_file():
            raise FileNotFoundError(f"Missing environment template: {example_path}")
        shutil.copyfile(example_path, env_path)

    values = {key: value or "" for key, value in dotenv_values(env_path).items()}
    generated_passwords: dict[str, str] = {}

    for key, default_email in DEFAULT_EMAILS.items():
        if _is_placeholder(values.get(key)):
            _write_value(env_path, key, default_email, values)

    # v20.0: the Mall Use Case (Simulated) database. Added once to an older .env (existing values are never changed).
    if _is_placeholder(values.get("MALL_DATABASE_URL")):
        ext = values.get("OTHERCOMPANY_DATABASE_URL") or "postgresql+psycopg2://localhost:5432/evision_othercompany"
        base, _, name = ext.rpartition("/")
        mall_url = (base + "/evision_mall") if name.split("?")[0] == "evision_othercompany" else "postgresql+psycopg2://localhost:5432/evision_mall"
        _write_value(env_path, "MALL_DATABASE_URL", mall_url, values)

    # v20.1: the security-monitoring database (Mohammed's EVGuard integration). Added once; existing values never change.
    if _is_placeholder(values.get("SECURITY_DATABASE_URL")):
        ext = values.get("OTHERCOMPANY_DATABASE_URL") or "postgresql+psycopg2://localhost:5432/evision_othercompany"
        base, _, name = ext.rpartition("/")
        sec_url = (base + "/evision_security") if name.split("?")[0] == "evision_othercompany" else "postgresql+psycopg2://localhost:5432/evision_security"
        _write_value(env_path, "SECURITY_DATABASE_URL", sec_url, values)

    for key, dbname in EXTRA_DATABASES.items():
        if _is_placeholder(values.get(key)):
            ext = values.get("OTHERCOMPANY_DATABASE_URL") or "postgresql+psycopg2://localhost:5432/evision_othercompany"
            base, _, name = ext.rpartition("/")
            url = (base + "/" + dbname) if name.split("?")[0] == "evision_othercompany" else f"postgresql+psycopg2://localhost:5432/{dbname}"
            _write_value(env_path, key, url, values)

    for key in [p for _, _, p in ORGS]:
        current = values.get(key, "")
        if _is_placeholder(current) or len(current.strip()) < 12:
            password = secrets.token_urlsafe(18)
            _write_value(env_path, key, password, values)
            generated_passwords[key] = password

    token_secret = values.get("EVISION_TOKEN_SECRET", "")
    generated_token_secret = _is_placeholder(token_secret) or len(token_secret.strip()) < 32
    if generated_token_secret:
        _write_value(env_path, "EVISION_TOKEN_SECRET", secrets.token_urlsafe(48), values)

    try:
        env_path.chmod(0o600)
    except OSError:
        # Some filesystems do not support POSIX permission bits.
        pass

    return AuthSetupResult(values, generated_passwords, generated_token_secret)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--show",
        action="store_true",
        help="print the local organization emails and passwords from .env",
    )
    args = parser.parse_args()

    try:
        result = configure_local_auth()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    if result.generated_passwords:
        print("Generated private local demo login passwords and saved them in .env:")
        for organization, _, key in ORGS:
            if key in result.generated_passwords:
                print(f"{organization}: new local password generated (shown by ./EVision.command credentials)")
    elif result.generated_token_secret:
        print("Generated a private EVision token secret in .env; existing login passwords were kept.")
    else:
        print("Local login configuration is ready; existing credentials were kept.")

    if args.show:
        print("Credentials stored in this local .env:")
        for organization, email_key, password_key in ORGS:
            print(f"{organization}: {result.values.get(email_key, '')} / {result.values.get(password_key, '')}")
    elif result.generated_passwords:
        print("Save these passwords for dashboard sign-in. They are not included in the ZIP.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

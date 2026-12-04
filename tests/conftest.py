"""Safety guard for the test suite. pytest loads this file before any test module.

The app reads its database addresses from the *_DATABASE_URL variables and from .env, and load_dotenv() never replaces
a variable that is already set. This guard sets every one of them first:
  * KU and External Research -> throwaway SQLite files in a temporary folder;
  * Mall, Mall history, Bus Station, Government Agency, the platform store and the security log -> addresses that
    nothing listens on.
So no test can read or write a real EVision database (or add rows to the real security audit log).

The PostgreSQL integration tests (test_security_integration.py, test_v21_workspaces.py) build their own throwaway
databases (evision_security_test, evision_ku_v21test) and are skipped unless you opt in:

    EVISION_TESTS_USE_POSTGRES=1 python -m pytest -q

With the opt-in they reach the PostgreSQL server named in .env through EVISION_TEST_SERVER_<WORKSPACE>;
test_v21_workspaces also copies evision_ku with pg_dump (read-only) and checks that its fingerprint is unchanged.
"""
import os
import tempfile
from pathlib import Path

from dotenv import dotenv_values

KEYS = ("KU", "OTHERCOMPANY", "MALL", "MALL_HISTORY", "BUS_STATION", "GOV_AGENCY", "PLATFORM", "SECURITY")
_configured = {**dotenv_values(Path(__file__).resolve().parents[1] / ".env"), **os.environ}
_use_postgres = os.getenv("EVISION_TESTS_USE_POSTGRES") == "1"
_tmp = Path(tempfile.mkdtemp(prefix="evision-tests-"))

for key in KEYS:
    name = f"{key}_DATABASE_URL"
    configured = str(_configured.get(name) or "")
    if _use_postgres and configured.startswith("postgresql"):
        os.environ[f"EVISION_TEST_SERVER_{key}"] = configured
    os.environ[name] = (f"sqlite:///{_tmp / (key.lower() + '.sqlite')}" if key in ("KU", "OTHERCOMPANY")
                        else f"postgresql+psycopg2://127.0.0.1:1/evision_tests_blocked_{key.lower()}")

os.environ.setdefault("EVISION_TOKEN_SECRET", "test-only-random-secret-0123456789abcdef")

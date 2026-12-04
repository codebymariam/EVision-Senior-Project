"""Database access for the v21.0 platform.

* One HISTORY database per session workspace (Mall, Bus Station, Government Agency) — immutable imported evidence.
* One PLATFORM database (evision_platform) — workspace-scoped working records (replay, forecasts, simulations, tariffs …).

URLs come from .env (added once by scripts/configure_local_auth.py). Every URL is checked so that no platform store can
point at evision_ku, evision_othercompany, evision_mall (legacy simulator) or evision_security, nor at another workspace's
history database.
"""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from typing import Iterator, Optional

from dotenv import load_dotenv
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.platform.models import IMMUTABLE_TABLES, HistBase, PlatBase

load_dotenv()

HISTORY_ENV = {"MALL": ("MALL_HISTORY_DATABASE_URL", "evision_mall_history"),
               "BUS_STATION": ("BUS_STATION_DATABASE_URL", "evision_bus_station"),
               "GOV_AGENCY": ("GOV_AGENCY_DATABASE_URL", "evision_government_agency")}
PLATFORM_ENV = ("PLATFORM_DATABASE_URL", "evision_platform")
PROTECTED = {"evision_ku", "evision_othercompany", "evision_mall", "evision_security"}


class PlatformStoreError(RuntimeError):
    pass


def _default_url(dbname: str) -> str:
    ext = os.getenv("OTHERCOMPANY_DATABASE_URL") or "postgresql+psycopg2://localhost:5432/evision_othercompany"
    base, _, name = ext.rpartition("/")
    return (base + "/" + dbname) if name.split("?")[0] == "evision_othercompany" else f"postgresql+psycopg2://localhost:5432/{dbname}"


def url_for(target: str) -> str:
    if target == "PLATFORM":
        key, dbname = PLATFORM_ENV
    else:
        key, dbname = HISTORY_ENV[target]
    url = os.getenv(key) or _default_url(dbname)
    u = make_url(url)
    name = (u.database or "").lower()
    if not url.startswith("sqlite") and name in PROTECTED:
        raise PlatformStoreError(f"{key} points at {name}; the platform needs its own database ({dbname}).")
    others = [os.getenv(k) or _default_url(d) for t, (k, d) in HISTORY_ENV.items() if t != target]
    if target != "PLATFORM":
        others.append(os.getenv(PLATFORM_ENV[0]) or _default_url(PLATFORM_ENV[1]))
    if not url.startswith("sqlite:///:memory:") and any(make_url(o).render_as_string(hide_password=False) ==
                                                        u.render_as_string(hide_password=False) for o in others):
        raise PlatformStoreError(f"{key} must be a separate database.")
    return url


_engines: dict[str, Engine] = {}
_factories: dict[str, sessionmaker] = {}
_lock = threading.Lock()


def engine(target: str) -> Engine:
    with _lock:
        if target not in _engines:
            url = url_for(target)
            opts = {"pool_pre_ping": True}
            if url.startswith("sqlite:"):
                opts["connect_args"] = {"check_same_thread": False}
            _engines[target] = create_engine(url, **opts)
            _factories[target] = sessionmaker(autocommit=False, autoflush=False, bind=_engines[target])
        return _engines[target]


def use_engine(target: str, e: Engine) -> None:
    """Tests: bind a store to another engine (SQLite or a throw-away PostgreSQL test database)."""
    with _lock:
        _engines[target] = e
        _factories[target] = sessionmaker(autocommit=False, autoflush=False, bind=e)


def reset_engines() -> None:
    with _lock:
        _engines.clear()
        _factories.clear()


@contextmanager
def session(target: str) -> Iterator[Session]:
    engine(target)
    s = _factories[target]()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def history(workspace: str):
    if workspace not in HISTORY_ENV:
        raise PlatformStoreError(f"{workspace} has no session-history database")
    return session(workspace)


def platform():
    return session("PLATFORM")


_IMMUTABLE_SQL = """
CREATE OR REPLACE FUNCTION evision_refuse_change() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'EVision: % on % refused — imported historical source records are immutable', TG_OP, TG_TABLE_NAME;
END; $$ LANGUAGE plpgsql;
"""


def ensure_history_schema(workspace: str) -> None:
    e = engine(workspace)
    HistBase.metadata.create_all(e)
    if e.dialect.name == "postgresql":
        with e.begin() as c:
            c.execute(text(_IMMUTABLE_SQL))
            for t in IMMUTABLE_TABLES:
                if t == "hist_posts":
                    continue           # the post registry is written once by the importer (counts), then frozen below
                c.execute(text(f"DROP TRIGGER IF EXISTS {t}_immutable ON {t}"))
                c.execute(text(f"CREATE TRIGGER {t}_immutable BEFORE UPDATE OR DELETE ON {t} "
                               f"FOR EACH ROW EXECUTE FUNCTION evision_refuse_change()"))
                c.execute(text(f"DROP TRIGGER IF EXISTS {t}_no_truncate ON {t}"))
                c.execute(text(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} "
                               f"FOR EACH STATEMENT EXECUTE FUNCTION evision_refuse_change()"))


def freeze_posts(workspace: str) -> None:
    e = engine(workspace)
    if e.dialect.name == "postgresql":
        with e.begin() as c:
            c.execute(text("DROP TRIGGER IF EXISTS hist_posts_immutable ON hist_posts"))
            c.execute(text("CREATE TRIGGER hist_posts_immutable BEFORE UPDATE OR DELETE ON hist_posts "
                           "FOR EACH ROW EXECUTE FUNCTION evision_refuse_change()"))


# v21.5 — additive columns on existing platform tables (never drops or rewrites anything).
ADDITIVE_COLUMNS = [("plat_tariffs", "activated_virtual_at", "TIMESTAMP WITHOUT TIME ZONE", "DATETIME")]


def ensure_platform_schema() -> None:
    e = engine("PLATFORM")
    PlatBase.metadata.create_all(e)
    from sqlalchemy import inspect
    insp = inspect(e)
    for table, column, pg_type, sqlite_type in ADDITIVE_COLUMNS:
        if column in {c["name"] for c in insp.get_columns(table)}:
            continue
        with e.begin() as c:
            if e.dialect.name == "postgresql":
                c.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {pg_type}"))
            else:
                c.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sqlite_type}"))


def _sqlite_immutability(e: Engine) -> None:
    """SQLite (tests): the same insert-only guarantee via triggers."""
    with e.begin() as c:
        for t in IMMUTABLE_TABLES:
            if t == "hist_posts":
                continue
            c.execute(text(f"CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t} "
                           f"BEGIN SELECT RAISE(ABORT, 'EVision: imported historical source records are immutable'); END"))
            c.execute(text(f"CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t} "
                           f"BEGIN SELECT RAISE(ABORT, 'EVision: imported historical source records are immutable'); END"))


def ensure_history_schema_any(workspace: str) -> None:
    ensure_history_schema(workspace)
    e = engine(workspace)
    if e.dialect.name == "sqlite":
        _sqlite_immutability(e)


def status() -> dict[str, str]:
    out = {}
    for t in list(HISTORY_ENV) + ["PLATFORM"]:
        try:
            with engine(t).connect() as c:
                c.execute(text("SELECT 1"))
            out[t] = "connected"
        except Exception as exc:  # noqa: BLE001
            out[t] = f"unavailable: {type(exc).__name__}"
    return out

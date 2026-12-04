"""Storage for the Mall Use Case (Simulated): its own PostgreSQL database, never evision_ku or evision_othercompany."""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator, Optional

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

load_dotenv()

DEFAULT_URL = "postgresql+psycopg2://localhost:5432/evision_mall"
PROTECTED = ("evision_ku", "evision_othercompany")


class MallStoreError(RuntimeError):
    pass


def mall_url() -> str:
    return os.getenv("MALL_DATABASE_URL") or DEFAULT_URL


def check_url(url: str) -> str:
    """Refuse any URL that points at the KU or External Research database."""
    u = make_url(url)
    name = (u.database or "").lower()
    if name in PROTECTED:
        raise MallStoreError(f"MALL_DATABASE_URL points at {name}; the Mall Use Case needs its own database (evision_mall).")
    for key in ("KU_DATABASE_URL", "OTHERCOMPANY_DATABASE_URL"):
        other = os.getenv(key)
        if other and make_url(other).render_as_string(hide_password=False) == u.render_as_string(hide_password=False):
            raise MallStoreError(f"MALL_DATABASE_URL equals {key}; use a separate database.")
    return url


_engine: Optional[Engine] = None
_factory: Optional[sessionmaker] = None


def engine() -> Engine:
    global _engine, _factory
    if _engine is None:
        url = check_url(mall_url())
        opts = {"pool_pre_ping": True}
        if url.startswith("sqlite:"):
            opts["connect_args"] = {"check_same_thread": False}
        _engine = create_engine(url, **opts)
        _factory = sessionmaker(autocommit=False, autoflush=False, bind=_engine)
    return _engine


def use_engine(e: Engine) -> None:
    """Tests: bind the store to another engine (e.g. SQLite in memory)."""
    global _engine, _factory
    _engine = e
    _factory = sessionmaker(autocommit=False, autoflush=False, bind=e)


def ensure_schema() -> None:
    from app import planning_store as ps
    from app.mall.models import MallBase
    e = engine()
    if e.dialect.name == "postgresql":
        with e.connect() as c:
            from sqlalchemy import text
            name = c.execute(text("SELECT current_database()")).scalar()
        if name in PROTECTED:
            raise MallStoreError(f"Refusing to create Mall tables in {name}.")
    MallBase.metadata.create_all(bind=e)
    ps.ensure_tables(e)                     # EV growth scenarios / outlook records (context MALL:SITE)


def open_session() -> Session:
    engine()
    return _factory()


@contextmanager
def session_scope() -> Iterator[Session]:
    s = open_session()
    try:
        yield s
    finally:
        s.close()

"""Separate PostgreSQL storage for security records.

Workspace identity comes from the signed-in session. Security records are kept
apart from source-history databases, with tenant filtering on every API query."""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator, Optional

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

load_dotenv()

DEFAULT_URL = "postgresql+psycopg2://localhost:5432/evision_security"
PROTECTED = ("evision_ku", "evision_othercompany", "evision_mall")


class SecurityStoreError(RuntimeError):
    pass


def security_url() -> str:
    return os.getenv("SECURITY_DATABASE_URL") or DEFAULT_URL


def check_url(url: str) -> str:
    u = make_url(url)
    name = (u.database or "").lower()
    if name in PROTECTED:
        raise SecurityStoreError(f"SECURITY_DATABASE_URL points at {name}; security data needs its own database (evision_security).")
    for key in ("KU_DATABASE_URL", "OTHERCOMPANY_DATABASE_URL", "MALL_DATABASE_URL"):
        other = os.getenv(key)
        if other and make_url(other).render_as_string(hide_password=False) == u.render_as_string(hide_password=False):
            raise SecurityStoreError(f"SECURITY_DATABASE_URL equals {key}; use a separate database.")
    return url


_engine: Optional[Engine] = None
_factory: Optional[sessionmaker] = None


def engine() -> Engine:
    global _engine, _factory
    if _engine is None:
        url = check_url(security_url())
        _engine = create_engine(url, pool_pre_ping=True)
        _factory = sessionmaker(autocommit=False, autoflush=False, bind=_engine)
    return _engine


def use_engine(e: Engine) -> None:
    """Tests: bind to a dedicated test database."""
    global _engine, _factory
    _engine = e
    _factory = sessionmaker(autocommit=False, autoflush=False, bind=e)


def ensure_schema() -> None:
    from app.security.models import SecurityBase
    e = engine()
    if e.dialect.name == "postgresql":
        with e.connect() as c:
            name = c.execute(text("SELECT current_database()")).scalar()
        if name in PROTECTED:
            raise SecurityStoreError(f"Refusing to create security tables in {name}.")
    SecurityBase.metadata.create_all(bind=e)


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

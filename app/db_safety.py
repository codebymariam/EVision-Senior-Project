"""Guards that keep the protected KU database out of External Research tooling."""

from __future__ import annotations

from sqlalchemy.engine import make_url


PROTECTED_KU_DATABASE = "evision_ku"
EXTERNAL_RESEARCH_DATABASE = "evision_othercompany"


class UnsafeDatabaseTarget(RuntimeError):
    """Raised when a destructive/import tool is pointed at the wrong database."""


def database_name(url: str) -> str:
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite":
        return parsed.database or ""
    return parsed.database or ""


def require_external_research_target(
    url: str,
    ku_url: str | None = None,
    allow_sqlite_for_tests: bool = False,
) -> str:
    """Return the database name only if it is exactly evision_othercompany.

    * evision_ku is always refused.
    * Any other PostgreSQL database name is refused.
    * The URL must not equal the configured KU URL.
    * SQLite is refused unless the caller explicitly opts in for tests.
    """
    parsed = make_url(url)
    backend = parsed.get_backend_name()
    name = parsed.database or ""
    if PROTECTED_KU_DATABASE in name.lower():
        raise UnsafeDatabaseTarget(f"Refusing to operate on protected KU database ({name}).")
    if ku_url and make_url(ku_url).render_as_string(hide_password=False) == parsed.render_as_string(hide_password=False):
        raise UnsafeDatabaseTarget("Target URL is identical to KU_DATABASE_URL; refusing.")
    if backend == "sqlite":
        if not allow_sqlite_for_tests:
            raise UnsafeDatabaseTarget("SQLite target refused (only allowed with an explicit test flag).")
        return name
    if backend != "postgresql":
        raise UnsafeDatabaseTarget(f"Unsupported backend {backend!r}.")
    if name != EXTERNAL_RESEARCH_DATABASE:
        raise UnsafeDatabaseTarget(
            f"Target database must be exactly {EXTERNAL_RESEARCH_DATABASE!r}; got {name!r}."
        )
    return name

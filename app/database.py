import os

from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker
from dotenv import load_dotenv


load_dotenv()


DATABASE_URLS = {
    "KU": os.getenv(
        "KU_DATABASE_URL",
        "postgresql+psycopg2://postgres@localhost/evision_ku",
    ),
    "OTHERCOMPANY": os.getenv(
        "OTHERCOMPANY_DATABASE_URL",
        "postgresql+psycopg2://postgres@localhost/evision_othercompany",
    ),
}


def _engine_options(url: str) -> dict:
    options = {"pool_pre_ping": True}
    if url.startswith("sqlite:"):
        options["connect_args"] = {"check_same_thread": False}
    return options


engines = {
    organization: create_engine(url, **_engine_options(url))
    for organization, url in DATABASE_URLS.items()
}

session_factories = {
    organization: sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine,
    )
    for organization, engine in engines.items()
}

Base = declarative_base()


def create_all_databases():
    if DATABASE_URLS["KU"] == DATABASE_URLS["OTHERCOMPANY"]:
        raise ValueError(
            "KU_DATABASE_URL and OTHERCOMPANY_DATABASE_URL must point to "
            "separate databases."
        )
    postgres_identities = {}
    for organization, engine in engines.items():
        if engine.dialect.name != "postgresql":
            continue
        with engine.connect() as connection:
            database_name, server_address, server_port = connection.execute(
                text(
                    "SELECT current_database(), "
                    "inet_server_addr()::text, inet_server_port()"
                )
            ).one()
        server_address = server_address or engine.url.host or "local-socket"
        server_port = server_port or engine.url.port or 5432
        postgres_identities[organization] = (
            database_name,
            server_address,
            server_port,
        )
    if (
        len(postgres_identities) > 1
        and len(set(postgres_identities.values())) != len(postgres_identities)
    ):
        raise ValueError(
            "KU_DATABASE_URL and OTHERCOMPANY_DATABASE_URL resolve to the "
            "same PostgreSQL database. Configure two separate databases."
        )
    # Importing the model module registers all tables on Base.metadata.
    from app import models as _models  # noqa: F401
    from app.research_models import ResearchBase

    for engine in engines.values():
        # Shared operational schema (unchanged from v17; no new KU tables).
        Base.metadata.create_all(bind=engine)
    # External Research tables exist ONLY in evision_othercompany. The
    # protected KU database never receives them.
    ResearchBase.metadata.create_all(bind=engines["OTHERCOMPANY"])


def open_tenant_session(organization: str):
    factory = session_factories.get(organization)
    if factory is None:
        raise KeyError(f"Unknown organization: {organization}")
    return factory()

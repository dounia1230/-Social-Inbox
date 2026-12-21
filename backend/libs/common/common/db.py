"""Database helpers shared by the services.

Rule from the architecture: one PostgreSQL database, one *schema* per service,
and a service never reads another service's tables.

The tests run on SQLite, which has no schemas: `schema_translate_map` simply
drops the schema name there, so the same models work on both databases.
"""

from collections.abc import Iterator

from sqlalchemy import Engine, MetaData, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool


def make_base(schema: str) -> type[DeclarativeBase]:
    """Return a declarative Base whose tables all live in `schema`."""

    class Base(DeclarativeBase):
        metadata = MetaData(schema=schema)

    return Base


def create_db_engine(url: str, schema: str) -> Engine:
    if url.startswith("sqlite"):
        engine = create_engine(
            url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,  # in-memory SQLite: keep one shared connection
        )
        return engine.execution_options(schema_translate_map={schema: None})
    return create_engine(url, pool_pre_ping=True)


def init_db(engine: Engine, metadata: MetaData, schema: str, extensions: tuple[str, ...] = ()) -> None:
    """Create the service's schema (PostgreSQL only), extensions and tables.

    For this school project `create_all` is enough; Alembic migrations can be
    added later without changing the models.
    """
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            for ext in extensions:  # e.g. pgvector, even on a database created before init.sql
                conn.execute(text(f"CREATE EXTENSION IF NOT EXISTS {ext}"))
            conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
    metadata.create_all(engine)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """FastAPI dependency body: one session per request, always closed."""
    session = factory()
    try:
        yield session
    finally:
        session.close()

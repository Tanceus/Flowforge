"""SQLAlchemy engine and session factory."""

import logging

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


def _build_engine(url: str):
    if url.startswith("sqlite"):
        return create_engine(
            url,
            connect_args={"check_same_thread": False, "timeout": 30},
        )
    return create_engine(url, pool_pre_ping=True)


engine = _build_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


@event.listens_for(engine, "connect")
def _on_connect(dbapi_connection, _connection_record):
    module_name = type(dbapi_connection).__module__
    if not module_name.startswith("sqlite3"):
        return
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(attempts: int = 10) -> None:
    """Create tables. Retries so Docker can start before Postgres accepts connections."""
    import time

    from app import models  # noqa: F401

    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            Base.metadata.create_all(bind=engine)
            _add_edge_sort_order()
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return
        except OperationalError as exc:
            last_error = exc
            logger.warning("Database not ready (attempt %s/%s)", attempt, attempts)
            time.sleep(1)
    raise RuntimeError("Database did not become ready") from last_error


def _add_edge_sort_order() -> None:
    """create_all never alters a table, so databases from before this column need it added."""
    columns = {column["name"] for column in inspect(engine).get_columns("workflow_edges")}
    if "sort_order" in columns:
        return
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE workflow_edges ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0"))

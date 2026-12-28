"""SQLite connection settings shared by the application and Alembic."""

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import URL, Engine, create_engine, event
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parent.parent


def make_engine(path: Path | None = None) -> Engine:
    if path is None:
        path = Path(os.getenv("CLOUDVAULT_DB_PATH", "data/cloudvault.sqlite3"))
    path = ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(URL.create("sqlite", database=str(path)))

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection, _record):
        # SQLite enforces foreign keys per connection, outside a transaction.
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        # Let SQLAlchemy start transactions explicitly, including for migration DDL.
        connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def begin_transaction(connection):
        connection.exec_driver_sql("BEGIN")

    return engine


def get_database(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session


Database = Annotated[Session, Depends(get_database)]

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.database import make_engine


@pytest.fixture
def migration_config(tmp_path):
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["db_path"] = tmp_path / "test.sqlite3"
    return config


@pytest.fixture
def database(migration_config):
    command.upgrade(migration_config, "head")
    engine = make_engine(migration_config.attributes["db_path"])
    try:
        yield engine
    finally:
        engine.dispose()

from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config

from app.database import make_engine
from app.main import app


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client(monkeypatch, migration_config):
    monkeypatch.setenv("CLOUDVAULT_DB_PATH", str(migration_config.attributes["db_path"]))
    monkeypatch.setenv(
        "CLOUDVAULT_DOCUMENT_DIR", str(migration_config.attributes["db_path"].parent / "objects")
    )
    monkeypatch.delenv("CLOUDVAULT_KEY_PATH", raising=False)
    monkeypatch.setenv("CLOUDVAULT_ORIGIN", "http://test")
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield client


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

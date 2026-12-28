"""Cross-account and disclosure checks across the complete local API."""

import logging
import os
import subprocess
import sys
from io import BytesIO
from uuid import uuid4

import httpx
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image

from app.main import app
from app.security.encryption import VaultCipher
from tests.helpers import sign_in

pytestmark = pytest.mark.anyio
CREDENTIALS = "/api/v1/credentials"
DOCUMENTS = "/api/v1/documents"


@pytest.fixture
async def accounts(client, database):
    app.state.vault_cipher = VaultCipher(AESGCM.generate_key(256))
    await sign_in(client, "alice@example.com")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as other:
        await sign_in(other, "bob@example.com")
        yield client, other


async def test_two_vaults_isolate_all_record_operations(accounts, caplog):
    caplog.set_level(logging.INFO)
    alice, bob = accounts
    image = BytesIO()
    Image.new("RGB", (8, 8), "blue").save(image, format="PNG")
    payload = image.getvalue()
    secret = "Fictional vault password 42!"
    key = str(uuid4())
    records = []
    for user, name in ((alice, "Alice"), (bob, "Bob")):
        credential = await user.post(
            CREDENTIALS,
            json={"title": name, "username": "demo", "category": name, "password": secret},
        )
        document = await user.post(
            DOCUMENTS,
            files={"file": (name + ".png", payload, "image/png")},
            headers={"Idempotency-Key": key},
        )
        assert credential.status_code == document.status_code == 201
        assert "password" not in credential.json()
        records.append((credential.json(), document.json()))

    for user, own, foreign in ((alice, *records), (bob, *reversed(records))):
        credential, document = own
        assert (await user.get(CREDENTIALS)).json() == [credential]
        assert (await user.get(DOCUMENTS)).json() == [document]
        assert (await user.get(CREDENTIALS + "/categories")).json() == [credential["category"]]
        search = await user.post(CREDENTIALS + "/search", json={"query": foreign[0]["title"]})
        assert search.json() == []
        target = CREDENTIALS + "/" + foreign[0]["id"]
        file = DOCUMENTS + "/" + foreign[1]["id"]
        for result in (
            await user.get(target),
            await user.post(target + "/reveal"),
            await user.patch(target, json={"title": "Changed"}),
            await user.delete(target),
            await user.get(file + "/download"),
            await user.delete(file),
        ):
            assert result.status_code == 404
            assert result.headers["cache-control"] == "no-store"
        assert (await user.get(CREDENTIALS + "/" + credential["id"])).json() == credential
        reveal = await user.post(CREDENTIALS + "/" + credential["id"] + "/reveal")
        assert reveal.json() == {"password": secret}
        download = await user.get(DOCUMENTS + "/" + document["id"] + "/download")
        assert download.content == payload

    assert records[0][1]["id"] != records[1][1]["id"]
    assert secret not in caplog.text
    for user in accounts:
        assert user.headers["X-CSRF-Token"] not in caplog.text
        assert user.cookies["cloudvault_session"] not in caplog.text


async def test_cross_session_csrf_and_logout_do_not_affect_other_account(accounts):
    alice, bob = accounts
    token = alice.headers["X-CSRF-Token"]
    result = await bob.post("/api/v1/auth/logout", headers={"X-CSRF-Token": token})
    assert result.status_code == 403
    assert (await alice.post("/api/v1/auth/logout")).status_code == 204
    for endpoint in (CREDENTIALS, DOCUMENTS, CREDENTIALS + "/categories"):
        assert (await alice.get(endpoint)).status_code == 401
        assert (await bob.get(endpoint)).status_code == 200
    assert (await bob.get("/api/v1/auth/me")).json()["email"] == "bob@example.com"


async def test_openapi_only_exposes_public_contracts(client):
    schema = (await client.get("/openapi.json")).json()
    assert all(path == "/health" or path.startswith("/api/v1/") for path in schema["paths"])
    models = schema["components"]["schemas"]
    assert set(models["Account"]["properties"]) == {"id", "email"}
    assert set(models["DocumentView"]["properties"]) == {
        "id",
        "filename",
        "content_type",
        "size_bytes",
        "created_at",
    }
    for name in ("Login", "Registration", "CredentialCreate", "StrengthInput"):
        assert models[name]["properties"]["password"]["writeOnly"] is True
    update_password = models["CredentialUpdate"]["properties"]["password"]["anyOf"]
    assert next(field for field in update_password if field["type"] == "string")["writeOnly"]
    for name in (
        "password_hash",
        "token_digest",
        "encrypted_metadata",
        "encrypted_password",
        "content_digest",
        "CLOUDVAULT_KEY_PATH",
        "AWS_SECRET_ACCESS_KEY",
    ):
        assert name not in str(schema)


def test_production_hides_schema_and_documentation():
    # The profile is selected during import, before startup or storage configuration.
    code = """
import asyncio
import httpx
from app.main import app

async def check():
    app.state.production = True
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://test") as client:
        for path in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"):
            assert (await client.get(path)).status_code == 404
        home = await client.get("/")
        assert home.status_code == 200 and "API documentation" not in home.text
        assert "unsafe-inline" not in home.headers["content-security-policy"]

asyncio.run(check())
"""
    subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "CLOUDVAULT_ENV": "production"},
        check=True,
    )

from uuid import UUID, uuid4

import httpx
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.main import app
from app.models import Credential
from app.security.encryption import VaultCipher, VaultField

pytestmark = pytest.mark.anyio
BASE = "/api/v1/credentials"
AUTH = "/api/v1/auth"
ITEM = {
    "title": "Fictional portal",
    "username": "vault-demo-owner",
    "url": "https://example.com/fictional",
    "category": "Demo category",
    "password": "  Fictional secret 🔑  ",
}


async def sign_in(client, email):
    client.headers["Origin"] = "http://test"
    token = await client.get(f"{AUTH}/csrf")
    client.headers["X-CSRF-Token"] = token.json()["csrf_token"]
    account = {"email": email, "password": "Fictional login password"}
    assert (await client.post(f"{AUTH}/register", json=account)).status_code == 202
    login = await client.post(f"{AUTH}/login", json=account)
    assert login.status_code == 200
    token = await client.get(f"{AUTH}/csrf")
    client.headers["X-CSRF-Token"] = token.json()["csrf_token"]
    return UUID(login.json()["id"])


@pytest.fixture
async def owner(client, database):
    # The client lifespan owns this state and removes it on shutdown.
    app.state.vault_cipher = VaultCipher(AESGCM.generate_key(256))
    await sign_in(client, "owner@example.com")
    return client


async def test_create_list_and_detail_return_only_metadata(owner):
    assert (await owner.get(BASE)).json() == []
    created = await owner.post(BASE, json=ITEM)
    assert created.status_code == 201
    view = created.json()
    assert set(view) == {"id", "title", "username", "url", "category", "created_at"}
    assert UUID(view["id"]).version == 4
    for key in ("title", "username", "url", "category"):
        assert view[key] == ITEM[key]
    listing = await owner.get(BASE)
    detail = await owner.get(f"{BASE}/{view['id']}")
    assert listing.json() == [view]
    assert detail.json() == view
    for response in (created, listing, detail):
        assert response.headers["cache-control"] == "no-store"
        assert "password" not in response.text


async def test_separate_envelopes_and_no_plaintext(owner, database, migration_config, caplog):
    created = await owner.post(BASE, json=ITEM)
    assert created.status_code == 201
    with Session(database) as db:
        record = db.scalars(select(Credential)).one()
        identity = {"owner_id": record.owner_id, "record_id": record.id}
        cipher = app.state.vault_cipher
        assert record.encrypted_metadata[1:13] != record.encrypted_password[1:13]
        metadata = cipher.decrypt(
            record.encrypted_metadata, field=VaultField.CREDENTIAL_METADATA, **identity
        )
        password = cipher.decrypt(
            record.encrypted_password, field=VaultField.CREDENTIAL_PASSWORD, **identity
        )
        assert password.decode() == ITEM["password"]
        assert password not in metadata
    file_bytes = migration_config.attributes["db_path"].read_bytes()
    for value in ITEM.values():
        assert value.encode() not in file_bytes
        assert value not in caplog.text


async def test_two_accounts_see_only_their_own_records(owner):
    first = (await owner.post(BASE, json=ITEM)).json()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as other:
        other_id = await sign_in(other, "other@example.com")
        second = (await other.post(BASE, json={**ITEM, "title": "Other portal"})).json()
        assert (await owner.get(BASE)).json() == [first]
        assert (await other.get(BASE)).json() == [second]
        for client, foreign in ((owner, second), (other, first)):
            response = await client.get(f"{BASE}/{foreign['id']}")
            missing = await client.get(f"{BASE}/{uuid4()}")
            assert response.status_code == missing.status_code == 404
            assert response.json() == missing.json()
        forged = await owner.post(BASE, json={**ITEM, "owner_id": str(other_id)})
        assert forged.status_code == 422


async def test_anonymous_requests_fail(client, database):
    client.headers["Origin"] = "http://test"
    client.headers["X-CSRF-Token"] = (await client.get(f"{AUTH}/csrf")).json()["csrf_token"]
    assert (await client.post(BASE, json=ITEM)).status_code == 401
    assert (await client.get(BASE)).status_code == 401
    assert (await client.get(f"{BASE}/{uuid4()}")).status_code == 401


async def test_create_requires_csrf_and_trusted_origin(owner):
    assert (await owner.post(BASE, json=ITEM, headers={"X-CSRF-Token": "wrong"})).status_code == 403
    assert (
        await owner.post(BASE, json=ITEM, headers={"Origin": "https://other.test"})
    ).status_code == 403
    assert (await owner.get(BASE)).json() == []


async def test_no_key_fails_closed(client, database):
    await sign_in(client, "owner@example.com")
    assert (await client.post(BASE, json=ITEM)).status_code == 503
    assert (await client.get(BASE)).status_code == 503
    with Session(database) as db:
        assert db.scalar(select(Credential)) is None


@pytest.mark.parametrize(
    "invalid",
    [
        {"title": "  "},
        {"username": ""},
        {"password": ""},
        {"password": "x" * 4097},
        {"url": "javascript:alert(1)"},
        {"url": "https://user:secret@example.com"},
        {"category": "x" * 121},
        {"id": str(uuid4())},
    ],
)
async def test_invalid_fields_are_rejected_without_echoing_inputs(owner, invalid):
    result = await owner.post(BASE, json={**ITEM, **invalid})
    assert result.status_code == 422
    assert result.json() == {"detail": "Invalid request"}
    assert (await owner.get(BASE)).json() == []


async def test_pagination_and_optional_fields(owner):
    for title in ("One", "Two", "Three"):
        response = await owner.post(
            BASE, json={"title": title, "username": "demo", "password": "sample"}
        )
        assert response.status_code == 201
        assert response.json()["url"] is None and response.json()["category"] is None
    all_records = (await owner.get(BASE)).json()
    page1 = (await owner.get(BASE, params={"limit": 2})).json()
    page2 = (await owner.get(BASE, params={"limit": 2, "offset": 2})).json()
    assert page1 + page2 == all_records
    assert len(page1) == 2 and len(page2) == 1
    for params in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        assert (await owner.get(BASE, params=params)).status_code == 422


async def test_corruption_never_returns_partial_metadata(owner, database):
    record = (await owner.post(BASE, json=ITEM)).json()
    with Session(database) as db:
        stored = db.scalars(select(Credential)).one()
        stored.encrypted_password = b"unreadable"
        db.commit()
    assert (await owner.get(BASE)).json() == [record]
    assert (await owner.get(f"{BASE}/{record['id']}")).json() == record
    with Session(database) as db:
        stored = db.scalars(select(Credential)).one()
        stored.encrypted_metadata = b"unreadable"
        db.commit()
    for route in (BASE, f"{BASE}/{record['id']}"):
        response = await owner.get(route)
        assert response.status_code == 500
        assert response.json() == {"detail": "Vault data could not be read"}


async def test_openapi_separates_input_from_output(client):
    schema = (await client.get("/openapi.json")).json()
    assert set(schema["paths"][BASE]) == {"get", "post"}
    assert "get" in schema["paths"][f"{BASE}/{{record_id}}"]
    models = schema["components"]["schemas"]
    assert "password" in models["CredentialCreate"]["properties"]
    assert "password" not in models["CredentialView"]["properties"]

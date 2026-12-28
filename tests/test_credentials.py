from uuid import UUID, uuid4

import httpx
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.main import app
from app.models import Credential
from app.security.encryption import VaultCipher, VaultField
from app.services import credentials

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
    assert set(schema["paths"][f"{BASE}/{{record_id}}"]) == {"get", "patch", "delete"}
    assert set(schema["paths"][f"{BASE}/{{record_id}}/reveal"]) == {"post"}
    models = schema["components"]["schemas"]
    assert "password" in models["CredentialCreate"]["properties"]
    assert "password" in models["CredentialUpdate"]["properties"]
    assert "password" not in models["CredentialView"]["properties"]
    assert set(models["PasswordReveal"]["properties"]) == {"password"}


@pytest.fixture
async def saved(owner):
    result = await owner.post(BASE, json=ITEM)
    assert result.status_code == 201
    return f"{BASE}/{result.json()['id']}"


async def test_explicit_reveal_preserves_password_and_disables_caching(owner, saved, caplog):
    assert (await owner.get(f"{saved}/reveal")).status_code == 405
    result = await owner.post(f"{saved}/reveal")
    assert result.status_code == 200
    assert result.json() == {"password": ITEM["password"]}
    assert result.headers["cache-control"] == "no-store"
    assert ITEM["password"] not in caplog.text


async def test_partial_edits_reencrypt_only_changed_fields(owner, saved, database):
    def envelopes():
        with Session(database) as db:
            record = db.scalars(select(Credential)).one()
            return record.encrypted_metadata, record.encrypted_password

    before = (await owner.get(saved)).json()
    metadata, password = envelopes()
    changed = await owner.patch(saved, json={"title": "Updated title"})
    assert changed.status_code == 200
    assert changed.json() == {**before, "title": "Updated title"}
    assert changed.headers["cache-control"] == "no-store"
    updated_metadata, unchanged_password = envelopes()
    assert updated_metadata != metadata and unchanged_password == password
    assert (await owner.post(f"{saved}/reveal")).json() == {"password": ITEM["password"]}

    replacement = "  New fictional secret 🔒  "
    changed = await owner.patch(saved, json={"password": replacement})
    assert changed.status_code == 200
    assert changed.json() == {**before, "title": "Updated title"}
    unchanged_metadata, updated_password = envelopes()
    assert unchanged_metadata == updated_metadata and updated_password != password
    assert (await owner.post(f"{saved}/reveal")).json() == {"password": replacement}
    assert (await owner.get(saved)).json() == changed.json()


async def test_mixed_update_clears_optional_fields(owner, saved):
    result = await owner.patch(
        saved,
        json={"url": None, "category": None, "username": "new-user", "password": "new-secret"},
    )
    assert result.status_code == 200
    assert result.json()["url"] is None and result.json()["category"] is None
    assert result.json()["username"] == "new-user"
    assert result.json()["title"] == ITEM["title"]
    assert "password" not in result.json()
    assert (await owner.post(f"{saved}/reveal")).json() == {"password": "new-secret"}


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"title": None},
        {"username": None},
        {"password": None},
        {"password": ""},
        {"owner_id": str(uuid4())},
        {"title": "New title", "url": "javascript:alert(1)"},
    ],
)
async def test_invalid_update_preserves_original(owner, saved, changes):
    before = (await owner.get(saved)).json()
    response = await owner.patch(saved, json=changes)
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid request"}
    assert (await owner.get(saved)).json() == before
    assert (await owner.post(f"{saved}/reveal")).json() == {"password": ITEM["password"]}


async def test_deletion_removes_only_selected_record(owner, saved, database):
    second = (await owner.post(BASE, json={**ITEM, "title": "Keep this"})).json()
    deleted = await owner.delete(saved)
    assert deleted.status_code == 204 and deleted.content == b""
    assert deleted.headers["cache-control"] == "no-store"
    assert (await owner.get(BASE)).json() == [second]
    assert (await owner.get(saved)).status_code == 404
    assert (await owner.post(f"{saved}/reveal")).status_code == 404
    assert (await owner.patch(saved, json={"title": "Retry"})).status_code == 404
    assert (await owner.delete(saved)).status_code == 404
    with Session(database) as db:
        assert str(db.scalars(select(Credential)).one().id) == second["id"]


async def test_foreign_actions_are_hidden_and_leave_owner_data_intact(owner, saved):
    before = (await owner.get(saved)).json()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as other:
        await sign_in(other, "other@example.com")
        for response in (
            await other.post(f"{saved}/reveal"),
            await other.patch(saved, json={"title": "Unauthorised", "password": "replacement"}),
            await other.delete(saved),
        ):
            assert response.status_code == 404
            assert response.json() == {"detail": "Credential not found"}
            assert response.headers["cache-control"] == "no-store"
    assert (await owner.get(saved)).json() == before
    assert (await owner.post(f"{saved}/reveal")).json() == {"password": ITEM["password"]}


async def test_lifecycle_requires_session_and_csrf(owner, saved):
    for method, path, data in (
        ("POST", f"{saved}/reveal", None),
        ("PATCH", saved, {"title": "Rejected"}),
        ("DELETE", saved, None),
    ):
        result = await owner.request(method, path, json=data, headers={"X-CSRF-Token": "invalid"})
        assert result.status_code == 403
        result = await owner.request(
            method, path, json=data, headers={"Origin": "https://other.test"}
        )
        assert result.status_code == 403
    await owner.post(f"{AUTH}/logout")
    token = await owner.get(f"{AUTH}/csrf")
    owner.headers["X-CSRF-Token"] = token.json()["csrf_token"]
    assert (await owner.post(f"{saved}/reveal")).status_code == 401
    assert (await owner.patch(saved, json={"title": "Rejected"})).status_code == 401
    assert (await owner.delete(saved)).status_code == 401


async def test_tampered_ciphertext_releases_no_password(owner, saved, database):
    with Session(database) as db:
        record = db.scalars(select(Credential)).one()
        value = record.encrypted_password
        record.encrypted_password = value[:-1] + bytes([value[-1] ^ 1])
        db.commit()
    response = await owner.post(f"{saved}/reveal")
    assert response.status_code == 500
    assert response.json() == {"detail": "Vault data could not be read"}
    assert response.headers["cache-control"] == "no-store"
    assert (await owner.delete(saved)).status_code == 204


async def test_password_swapped_between_records_fails_authentication(owner, saved, database):
    second = (await owner.post(BASE, json={**ITEM, "password": "other secret"})).json()
    with Session(database) as db:
        first = db.get(Credential, UUID(saved.split("/")[-1]))
        other = db.get(Credential, UUID(second["id"]))
        first.encrypted_password = other.encrypted_password
        db.commit()
    result = await owner.post(f"{saved}/reveal")
    assert result.status_code == 500
    assert "password" not in result.json()


async def test_search_matches_only_metadata_and_combines_filters(owner):
    first = (await owner.post(BASE, json={**ITEM, "title": "Straße portal"})).json()
    await owner.post(BASE, json={**ITEM, "category": "Other"})
    for query in (" STRASSE ", "VAULT-DEMO", "EXAMPLE.COM", "DEMO CATEGORY"):
        result = await owner.post(
            f"{BASE}/search", json={"query": query, "category": "demo CATEGORY"}
        )
        assert result.status_code == 200
        assert result.json() == [first]
        assert result.headers["cache-control"] == "no-store"
        assert "password" not in result.text
    for filters in (
        {"query": "secret 🔑"},
        {"query": "unmatched"},
        {"category": "demo"},
        {"query": "strasse", "category": "Other"},
    ):
        assert (await owner.post(f"{BASE}/search", json=filters)).json() == []


async def test_categories_deduplicate_and_filter_before_pagination(owner):
    for category in ("Work", "work", "Personal", None):
        assert (await owner.post(BASE, json={**ITEM, "category": category})).status_code == 201
    categories = (await owner.get(f"{BASE}/categories")).json()
    assert [name.casefold() for name in categories] == ["personal", "work"]
    expected = [
        row for row in (await owner.get(BASE)).json() if (row["category"] or "").lower() == "work"
    ]
    pages = []
    for offset in range(3):
        result = await owner.post(
            f"{BASE}/search", json={"category": "WORK", "limit": 1, "offset": offset}
        )
        pages.extend(result.json())
    assert pages == expected


async def test_search_is_owner_scoped_even_with_corrupt_foreign_metadata(owner, database):
    await owner.post(BASE, json=ITEM)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as other:
        other_id = await sign_in(other, "other@example.com")
        assert (await other.get(f"{BASE}/categories")).json() == []
        assert (await other.post(f"{BASE}/search", json={})).json() == []
        await other.post(BASE, json={**ITEM, "title": "Private", "category": "Other"})
        with Session(database) as db:
            foreign = db.scalars(select(Credential).where(Credential.owner_id == other_id)).one()
            foreign.encrypted_metadata = b"invalid"
            db.commit()
        assert (await owner.post(f"{BASE}/search", json={"query": "Private"})).json() == []
        assert (await owner.get(f"{BASE}/categories")).json() == [ITEM["category"]]


async def test_search_limit_never_silently_truncates(owner, monkeypatch):
    monkeypatch.setattr(credentials, "SEARCH_LIMIT", 1)
    await owner.post(BASE, json=ITEM)
    assert (await owner.post(f"{BASE}/search", json={})).status_code == 200
    await owner.post(BASE, json=ITEM)
    assert (await owner.post(f"{BASE}/search", json={})).status_code == 409
    assert (await owner.get(f"{BASE}/categories")).status_code == 409
    assert len((await owner.get(BASE)).json()) == 2


@pytest.mark.parametrize(
    "filters",
    [
        {"query": "a" * 257},
        {"category": "  "},
        {"limit": 101},
        {"offset": -1},
        {"owner_id": "other"},
    ],
)
async def test_invalid_search_parameters(owner, filters):
    assert (await owner.post(f"{BASE}/search", json=filters)).status_code == 422


async def test_search_requires_session_and_csrf(client, database):
    client.headers["Origin"] = "http://test"
    client.headers["X-CSRF-Token"] = (await client.get(f"{AUTH}/csrf")).json()["csrf_token"]
    assert (await client.post(f"{BASE}/search", json={})).status_code == 401
    assert (await client.get(f"{BASE}/categories")).status_code == 401
    await sign_in(client, "owner@example.com")
    del client.headers["X-CSRF-Token"]
    assert (await client.post(f"{BASE}/search", json={})).status_code == 403

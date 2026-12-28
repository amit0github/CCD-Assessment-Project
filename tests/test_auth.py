from hashlib import sha256

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DBSession

from app.main import app
from app.models import Session, User
from app.security.passwords import verify_password
from app.security.sessions import COOKIE_NAME

pytestmark = pytest.mark.anyio
BASE = "/api/v1/auth"
ACCOUNT = {"email": "owner@example.com", "password": "Fictional password 42!"}


async def refresh_token(client):
    response = await client.get(f"{BASE}/csrf")
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]


@pytest.fixture
async def auth_client(database, client):
    client.headers["Origin"] = "http://test"
    await refresh_token(client)
    return client


async def test_registration_hashes_password_and_preserves_duplicate_account(auth_client, database):
    first = await auth_client.post(f"{BASE}/register", json=ACCOUNT)
    duplicate = await auth_client.post(
        f"{BASE}/register",
        json={"email": "OWNER@example.com", "password": "Different password 43!"},
    )
    assert first.status_code == duplicate.status_code == 202
    assert first.json() == duplicate.json()
    assert "set-cookie" not in first.headers
    with DBSession(database) as db:
        user = db.scalars(select(User)).one()
        assert user.password_hash.startswith("$argon2id$")
        assert verify_password(ACCOUNT["password"], user.password_hash)
        assert not verify_password("Different password 43!", user.password_hash)


async def test_same_password_has_independent_salts(auth_client, database):
    for email in ("one@example.com", "two@example.com"):
        result = await auth_client.post(f"{BASE}/register", json={**ACCOUNT, "email": email})
        assert result.status_code == 202
    with DBSession(database) as db:
        hashes = db.scalars(select(User.password_hash)).all()
        assert len(set(hashes)) == 2
        assert all(verify_password(ACCOUNT["password"], value) for value in hashes)


async def test_invalid_login_is_indistinguishable(auth_client, database):
    await auth_client.post(f"{BASE}/register", json=ACCOUNT)
    wrong = await auth_client.post(
        f"{BASE}/login", json={**ACCOUNT, "password": "incorrect password"}
    )
    unknown = await auth_client.post(
        f"{BASE}/login", json={**ACCOUNT, "email": "unknown@example.com"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Invalid email or password"}
    assert "set-cookie" not in wrong.headers and "set-cookie" not in unknown.headers
    with DBSession(database) as db:
        assert db.scalar(select(Session)) is None


async def test_login_and_current_account_use_digest_only(auth_client, database):
    assert (await auth_client.get(f"{BASE}/me")).status_code == 401
    await auth_client.post(f"{BASE}/register", json=ACCOUNT)
    response = await auth_client.post(f"{BASE}/login", json=ACCOUNT)
    assert response.status_code == 200
    assert set(response.json()) == {"email", "id"}
    assert response.json()["email"] == ACCOUNT["email"]
    assert response.headers["cache-control"] == "no-store"
    cookie = response.cookies[COOKIE_NAME]
    assert cookie not in response.text
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "samesite=strict" in response.headers["set-cookie"].lower()
    with DBSession(database) as db:
        session = db.scalars(select(Session)).one()
        assert session.token_digest == sha256(cookie.encode()).digest()
        assert str(session.owner_id) == response.json()["id"]
    me = await auth_client.get(f"{BASE}/me")
    assert me.status_code == 200
    assert me.json() == response.json()


async def test_login_rotates_and_logout_revokes_server_session(auth_client, database):
    await auth_client.post(f"{BASE}/register", json=ACCOUNT)
    first = await auth_client.post(f"{BASE}/login", json=ACCOUNT)
    await refresh_token(auth_client)
    second = await auth_client.post(f"{BASE}/login", json=ACCOUNT)
    await refresh_token(auth_client)
    old_token, new_token = first.cookies[COOKIE_NAME], second.cookies[COOKIE_NAME]
    assert old_token != new_token
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as replay:
        replay.cookies.set(COOKIE_NAME, old_token)
        assert (await replay.get(f"{BASE}/me")).status_code == 401
        assert (await auth_client.get(f"{BASE}/me")).status_code == 200
        logout = await auth_client.post(f"{BASE}/logout")
        assert logout.status_code == 204 and logout.content == b""
        assert COOKIE_NAME not in auth_client.cookies
        replay.cookies.set(COOKIE_NAME, new_token)
        assert (await replay.get(f"{BASE}/me")).status_code == 401
    with DBSession(database) as db:
        assert db.scalar(select(Session)) is None


async def test_expired_session_cannot_read_account(auth_client, database):
    await auth_client.post(f"{BASE}/register", json=ACCOUNT)
    await auth_client.post(f"{BASE}/login", json=ACCOUNT)
    with DBSession(database) as db:
        db.execute(update(Session).values(expires_at=0))
        db.commit()
    assert (await auth_client.get(f"{BASE}/me")).status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "invalid", "password": "sensitive fixture"},
        {"email": "owner@example.com", "password": "short"},
        {"email": "owner@example.com", "password": "x" * 129},
    ],
)
async def test_invalid_registration_does_not_echo_inputs(auth_client, payload):
    result = await auth_client.post(f"{BASE}/register", json=payload)
    assert result.status_code == 422
    assert result.json() == {"detail": "Invalid request"}


async def test_https_session_cookie_is_secure(auth_client, monkeypatch):
    await auth_client.post(f"{BASE}/register", json=ACCOUNT)
    monkeypatch.setattr(app.state, "origin", "https://test")
    auth_client.headers["Origin"] = "https://test"
    response = await auth_client.post(f"https://test{BASE}/login", json=ACCOUNT)
    assert "secure" in response.headers["set-cookie"].lower()
    assert (await auth_client.get(f"https://test{BASE}/me")).status_code == 200
    assert (await auth_client.get(f"{BASE}/me")).status_code == 401


async def test_independent_browser_sessions_and_logout(auth_client):
    other = {**ACCOUNT, "email": "second@example.com"}
    await auth_client.post(f"{BASE}/register", json=ACCOUNT)
    await auth_client.post(f"{BASE}/register", json=other)
    await auth_client.post(f"{BASE}/login", json=ACCOUNT)
    await refresh_token(auth_client)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as second:
        second.headers["Origin"] = "http://test"
        await refresh_token(second)
        await second.post(f"{BASE}/login", json=other)
        assert (await auth_client.get(f"{BASE}/me")).json()["email"] == ACCOUNT["email"]
        assert (await second.get(f"{BASE}/me")).json()["email"] == other["email"]
        await auth_client.post(f"{BASE}/logout")
        assert (await second.get(f"{BASE}/me")).json()["email"] == other["email"]


async def test_accounts_are_documented_without_passwords_in_responses(client):
    schema = (await client.get("/openapi.json")).json()
    for endpoint in ("register", "login", "me", "logout"):
        assert f"{BASE}/{endpoint}" in schema["paths"]
    assert set(schema["components"]["schemas"]["Account"]["properties"]) == {"email", "id"}

import logging

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession

from app.main import app
from app.models import Session
from app.security import login_limits, sessions
from app.security.csrf import CSRF_HEADER, configured_origin

pytestmark = pytest.mark.anyio
BASE = "/api/v1/auth"
ACCOUNT = {"email": "owner@example.com", "password": "Fictional password 42!"}


@pytest.fixture
async def browser(client, database):
    client.headers["Origin"] = "http://test"
    response = await client.get(f"{BASE}/csrf")
    assert response.status_code == 200
    client.headers[CSRF_HEADER] = response.json()["csrf_token"]
    return client


@pytest.mark.parametrize("path", ["register", "login", "logout"])
async def test_missing_and_invalid_csrf_are_rejected(browser, path):
    del browser.headers[CSRF_HEADER]
    for headers in ({}, {CSRF_HEADER: "wrong-token"}):
        result = await browser.post(f"{BASE}/{path}", json=ACCOUNT, headers=headers)
        assert result.status_code == 403
        assert result.json() == {"detail": "Invalid CSRF token"}


@pytest.mark.parametrize("origin", ["https://test", "http://test.evil", "null", "http://test:81"])
async def test_foreign_origin_is_rejected(browser, origin):
    response = await browser.post(f"{BASE}/register", json=ACCOUNT, headers={"Origin": origin})
    assert response.status_code == 403
    assert (await browser.get(f"{BASE}/csrf", headers={"Origin": origin})).status_code == 403


async def test_origin_fallback_and_cross_site_rejection(browser):
    del browser.headers["Origin"]
    address = f"{BASE}/register"
    assert (await browser.post(address, json=ACCOUNT)).status_code == 403
    for referer in ("http://test.evil/path", "https://[invalid"):
        response = await browser.post(address, json=ACCOUNT, headers={"Referer": referer})
        assert response.status_code == 403
    browser.headers["Referer"] = "http://test/docs"
    assert (await browser.post(address, json=ACCOUNT)).status_code == 202
    response = await browser.post(address, json=ACCOUNT, headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403


async def test_login_changes_csrf_binding_and_logout_requires_new_token(browser):
    await browser.post(f"{BASE}/register", json=ACCOUNT)
    before = browser.headers[CSRF_HEADER]
    assert (await browser.post(f"{BASE}/login", json=ACCOUNT)).status_code == 200
    assert (await browser.post(f"{BASE}/logout")).status_code == 403
    assert (await browser.get(f"{BASE}/me")).status_code == 200
    after = (await browser.get(f"{BASE}/csrf")).json()["csrf_token"]
    assert after != before
    assert (await browser.post(f"{BASE}/logout", headers={CSRF_HEADER: after})).status_code == 204
    assert (await browser.get(f"{BASE}/me")).status_code == 401


async def test_token_from_another_browser_is_rejected(browser):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as second:
        token = (await second.get(f"{BASE}/csrf")).json()["csrf_token"]
        response = await browser.post(
            f"{BASE}/register", json=ACCOUNT, headers={CSRF_HEADER: token}
        )
        assert response.status_code == 403


async def test_activity_extends_idle_window_but_not_absolute_expiry(browser, database, monkeypatch):
    clock = 100000
    monkeypatch.setattr(sessions, "now", lambda: clock)
    await browser.post(f"{BASE}/register", json=ACCOUNT)
    await browser.post(f"{BASE}/login", json=ACCOUNT)
    expiry = clock + sessions.SESSION_SECONDS
    while clock + 899 < expiry:
        clock += 899
        assert (await browser.get(f"{BASE}/me")).status_code == 200
    with DBSession(database) as db:
        session = db.scalars(select(Session)).one()
        assert session.last_seen_at == clock
        assert session.expires_at == expiry
    clock = expiry
    assert (await browser.get(f"{BASE}/me")).status_code == 401


async def test_idle_timeout_boundary(browser, monkeypatch):
    clock = 100000
    monkeypatch.setattr(sessions, "now", lambda: clock)
    await browser.post(f"{BASE}/register", json=ACCOUNT)
    await browser.post(f"{BASE}/login", json=ACCOUNT)
    clock += 900
    assert (await browser.get(f"{BASE}/me")).status_code == 401


async def test_login_throttling_and_recovery(browser, monkeypatch):
    clock = 100.0
    monkeypatch.setattr(login_limits, "monotonic", lambda: clock)
    await browser.post(f"{BASE}/register", json=ACCOUNT)
    for _ in range(5):
        response = await browser.post(f"{BASE}/login", json={**ACCOUNT, "password": "wrong"})
        assert response.status_code == 401
    limited = await browser.post(f"{BASE}/login", json=ACCOUNT)
    assert limited.status_code == 429 and limited.headers["Retry-After"] == "60"
    clock += 59
    assert (await browser.post(f"{BASE}/login", json=ACCOUNT)).headers["Retry-After"] == "1"
    clock += 1
    assert (await browser.post(f"{BASE}/login", json=ACCOUNT)).status_code == 200


async def test_login_limit_is_scoped_to_client_address(browser):
    await browser.post(f"{BASE}/register", json=ACCOUNT)
    for _ in range(5):
        await browser.post(f"{BASE}/login", json={**ACCOUNT, "password": "wrong"})
    assert (await browser.post(f"{BASE}/login", json=ACCOUNT)).status_code == 429
    transport = httpx.ASGITransport(app=app, client=("192.0.2.2", 4567))
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", headers={"Origin": "http://test"}
    ) as second:
        token = (await second.get(f"{BASE}/csrf")).json()["csrf_token"]
        response = await second.post(f"{BASE}/login", json=ACCOUNT, headers={CSRF_HEADER: token})
        assert response.status_code == 200


async def test_password_never_appears_in_validation_errors_or_logs(browser, caplog):
    sentinel = "Fictional-Sentinel-Password"
    caplog.set_level(logging.DEBUG)
    for payload in (
        {"email": "invalid", "password": sentinel},
        {"email": ACCOUNT["email"], "password": sentinel},
    ):
        result = await browser.post(f"{BASE}/login", json=payload)
        assert result.status_code in {401, 422}
        assert sentinel not in result.text
    assert sentinel not in caplog.text


async def test_headers_and_production_cookie_flags(browser, monkeypatch):
    monkeypatch.setattr(app.state, "production", True)
    monkeypatch.setattr(app.state, "origin", "https://test")
    browser.headers["Origin"] = "https://test"
    await browser.post(f"https://test{BASE}/register", json=ACCOUNT)
    response = await browser.post(f"https://test{BASE}/login", json=ACCOUNT)
    assert response.status_code == 200
    cookie = response.headers.get_list("set-cookie")[0].lower()
    for flag in ("httponly", "secure", "samesite=strict", "path=/"):
        assert flag in cookie
    for result in (response, await browser.get(f"{BASE}/me")):
        assert result.headers["cache-control"] == "no-store"
        assert result.headers["x-frame-options"] == "DENY"
        assert result.headers["x-content-type-options"] == "nosniff"
        assert result.headers["referrer-policy"] == "same-origin"
        assert "frame-ancestors 'none'" in result.headers["content-security-policy"]
        assert result.headers["strict-transport-security"] == "max-age=31536000"


@pytest.mark.parametrize("origin", ["", "http://test", "https://test/path", "https://test/"])
def test_production_requires_exact_https_origin(monkeypatch, origin):
    monkeypatch.setenv("CLOUDVAULT_ORIGIN", origin)
    with pytest.raises(ValueError, match="CLOUDVAULT_ORIGIN"):
        configured_origin(production=True)

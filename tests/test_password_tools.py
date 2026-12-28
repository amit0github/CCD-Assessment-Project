import logging
import string
from itertools import product

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Credential

pytestmark = pytest.mark.anyio
BASE = "/api/v1/passwords"
GROUPS = {
    "lowercase": string.ascii_lowercase,
    "uppercase": string.ascii_uppercase,
    "digits": string.digits,
    "symbols": string.punctuation,
}


@pytest.fixture
async def signed_in(client, database):
    client.headers["Origin"] = "http://test"
    csrf = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = csrf.json()["csrf_token"]
    account = {"email": "owner@example.com", "password": "Fictional login password"}
    assert (await client.post("/api/v1/auth/register", json=account)).status_code == 202
    assert (await client.post("/api/v1/auth/login", json=account)).status_code == 200
    csrf = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = csrf.json()["csrf_token"]
    return client


async def test_all_character_combinations_and_lengths(signed_in):
    for flags in product((True, False), repeat=4):
        options = dict(zip(GROUPS, flags, strict=True))
        selected = [GROUPS[name] for name in GROUPS if options[name]]
        if not selected:
            continue
        for length in (8, 20, 72):
            result = await signed_in.post(f"{BASE}/generate", json={**options, "length": length})
            assert result.status_code == 200
            assert result.headers["cache-control"] == "no-store"
            password = result.json()["password"]
            assert len(password) == length
            assert set(password) <= set("".join(selected))
            assert all(set(password) & set(group) for group in selected)


@pytest.mark.parametrize(
    "options",
    [
        {"length": 7},
        {"length": 73},
        {"length": "20"},
        {"symbols": "false"},
        {"lowercase": False, "uppercase": False, "digits": False, "symbols": False},
        {"extra": True},
    ],
)
async def test_invalid_generator_options(signed_in, options):
    assert (await signed_in.post(f"{BASE}/generate", json=options)).status_code == 422


async def test_strength_compares_patterns_and_returns_no_input(signed_in):
    weak = await signed_in.post(f"{BASE}/strength", json={"password": "password"})
    stronger = await signed_in.post(
        f"{BASE}/strength", json={"password": "A long and interesting string of fictional words"}
    )
    assert weak.json() == {"score": 0, "label": "Very weak"}
    assert stronger.json()["score"] > weak.json()["score"]
    assert set(stronger.json()) == {"score", "label"}
    for password in ("a" * 72, "🔑", "  fictional  "):
        response = await signed_in.post(f"{BASE}/strength", json={"password": password})
        assert response.status_code == 200
        assert 0 <= response.json()["score"] <= 4
        assert response.headers["cache-control"] == "no-store"


async def test_password_tools_do_not_store_or_log_passwords(signed_in, database, caplog):
    caplog.set_level(logging.DEBUG)
    response = await signed_in.post(f"{BASE}/generate", json={})
    generated = response.json()["password"]
    assert len(generated) == 20
    sentinel = "Fictional-Password-Sentinel"
    for password in (generated, sentinel, sentinel * 3):
        result = await signed_in.post(f"{BASE}/strength", json={"password": password})
        assert result.status_code == (422 if len(password) > 72 else 200)
        assert password not in result.text
        assert password not in str(result.request.url)
    assert generated not in caplog.text and sentinel not in caplog.text
    with Session(database) as db:
        assert db.scalar(select(Credential)) is None


async def test_tools_require_login_and_csrf(client, database):
    client.headers["Origin"] = "http://test"
    token = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = token.json()["csrf_token"]
    for route, payload in (("generate", {}), ("strength", {"password": "sample"})):
        response = await client.post(f"{BASE}/{route}", json=payload)
        assert response.status_code == 401
        response = await client.post(
            f"{BASE}/{route}", json=payload, headers={"X-CSRF-Token": "bad"}
        )
        assert response.status_code == 403


async def test_strength_rejects_empty_password(signed_in):
    response = await signed_in.post(f"{BASE}/strength", json={"password": ""})
    assert response.status_code == 422

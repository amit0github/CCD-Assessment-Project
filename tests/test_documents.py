import os
from io import BytesIO
from uuid import UUID

import httpx
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.documents import MAX_REQUEST_BYTES
from app.main import app
from app.models import Document
from app.security.encryption import VaultCipher, VaultField
from app.services.file_validation import MAX_FILE_BYTES
from app.storage.local import LocalStorage

pytestmark = pytest.mark.anyio
BASE = "/api/v1/documents"


def image_bytes(kind="PNG", size=(10, 20)):
    buffer = BytesIO()
    Image.new("RGB", size, "blue").save(buffer, format=kind)
    return buffer.getvalue()


def pdf_bytes(pages=1):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=100, height=100)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


async def sign_in(client, email):
    client.headers["Origin"] = "http://test"
    account = {"email": email, "password": "Fictional login password"}
    token = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = token.json()["csrf_token"]
    assert (await client.post("/api/v1/auth/register", json=account)).status_code == 202
    session = await client.post("/api/v1/auth/login", json=account)
    assert session.status_code == 200
    token = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = token.json()["csrf_token"]


@pytest.fixture
async def owner(client, database):
    app.state.vault_cipher = VaultCipher(AESGCM.generate_key(256))
    await sign_in(client, "owner@example.com")
    return client


@pytest.mark.parametrize(
    "filename, content_type, data",
    [
        ("Example.PNG", "image/png", image_bytes()),
        ("Example.jpg", "image/jpeg", image_bytes("JPEG")),
        ("Example.jpeg", "image/jpeg", image_bytes("JPEG")),
        ("Example.pdf", "application/pdf", pdf_bytes()),
    ],
)
async def test_upload_encrypts_content_and_metadata(owner, database, filename, content_type, data):
    response = await owner.post(BASE, files={"file": (filename, data, content_type)})
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    view = response.json()
    assert set(view) == {"id", "created_at", "filename", "content_type", "size_bytes"}
    assert view["filename"] == filename and view["size_bytes"] == len(data)
    assert view["content_type"] == content_type
    assert (await owner.get(BASE)).json() == [view]
    object_path = app.state.document_store.directory / UUID(view["id"]).hex
    assert list(object_path.parent.iterdir()) == [object_path]
    ciphertext = object_path.read_bytes()
    assert ciphertext != data and data not in ciphertext
    with Session(database) as db:
        record = db.scalars(select(Document)).one()
        assert record.state == "ready"
        assert filename.encode() not in record.encrypted_metadata
        assert content_type.encode() not in record.encrypted_metadata
        assert record.encrypted_metadata[1:13] != ciphertext[1:13]
        assert (
            app.state.vault_cipher.decrypt(
                ciphertext,
                owner_id=record.owner_id,
                record_id=record.id,
                field=VaultField.DOCUMENT_CONTENT,
            )
            == data
        )


@pytest.mark.parametrize(
    "filename, content_type, data",
    [
        ("empty.png", "image/png", b""),
        ("text.txt", "text/plain", b"fictional text"),
        ("fake.png", "image/png", b"\x89PNG\r\n\x1a\ninvalid"),
        ("fake.jpg", "image/jpeg", b"\xff\xd8\xffinvalid"),
        ("fake.pdf", "application/pdf", b"%PDF-1.7\ninvalid\n%%EOF"),
        ("broken.png", "image/png", image_bytes()[:-20]),
        ("broken.jpg", "image/jpeg", image_bytes("JPEG")[:-8]),
        ("broken.pdf", "application/pdf", pdf_bytes()[:-8]),
        ("empty.pdf", "application/pdf", pdf_bytes(0)),
        ("large.pdf", "application/pdf", pdf_bytes(101)),
        ("wrong.png", "image/png", image_bytes("JPEG")),
        ("wrong.jpg", "image/png", image_bytes("JPEG")),
        ("wrong.pdf", "application/pdf", image_bytes()),
        ("../outside.png", "image/png", image_bytes()),
        ("folder\\unsafe.png", "image/png", image_bytes()),
        ("hidden\u202e.png", "image/png", image_bytes()),
        ("a" * 121 + ".png", "image/png", image_bytes()),
    ],
)
async def test_invalid_files_leave_no_record(owner, database, filename, content_type, data):
    result = await owner.post(BASE, files={"file": (filename, data, content_type)})
    assert result.status_code == 422
    assert result.json() == {"detail": "Invalid or unsupported document"}
    assert (await owner.get(BASE)).json() == []
    with Session(database) as db:
        assert db.scalar(select(Document)) is None
    assert not app.state.document_store.directory.exists()


async def test_file_size_boundary_and_memory_only_spooling(owner, monkeypatch):
    from starlette import formparsers

    original = formparsers.SpooledTemporaryFile

    def memory_only(*args, **kwargs):
        file = original(*args, **kwargs)
        monkeypatch.setattr(file, "rollover", lambda: pytest.fail("Plaintext spooled to disk"))
        return file

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", memory_only)
    data = pdf_bytes().ljust(MAX_FILE_BYTES, b" ")
    response = await owner.post(BASE, files={"file": ("boundary.pdf", data, "application/pdf")})
    assert response.status_code == 201
    assert response.json()["size_bytes"] == MAX_FILE_BYTES
    response = await owner.post(BASE, files={"file": ("extra.pdf", data + b" ", "application/pdf")})
    assert response.status_code == 413
    assert len((await owner.get(BASE)).json()) == 1


async def test_request_limit_without_content_length(owner):
    async def chunks():
        yield b'--edge\r\nContent-Disposition: form-data; name="file"; filename="test.pdf"\r\n\r\n'
        yield b"x" * MAX_REQUEST_BYTES

    response = await owner.post(
        BASE, content=chunks(), headers={"Content-Type": "multipart/form-data; boundary=edge"}
    )
    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert (await owner.get(BASE)).json() == []


async def test_wrong_fields_and_multiple_files_rejected(owner):
    upload = ("demo.png", image_bytes(), "image/png")
    for fields in ([("extra", upload)], [("file", upload), ("file", upload)]):
        assert (await owner.post(BASE, files=fields)).status_code == 400
    assert (await owner.post(BASE, json={})).status_code == 415
    assert (await owner.get(BASE)).json() == []


async def test_two_accounts_see_only_their_documents(owner):
    first = await owner.post(BASE, files={"file": ("one.png", image_bytes(), "image/png")})
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as other:
        await sign_in(other, "second@example.com")
        assert (await other.get(BASE)).json() == []
        second = await other.post(BASE, files={"file": ("two.pdf", pdf_bytes(), "application/pdf")})
        assert second.status_code == 201
        assert (await other.get(BASE)).json() == [second.json()]
        assert (await owner.get(BASE)).json() == [first.json()]


async def test_failed_storage_is_hidden(owner, database, monkeypatch):
    def fail(*args):
        raise OSError("Test failure")

    monkeypatch.setattr(app.state.document_store, "put", fail)
    result = await owner.post(BASE, files={"file": ("sample.png", image_bytes(), "image/png")})
    assert result.status_code == 503
    assert (await owner.get(BASE)).json() == []
    with Session(database) as db:
        assert db.scalars(select(Document)).one().state == "pending_upload"


async def test_interrupted_write_removes_partial_object(owner, monkeypatch):
    def fail_sync(fd):
        raise OSError("Simulated write failure")

    monkeypatch.setattr(os, "fsync", fail_sync)
    response = await owner.post(BASE, files={"file": ("sample.png", image_bytes(), "image/png")})
    assert response.status_code == 503
    assert list(app.state.document_store.directory.iterdir()) == []
    assert (await owner.get(BASE)).json() == []


async def test_damaged_metadata_is_never_returned(owner, database):
    assert (
        await owner.post(BASE, files={"file": ("sample.png", image_bytes(), "image/png")})
    ).status_code == 201
    with Session(database) as db:
        record = db.scalars(select(Document)).one()
        record.encrypted_metadata = record.encrypted_metadata[:-1] + b"\x00\x01"
        db.commit()
    response = await owner.get(BASE)
    assert response.status_code == 500
    assert response.json() == {"detail": "Vault data could not be read"}


async def test_listing_pages_only_completed_records(owner):
    for name in ("one.png", "two.png"):
        assert (
            await owner.post(BASE, files={"file": (name, image_bytes(), "image/png")})
        ).status_code == 201
    page1 = await owner.get(BASE, params={"limit": 1})
    page2 = await owner.get(BASE, params={"limit": 1, "offset": 1})
    assert page1.json() + page2.json() == (await owner.get(BASE)).json()
    assert (await owner.get(BASE, params={"limit": 101})).status_code == 422


def test_storage_cannot_be_in_static_directory(monkeypatch):
    monkeypatch.setenv("CLOUDVAULT_DOCUMENT_DIR", "app/static/documents")
    with pytest.raises(ValueError, match="public static directory"):
        LocalStorage.configured()


async def test_dimensions_are_limited_before_decode(owner):
    data = image_bytes(size=(4001, 4000))
    result = await owner.post(BASE, files={"file": ("huge.png", data, "image/png")})
    assert result.status_code == 422
    assert (await owner.get(BASE)).json() == []


async def test_document_authentication_and_csrf(client, database):
    client.headers["Origin"] = "http://test"
    token = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = token.json()["csrf_token"]
    upload = {"file": ("example.png", image_bytes(), "image/png")}
    assert (await client.post(BASE, files=upload)).status_code == 401
    assert (await client.get(BASE)).status_code == 401
    await sign_in(client, "owner@example.com")
    assert (await client.post(BASE, files=upload)).status_code == 503
    app.state.vault_cipher = VaultCipher(AESGCM.generate_key(256))
    assert (
        await client.post(BASE, files=upload, headers={"X-CSRF-Token": "wrong"})
    ).status_code == 403
    assert (
        await client.post(BASE, files=upload, headers={"Origin": "https://other.test"})
    ).status_code == 403
    assert (await client.get(BASE)).json() == []


async def test_openapi_describes_multipart_upload(client):
    schema = (await client.get("/openapi.json")).json()
    route = schema["paths"][BASE]
    assert set(route) == {"get", "post"}
    upload = route["post"]["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert upload["properties"]["file"]["format"] == "binary"

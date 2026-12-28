import os
import sys
from io import BytesIO
from urllib.parse import unquote
from uuid import UUID, uuid4

import httpx
import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image
from pypdf import PdfWriter
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import reconcile_documents
from app.api.documents import MAX_REQUEST_BYTES
from app.main import app
from app.models import Document
from app.schemas import DocumentMetadata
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
    downloaded = await owner.get(f"{BASE}/{view['id']}/download")
    assert downloaded.status_code == 200 and downloaded.content == data
    assert downloaded.headers["content-type"] == content_type
    assert downloaded.headers["cache-control"] == "no-store"
    assert downloaded.headers["x-content-type-options"] == "nosniff"
    assert downloaded.headers["content-disposition"].startswith("attachment;")
    assert unquote(downloaded.headers["content-disposition"].split("UTF-8''")[1]) == filename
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
    assert "delete" in schema["paths"][f"{BASE}/{{document_id}}"]
    download = schema["paths"][f"{BASE}/{{document_id}}/download"]["get"]
    assert set(download["responses"]["200"]["content"]) == {
        "image/png",
        "image/jpeg",
        "application/pdf",
    }


@pytest.fixture
async def saved_document(owner):
    response = await owner.post(
        BASE, files={"file": ("Résumé 2026.pdf", pdf_bytes(), "application/pdf")}
    )
    assert response.status_code == 201
    return UUID(response.json()["id"])


async def test_download_uses_utf8_attachment_and_delete_removes_only_one(owner, saved_document):
    path = f"{BASE}/{saved_document}"
    response = await owner.get(f"{path}/download")
    assert response.content == pdf_bytes()
    assert "filename*=UTF-8''R%C3%A9sum%C3%A9%202026.pdf" in response.headers["content-disposition"]
    second = await owner.post(BASE, files={"file": ("other.png", image_bytes(), "image/png")})
    deleted = await owner.delete(path)
    assert deleted.status_code == 204 and deleted.content == b""
    assert deleted.headers["cache-control"] == "no-store"
    assert not (app.state.document_store.directory / saved_document.hex).exists()
    assert (await owner.get(BASE)).json() == [second.json()]
    assert (await owner.get(f"{path}/download")).status_code == 404
    assert (await owner.delete(path)).status_code == 404


async def test_previous_metadata_without_digest_still_downloads(owner, saved_document, database):
    data = pdf_bytes()
    metadata = DocumentMetadata(
        filename="old.pdf", content_type="application/pdf", size_bytes=len(data)
    )
    with Session(database) as db:
        record = db.get(Document, saved_document)
        record.encrypted_metadata = app.state.vault_cipher.encrypt(
            metadata.model_dump_json().encode(),
            owner_id=record.owner_id,
            record_id=record.id,
            field=VaultField.DOCUMENT_METADATA,
        )
        db.commit()
    result = await owner.get(f"{BASE}/{saved_document}/download")
    assert result.status_code == 200 and result.content == data
    assert "old.pdf" in result.headers["content-disposition"]


async def test_upload_key_rejects_different_bytes_of_same_size(owner):
    key = {"Idempotency-Key": str(uuid4())}
    first = pdf_bytes() + b" "
    second = pdf_bytes() + b"\n"
    assert len(first) == len(second)
    assert (
        await owner.post(BASE, files={"file": ("a.pdf", first, "application/pdf")}, headers=key)
    ).status_code == 201
    assert (
        await owner.post(BASE, files={"file": ("a.pdf", second, "application/pdf")}, headers=key)
    ).status_code == 409
    assert len((await owner.get(BASE)).json()) == 1


async def test_foreign_operations_never_reach_storage(owner, saved_document, monkeypatch):
    def forbidden(*args):
        pytest.fail("A foreign operation reached storage")

    path = f"{BASE}/{saved_document}"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as other:
        await sign_in(other, "second@example.com")
        with monkeypatch.context() as patch:
            patch.setattr(app.state.document_store, "get", forbidden)
            patch.setattr(app.state.document_store, "delete", forbidden)
            for target in (path, f"{BASE}/{uuid4()}"):
                assert (await other.get(f"{target}/download")).status_code == 404
                assert (await other.delete(target)).status_code == 404
    assert (await owner.get(f"{path}/download")).content == pdf_bytes()
    assert (await owner.delete(path, headers={"X-CSRF-Token": "bad"})).status_code == 403
    assert (await owner.delete(path, headers={"Origin": "https://other.test"})).status_code == 403
    await owner.post("/api/v1/auth/logout")
    token = await owner.get("/api/v1/auth/csrf")
    owner.headers["X-CSRF-Token"] = token.json()["csrf_token"]
    assert (await owner.get(f"{path}/download")).status_code == 401
    assert (await owner.delete(path)).status_code == 401


@pytest.mark.parametrize("damage", ["tag", "truncated", "extra", "missing"])
async def test_damaged_objects_never_release_plaintext(owner, saved_document, damage):
    target = app.state.document_store.directory / saved_document.hex
    value = target.read_bytes()
    if damage == "missing":
        target.unlink()
    elif damage == "truncated":
        target.write_bytes(value[:-1])
    elif damage == "extra":
        target.write_bytes(value + b"x")
    else:
        target.write_bytes(value[:-1] + bytes([value[-1] ^ 1]))
    result = await owner.get(f"{BASE}/{saved_document}/download")
    assert result.status_code == (503 if damage == "missing" else 500)
    assert result.headers["cache-control"] == "no-store"
    assert "content-disposition" not in result.headers
    assert b"%PDF" not in result.content


async def test_retries_use_one_record_and_reject_changed_content(owner):
    headers = {"Idempotency-Key": str(uuid4())}
    files = {"file": ("example.png", image_bytes(), "image/png")}
    first = await owner.post(BASE, files=files, headers=headers)
    repeat = await owner.post(BASE, files=files, headers=headers)
    assert first.status_code == repeat.status_code == 201
    assert first.json() == repeat.json()
    different = image_bytes(size=(20, 10))
    conflict = await owner.post(
        BASE, files={"file": ("example.png", different, "image/png")}, headers=headers
    )
    assert conflict.status_code == 409
    assert (await owner.get(BASE)).json() == [first.json()]
    assert len(list(app.state.document_store.directory.iterdir())) == 1
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as other:
        await sign_in(other, "second@example.com")
        result = await other.post(BASE, files=files, headers=headers)
        assert result.status_code == 201 and result.json()["id"] != first.json()["id"]


def fail_sql(statement_prefix):
    def interrupt(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith(statement_prefix):
            raise OperationalError("simulated interruption", None, OSError("test failure"))

    return interrupt


@pytest.mark.parametrize("failure", ["write", "publish"])
async def test_upload_retry_after_interruption(owner, database, failure, monkeypatch):
    headers = {"Idempotency-Key": str(uuid4())}
    files = {"file": ("example.png", image_bytes(), "image/png")}
    store = app.state.document_store
    if failure == "write":

        def fail_write(*args):
            raise OSError("test failure")

        with monkeypatch.context() as patch:
            patch.setattr(store, "put", fail_write)
            result = await owner.post(BASE, files=files, headers=headers)
    else:
        interrupt = fail_sql("UPDATE documents SET")
        event.listen(app.state.engine, "before_cursor_execute", interrupt)
        try:
            result = await owner.post(BASE, files=files, headers=headers)
        finally:
            event.remove(app.state.engine, "before_cursor_execute", interrupt)
    assert result.status_code == 503
    assert (await owner.get(BASE)).json() == []
    with Session(database) as db:
        record = db.scalars(select(Document)).one()
        assert record.state == "pending_upload"
        record_id = record.id
    assert (await owner.get(f"{BASE}/{record_id}/download")).status_code == 404
    retry = await owner.post(BASE, files=files, headers=headers)
    assert retry.status_code == 201 and retry.json()["id"] == str(record_id)
    assert (await owner.get(BASE)).json() == [retry.json()]
    assert (await owner.get(f"{BASE}/{record_id}/download")).content == image_bytes()
    assert len(list(store.directory.iterdir())) == 1


@pytest.mark.parametrize("failure", ["object", "row"])
async def test_deletion_retry_after_interruption(
    owner, saved_document, database, failure, monkeypatch
):
    path = f"{BASE}/{saved_document}"
    store = app.state.document_store
    if failure == "object":

        def fail_delete(document_id):
            raise OSError("test failure")

        with monkeypatch.context() as patch:
            patch.setattr(store, "delete", fail_delete)
            result = await owner.delete(path)
    else:
        interrupt = fail_sql("DELETE FROM documents")
        event.listen(app.state.engine, "before_cursor_execute", interrupt)
        try:
            result = await owner.delete(path)
        finally:
            event.remove(app.state.engine, "before_cursor_execute", interrupt)
    assert result.status_code == 503
    assert (await owner.get(BASE)).json() == []
    assert (await owner.get(f"{path}/download")).status_code == 404
    with Session(database) as db:
        assert db.get(Document, saved_document).state == "pending_delete"
    assert (store.directory / saved_document.hex).exists() == (failure == "object")
    assert (await owner.delete(path)).status_code == 204
    with Session(database) as db:
        assert db.get(Document, saved_document) is None
    assert not (store.directory / saved_document.hex).exists()


async def test_offline_reconciliation_is_repeatable(owner, database, monkeypatch, capsys):
    key = AESGCM.generate_key(256)
    app.state.vault_cipher = VaultCipher(key)
    key_path = app.state.document_store.directory.parent / "test.key"
    key_path.write_bytes(key)
    key_path.chmod(0o600)
    monkeypatch.setenv("CLOUDVAULT_KEY_PATH", str(key_path))
    ids = []
    for name in ("complete", "missing", "delete", "damaged"):
        result = await owner.post(BASE, files={"file": (name + ".png", image_bytes(), "image/png")})
        ids.append(UUID(result.json()["id"]))
    complete, missing, deleting, damaged = ids
    store = app.state.document_store
    store.delete(missing)
    (store.directory / damaged.hex).write_bytes(b"bad")
    with Session(database) as db:
        for record_id in ids:
            db.get(Document, record_id).state = (
                "pending_delete" if record_id == deleting else "pending_upload"
            )
        db.commit()
    monkeypatch.setattr(sys, "argv", ["reconcile_documents"])
    assert reconcile_documents.main() == 1
    assert "dry run: 4 pending" in capsys.readouterr().out
    assert (await owner.get(BASE)).json() == []
    assert (store.directory / deleting.hex).exists()
    monkeypatch.setattr(sys, "argv", ["reconcile_documents", "--apply"])
    assert reconcile_documents.main() == 1
    assert (await owner.get(f"{BASE}/{complete}/download")).content == image_bytes()
    assert not (store.directory / deleting.hex).exists()
    with Session(database) as db:
        assert db.get(Document, missing) is None and db.get(Document, deleting) is None
        assert db.get(Document, damaged).state == "pending_upload"
    assert reconcile_documents.main() == 1
    assert "apply: 1 pending" in capsys.readouterr().out

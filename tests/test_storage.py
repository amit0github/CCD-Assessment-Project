import json
import sys
from contextlib import closing
from io import BytesIO
from uuid import UUID, uuid4, uuid5

import boto3
import httpx
import pytest
from botocore.config import Config
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import main, reconcile_documents
from app.database import ROOT
from app.models import Document, User
from app.security.encryption import InvalidEnvelope, VaultCipher, VaultField
from app.services.documents import create_document
from app.storage.local import LocalStorage
from app.storage.s3 import S3Storage

BUCKET = "cloudvault-example-private"
REGION = "ap-south-1"
BASE = "/api/v1/documents"


def params(document_id):
    return {"Bucket": BUCKET, "Key": "documents/" + document_id.hex}


def put_params(document_id, body):
    return {
        **params(document_id),
        "Body": body,
        "ContentType": "application/octet-stream",
        "ServerSideEncryption": "AES256",
        "IfNoneMatch": "*",
    }


def body_response(data):
    return {"Body": StreamingBody(BytesIO(data), len(data)), "ContentLength": len(data)}


@pytest.fixture
def s3_stub(monkeypatch, tmp_path):
    # Use fictional credentials and isolated settings. Any unexpected call fails in Stubber.
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "empty-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "empty-credentials"))
    session = boto3.Session(aws_access_key_id="testing", aws_secret_access_key="testing")
    client = session.client(
        "s3", region_name=REGION, config=Config(ignore_configured_endpoint_urls=True)
    )
    with closing(client), Stubber(client) as stub:
        yield S3Storage(client, BUCKET), stub
        stub.assert_no_pending_responses()


@pytest.mark.parametrize("backend", ["local", "s3"])
def test_encrypted_storage_contract(backend, tmp_path, s3_stub):
    document_id = uuid4()
    owner = uuid4()
    cipher = VaultCipher(AESGCM.generate_key(256))
    context = {"owner_id": owner, "record_id": document_id, "field": VaultField.DOCUMENT_CONTENT}
    ciphertext = cipher.encrypt(b"fictional contents", **context)
    if backend == "s3":
        store, stub = s3_stub
        stub.add_response("put_object", {}, put_params(document_id, ciphertext))
        stub.add_client_error(
            "put_object",
            "PreconditionFailed",
            http_status_code=412,
            expected_params=put_params(document_id, ciphertext),
        )
        stub.add_response("get_object", body_response(ciphertext), params(document_id))
        stub.add_response("get_object", body_response(ciphertext), params(document_id))
        for _ in range(2):
            stub.add_response("delete_object", {}, params(document_id))
    else:
        store = LocalStorage(tmp_path / "local")
    store.put(document_id, ciphertext)
    with pytest.raises(FileExistsError):
        store.put(document_id, ciphertext)
    assert store.get(document_id, 4) == ciphertext[:5]
    assert (
        cipher.decrypt(store.get(document_id, len(ciphertext)), **context) == b"fictional contents"
    )
    store.delete(document_id)
    store.delete(document_id)


@pytest.mark.parametrize("operation", ["get_object", "put_object", "delete_object"])
def test_access_denied_is_sanitised(s3_stub, operation):
    store, stub = s3_stub
    document_id = uuid4()
    expected = (
        put_params(document_id, b"ciphertext") if operation == "put_object" else params(document_id)
    )
    stub.add_client_error(
        operation, "AccessDenied", "private details", http_status_code=403, expected_params=expected
    )
    with pytest.raises(OSError) as error:
        if operation == "get_object":
            store.get(document_id, 128)
        elif operation == "put_object":
            store.put(document_id, b"ciphertext")
        else:
            store.delete(document_id)
    assert not isinstance(error.value, FileNotFoundError)
    assert "private details" not in str(error.value)


def test_only_explicit_missing_key_is_absent(s3_stub):
    store, stub = s3_stub
    document_id = uuid4()
    for code in ("NoSuchKey", "NoSuchBucket"):
        stub.add_client_error(
            "get_object", code, http_status_code=404, expected_params=params(document_id)
        )
    with pytest.raises(FileNotFoundError):
        store.get(document_id, 32)
    with pytest.raises(OSError) as error:
        store.get(document_id, 32)
    assert not isinstance(error.value, FileNotFoundError)


def test_incomplete_stream_is_closed_and_rejected(s3_stub):
    store, stub = s3_stub
    document_id = uuid4()
    stream = BytesIO(b"")
    stub.add_response("get_object", {"Body": StreamingBody(stream, 10)}, params(document_id))
    with pytest.raises(OSError, match="S3 read failed"):
        store.get(document_id, 10)
    assert stream.closed


@pytest.fixture
def production(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "environment", "production")
    monkeypatch.setenv("CLOUDVAULT_DB_PATH", str(tmp_path / "test.sqlite3"))
    monkeypatch.setenv("CLOUDVAULT_ORIGIN", "https://vault.example.com")
    monkeypatch.setenv("CLOUDVAULT_S3_BUCKET", BUCKET)
    monkeypatch.setenv("AWS_REGION", REGION)
    monkeypatch.setenv("CLOUDVAULT_DOCUMENT_DIR", str(tmp_path / "unused-local"))
    # Test storage selection on Windows without bypassing key validation in application code.
    monkeypatch.setattr(
        main, "load_cipher", lambda *, production: VaultCipher(AESGCM.generate_key(256))
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "setting, value",
    [
        ("CLOUDVAULT_S3_BUCKET", ""),
        ("CLOUDVAULT_S3_BUCKET", "public/path"),
        ("AWS_REGION", ""),
        ("AWS_REGION", "https://example.com"),
    ],
)
async def test_production_fails_closed(production, monkeypatch, setting, value):
    monkeypatch.setenv(setting, value)
    monkeypatch.setattr(boto3, "client", lambda *a, **kw: pytest.fail("Unexpected AWS client"))
    with pytest.raises(ValueError, match=setting):
        async with main.app.router.lifespan_context(main.app):
            pytest.fail("Startup should have failed")


@pytest.mark.anyio
async def test_production_uses_only_s3_and_role_credentials(production, monkeypatch, s3_stub):
    store, _ = s3_stub

    def client(service, **options):
        assert service == "s3"
        assert options["region_name"] == REGION and options["use_ssl"] is True
        assert set(options) == {"region_name", "use_ssl", "config"}
        assert options["config"].ignore_configured_endpoint_urls
        return store.client

    monkeypatch.setattr(boto3, "client", client)
    async with main.app.router.lifespan_context(main.app):
        assert isinstance(main.app.state.document_store, S3Storage)
        assert main.app.state.document_store.bucket == BUCKET
    assert not hasattr(main.app.state, "document_store")


def test_policy_allows_only_document_operations_over_tls():
    policy = json.loads((ROOT / "deploy/iam/cloudvault-ec2-s3.json").read_text())
    assert len(policy["Statement"]) == 1
    statement = policy["Statement"][0]
    assert statement["Effect"] == "Allow"
    assert set(statement["Action"]) == {"s3:PutObject", "s3:GetObject", "s3:DeleteObject"}
    assert statement["Resource"] == f"arn:aws:s3:::{BUCKET}/documents/*"
    assert statement["Condition"] == {"Bool": {"aws:SecureTransport": "true"}}
    bucket_policy = json.loads((ROOT / "deploy/iam/cloudvault-bucket-policy.json").read_text())
    assert len(bucket_policy["Statement"]) == 1
    deny = bucket_policy["Statement"][0]
    assert deny["Effect"] == "Deny" and deny["Principal"] == "*"
    assert deny["Action"] == "s3:*"
    assert deny["Condition"] == {"Bool": {"aws:SecureTransport": "false"}}
    assert set(deny["Resource"]) == {f"arn:aws:s3:::{BUCKET}", f"arn:aws:s3:::{BUCKET}/*"}


@pytest.mark.anyio
async def test_document_api_s3_lifecycle_and_retries(client, database, s3_stub, monkeypatch):
    store, stub = s3_stub
    main.app.state.document_store = store
    cipher = VaultCipher(AESGCM.generate_key(256))
    main.app.state.vault_cipher = cipher
    client.headers["Origin"] = "http://test"
    account = {"email": "owner@example.com", "password": "Fictional login password"}
    token = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = token.json()["csrf_token"]
    assert (await client.post("/api/v1/auth/register", json=account)).status_code == 202
    login = await client.post("/api/v1/auth/login", json=account)
    owner_id = UUID(login.json()["id"])
    token = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = token.json()["csrf_token"]
    upload_key = uuid4()
    document_id = uuid5(owner_id, upload_key.hex)
    headers = {"Idempotency-Key": str(upload_key)}
    source = BytesIO()
    Image.new("RGB", (12, 12), "blue").save(source, format="PNG")
    data = source.getvalue()
    files = {"file": ("private-name.png", data, "image/png")}
    written = []
    put = store.client.put_object

    def capture(**kwargs):
        written.append(kwargs["Body"])
        return put(**kwargs)

    monkeypatch.setattr(store.client, "put_object", capture)
    stub.add_client_error(
        "put_object",
        "AccessDenied",
        http_status_code=403,
        expected_params=put_params(document_id, ANY),
    )
    assert (await client.post(BASE, files=files, headers=headers)).status_code == 503
    assert (await client.get(BASE)).json() == []
    stub.add_response("put_object", {}, put_params(document_id, ANY))
    result = await client.post(BASE, files=files, headers=headers)
    assert result.status_code == 201 and result.json()["id"] == str(document_id)
    assert (await client.post(BASE, files=files, headers=headers)).json() == result.json()
    assert len(written) == 2
    envelope = written[-1]
    assert envelope != data and b"private-name" not in envelope
    assert (
        cipher.decrypt(
            envelope, owner_id=owner_id, record_id=document_id, field=VaultField.DOCUMENT_CONTENT
        )
        == data
    )
    assert (await client.get(BASE)).json() == [result.json()]
    path = f"{BASE}/{document_id}"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main.app),
        base_url="http://test",
        headers={"Origin": "http://test"},
    ) as other:
        token = await other.get("/api/v1/auth/csrf")
        other.headers["X-CSRF-Token"] = token.json()["csrf_token"]
        account = {**account, "email": "other@example.com"}
        assert (await other.post("/api/v1/auth/register", json=account)).status_code == 202
        assert (await other.post("/api/v1/auth/login", json=account)).status_code == 200
        token = await other.get("/api/v1/auth/csrf")
        other.headers["X-CSRF-Token"] = token.json()["csrf_token"]
        assert (await other.get(f"{path}/download")).status_code == 404
        assert (await other.delete(path)).status_code == 404
    stub.add_response("get_object", body_response(envelope), params(document_id))
    assert (await client.get(f"{path}/download")).content == data
    stub.add_client_error(
        "get_object", "AccessDenied", http_status_code=403, expected_params=params(document_id)
    )
    assert (await client.get(f"{path}/download")).status_code == 503
    stub.add_client_error(
        "delete_object", "AccessDenied", http_status_code=403, expected_params=params(document_id)
    )
    assert (await client.delete(path)).status_code == 503
    assert (await client.get(BASE)).json() == []
    stub.add_response("delete_object", {}, params(document_id))
    assert (await client.delete(path)).status_code == 204
    with Session(database) as db:
        assert db.scalar(select(Document)) is None


def test_conditional_retry_verifies_stored_object_before_publication(s3_stub, database):
    store, stub = s3_stub
    cipher = VaultCipher(AESGCM.generate_key(256))
    key = uuid4()
    image = BytesIO()
    Image.new("RGB", (12, 12), "blue").save(image, format="PNG")
    data = image.getvalue()
    with Session(database) as db:
        user = User(email="first@example.com", password_hash="fixture")
        db.add(user)
        db.commit()
        owner_id = user.id
        record_id = uuid5(owner_id, key.hex)
        args = (db, cipher, store, owner_id, "sample.png", "image/png", data, key)
        stub.add_client_error(
            "put_object",
            "ServiceUnavailable",
            http_status_code=503,
            expected_params=put_params(record_id, ANY),
        )
        with pytest.raises(OSError):
            create_document(*args)
        assert db.get(Document, record_id).state == "pending_upload"
        valid = cipher.encrypt(
            data, owner_id=owner_id, record_id=record_id, field=VaultField.DOCUMENT_CONTENT
        )
        for envelope in (valid[:-1] + bytes([valid[-1] ^ 1]), valid):
            stub.add_client_error(
                "put_object",
                "PreconditionFailed",
                http_status_code=412,
                expected_params=put_params(record_id, ANY),
            )
            stub.add_response("get_object", body_response(envelope), params(record_id))
        with pytest.raises(InvalidEnvelope):
            create_document(*args)
        assert db.get(Document, record_id).state == "pending_upload"
        assert create_document(*args).id == record_id
        assert db.scalars(select(Document)).one().state == "ready"


def test_recovery_preserves_pending_row_on_ambiguous_403(
    database, migration_config, s3_stub, monkeypatch, capsys
):
    store, stub = s3_stub
    cipher = VaultCipher(AESGCM.generate_key(256))
    monkeypatch.setenv("CLOUDVAULT_ENV", "production")
    monkeypatch.setenv("CLOUDVAULT_DB_PATH", str(migration_config.attributes["db_path"]))
    monkeypatch.setenv("CLOUDVAULT_S3_BUCKET", BUCKET)
    monkeypatch.setenv("AWS_REGION", REGION)
    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: store.client)
    monkeypatch.setattr(reconcile_documents, "load_cipher", lambda *, production: cipher)
    monkeypatch.setattr(sys, "argv", ["reconcile_documents", "--apply"])
    with Session(database) as db:
        user = User(email="first@example.com", password_hash="fixture")
        db.add(user)
        db.commit()
        key = uuid4()
        record_id = uuid5(user.id, key.hex)
        image = BytesIO()
        Image.new("RGB", (12, 12), "blue").save(image, format="PNG")
        stub.add_client_error(
            "put_object",
            "AccessDenied",
            http_status_code=403,
            expected_params=put_params(record_id, ANY),
        )
        with pytest.raises(OSError):
            create_document(
                db, cipher, store, user.id, "sample.png", "image/png", image.getvalue(), key
            )
    stub.add_client_error(
        "get_object", "AccessDenied", http_status_code=403, expected_params=params(record_id)
    )
    assert reconcile_documents.main() == 1
    assert "unresolved" in capsys.readouterr().out
    with Session(database) as db:
        assert db.get(Document, record_id).state == "pending_upload"

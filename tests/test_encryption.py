from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.orm import Session

from app.models import Credential, User
from app.security.encryption import InvalidEnvelope, VaultCipher, VaultField


@pytest.fixture
def cipher():
    return VaultCipher(AESGCM.generate_key(bit_length=256))


@pytest.fixture
def context():
    return {
        "owner_id": uuid4(),
        "record_id": uuid4(),
        "field": VaultField.CREDENTIAL_PASSWORD,
    }


@pytest.mark.parametrize("payload", [b"", "Fictional café 🔒".encode(), bytes(range(256))])
def test_round_trip(cipher, context, payload):
    envelope = cipher.encrypt(payload, **context)
    assert envelope[:1] == b"\x01"
    assert len(envelope) == 1 + 12 + len(payload) + 16
    assert cipher.decrypt(envelope, **context) == payload


def test_repeated_encryption_uses_fresh_nonces(cipher, context):
    first = cipher.encrypt(b"sample", **context)
    second = cipher.encrypt(b"sample", **context)
    assert first[1:13] != second[1:13]
    assert first[13:] != second[13:]


@pytest.mark.parametrize("offset", [0, 1, 13, -1], ids=["version", "nonce", "body", "tag"])
def test_tampering_fails(cipher, context, offset):
    envelope = bytearray(cipher.encrypt(b"sample", **context))
    envelope[offset] ^= 1
    with pytest.raises(InvalidEnvelope):
        cipher.decrypt(bytes(envelope), **context)


def test_truncated_envelopes_fail(cipher, context):
    envelope = cipher.encrypt(b"sample", **context)
    for truncated in (b"", envelope[:13], envelope[:-1]):
        with pytest.raises(InvalidEnvelope):
            cipher.decrypt(truncated, **context)


def test_wrong_key_fails(cipher, context):
    envelope = cipher.encrypt(b"sample", **context)
    other = VaultCipher(AESGCM.generate_key(bit_length=256))
    with pytest.raises(InvalidEnvelope):
        other.decrypt(envelope, **context)


@pytest.mark.parametrize("attribute", ["owner_id", "record_id", "field"])
def test_swapping_context_fails(cipher, context, attribute):
    envelope = cipher.encrypt(b"sample", **context)
    context[attribute] = VaultField.CREDENTIAL_METADATA if attribute == "field" else uuid4()
    with pytest.raises(InvalidEnvelope):
        cipher.decrypt(envelope, **context)


def test_encrypted_columns_survive_database_reopen(database, cipher):
    owner_id, record_id = uuid4(), uuid4()
    identity = {"owner_id": owner_id, "record_id": record_id}
    metadata = b'{"title":"Fictional account"}'
    password = b"fictional-password"
    with Session(database) as db:
        db.add(User(id=owner_id, email="owner@example.test", password_hash="fixture-hash"))
        db.flush()
        db.add(
            Credential(
                id=record_id,
                owner_id=owner_id,
                encrypted_metadata=cipher.encrypt(
                    metadata, field=VaultField.CREDENTIAL_METADATA, **identity
                ),
                encrypted_password=cipher.encrypt(
                    password, field=VaultField.CREDENTIAL_PASSWORD, **identity
                ),
            )
        )
        db.commit()

    database.dispose()
    with Session(database) as db:
        stored = db.get(Credential, record_id)
        assert metadata not in stored.encrypted_metadata
        assert password not in stored.encrypted_password
        assert (
            cipher.decrypt(
                stored.encrypted_metadata, field=VaultField.CREDENTIAL_METADATA, **identity
            )
            == metadata
        )
        assert (
            cipher.decrypt(
                stored.encrypted_password, field=VaultField.CREDENTIAL_PASSWORD, **identity
            )
            == password
        )

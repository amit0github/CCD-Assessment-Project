"""Encrypt credential fields independently and read only the owner's metadata."""

from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app.models import Credential
from app.schemas import CredentialCreate, CredentialMetadata, CredentialView
from app.security.encryption import InvalidEnvelope, VaultCipher, VaultField


def create_credential(
    db: Session, cipher: VaultCipher, owner_id: UUID, data: CredentialCreate
) -> CredentialView:
    record_id = uuid4()
    metadata = CredentialMetadata.model_validate(data.model_dump(exclude={"password"}))
    record = Credential(
        id=record_id,
        owner_id=owner_id,
        encrypted_metadata=cipher.encrypt(
            metadata.model_dump_json().encode(),
            owner_id=owner_id,
            record_id=record_id,
            field=VaultField.CREDENTIAL_METADATA,
        ),
        encrypted_password=cipher.encrypt(
            data.password.get_secret_value().encode(),
            owner_id=owner_id,
            record_id=record_id,
            field=VaultField.CREDENTIAL_PASSWORD,
        ),
    )
    db.add(record)
    db.flush()
    view = CredentialView(id=record_id, created_at=record.created_at, **metadata.model_dump())
    db.commit()
    return view


def _metadata_query(owner_id: UUID):
    return (
        select(Credential)
        .where(Credential.owner_id == owner_id)
        .options(defer(Credential.encrypted_password, raiseload=True))
    )


def _view(cipher: VaultCipher, record: Credential) -> CredentialView:
    payload = cipher.decrypt(
        record.encrypted_metadata,
        owner_id=record.owner_id,
        record_id=record.id,
        field=VaultField.CREDENTIAL_METADATA,
    )
    try:
        metadata = CredentialMetadata.model_validate_json(payload)
    except ValidationError:
        raise InvalidEnvelope("Invalid credential metadata") from None
    return CredentialView(id=record.id, created_at=record.created_at, **metadata.model_dump())


def list_credentials(
    db: Session, cipher: VaultCipher, owner_id: UUID, limit: int, offset: int
) -> list[CredentialView]:
    query = (
        _metadata_query(owner_id)
        .order_by(Credential.created_at.desc(), Credential.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [_view(cipher, record) for record in db.scalars(query)]


def get_credential(
    db: Session, cipher: VaultCipher, owner_id: UUID, record_id: UUID
) -> CredentialView | None:
    record = db.scalar(_metadata_query(owner_id).where(Credential.id == record_id))
    return _view(cipher, record) if record else None

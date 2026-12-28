"""Encrypt credential fields independently and read only the owner's metadata."""

from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, defer

from app.models import Credential
from app.schemas import (
    CredentialCreate,
    CredentialMetadata,
    CredentialSearch,
    CredentialUpdate,
    CredentialView,
)
from app.security.encryption import InvalidEnvelope, VaultCipher, VaultField

SEARCH_LIMIT = 1000


class SearchLimitExceeded(ValueError):
    """The owner's vault exceeds the supported in-memory search size."""


def _encrypt_metadata(
    cipher: VaultCipher, owner_id: UUID, record_id: UUID, metadata: CredentialMetadata
) -> bytes:
    return cipher.encrypt(
        metadata.model_dump_json().encode(),
        owner_id=owner_id,
        record_id=record_id,
        field=VaultField.CREDENTIAL_METADATA,
    )


def _encrypt_password(cipher: VaultCipher, owner_id: UUID, record_id: UUID, password: str) -> bytes:
    return cipher.encrypt(
        password.encode(),
        owner_id=owner_id,
        record_id=record_id,
        field=VaultField.CREDENTIAL_PASSWORD,
    )


def create_credential(
    db: Session, cipher: VaultCipher, owner_id: UUID, data: CredentialCreate
) -> CredentialView:
    record_id = uuid4()
    metadata = CredentialMetadata.model_validate(data.model_dump(exclude={"password"}))
    record = Credential(
        id=record_id,
        owner_id=owner_id,
        encrypted_metadata=_encrypt_metadata(cipher, owner_id, record_id, metadata),
        encrypted_password=_encrypt_password(
            cipher, owner_id, record_id, data.password.get_secret_value()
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


def _read_metadata(cipher: VaultCipher, record: Credential) -> CredentialMetadata:
    payload = cipher.decrypt(
        record.encrypted_metadata,
        owner_id=record.owner_id,
        record_id=record.id,
        field=VaultField.CREDENTIAL_METADATA,
    )
    try:
        return CredentialMetadata.model_validate_json(payload)
    except ValidationError:
        raise InvalidEnvelope("Invalid credential metadata") from None


def _view(cipher: VaultCipher, record: Credential) -> CredentialView:
    metadata = _read_metadata(cipher, record)
    return CredentialView(id=record.id, created_at=record.created_at, **metadata.model_dump())


def _ordered_metadata(owner_id: UUID):
    return _metadata_query(owner_id).order_by(Credential.created_at.desc(), Credential.id.desc())


def list_credentials(
    db: Session, cipher: VaultCipher, owner_id: UUID, limit: int, offset: int
) -> list[CredentialView]:
    query = _ordered_metadata(owner_id).limit(limit).offset(offset)
    return [_view(cipher, record) for record in db.scalars(query)]


def searchable_credentials(
    db: Session, cipher: VaultCipher, owner_id: UUID
) -> list[CredentialView]:
    # Check the bound before decrypting or returning a misleading partial result.
    records = db.scalars(_ordered_metadata(owner_id).limit(SEARCH_LIMIT + 1)).all()
    if len(records) > SEARCH_LIMIT:
        raise SearchLimitExceeded
    return [_view(cipher, record) for record in records]


def search_credentials(
    db: Session, cipher: VaultCipher, owner_id: UUID, filters: CredentialSearch
) -> list[CredentialView]:
    query = filters.query.strip().casefold()
    category = filters.category.casefold() if filters.category else None
    results = []
    for view in searchable_credentials(db, cipher, owner_id):
        if category and (view.category or "").casefold() != category:
            continue
        fields = (view.title, view.username, str(view.url or ""), view.category or "")
        if any(query in field.casefold() for field in fields):
            results.append(view)
    return results[filters.offset : filters.offset + filters.limit]


def list_categories(db: Session, cipher: VaultCipher, owner_id: UUID) -> list[str]:
    categories = {}
    for view in searchable_credentials(db, cipher, owner_id):
        if view.category:
            categories.setdefault(view.category.casefold(), view.category)
    return sorted(categories.values(), key=str.casefold)


def get_credential(
    db: Session, cipher: VaultCipher, owner_id: UUID, record_id: UUID
) -> CredentialView | None:
    record = db.scalar(_metadata_query(owner_id).where(Credential.id == record_id))
    return _view(cipher, record) if record else None


def reveal_password(
    db: Session, cipher: VaultCipher, owner_id: UUID, record_id: UUID
) -> str | None:
    envelope = db.scalar(
        select(Credential.encrypted_password).where(
            Credential.owner_id == owner_id, Credential.id == record_id
        )
    )
    if envelope is None:
        return None
    try:
        return cipher.decrypt(
            envelope, owner_id=owner_id, record_id=record_id, field=VaultField.CREDENTIAL_PASSWORD
        ).decode()
    except UnicodeDecodeError:
        raise InvalidEnvelope("Invalid credential password") from None


def update_credential(
    db: Session, cipher: VaultCipher, owner_id: UUID, record_id: UUID, changes: CredentialUpdate
) -> CredentialView | None:
    record = db.scalar(_metadata_query(owner_id).where(Credential.id == record_id))
    if record is None:
        return None
    metadata = _read_metadata(cipher, record)
    fields = changes.model_dump(exclude_unset=True, exclude={"password"})
    values = {}
    if fields:
        metadata = CredentialMetadata.model_validate({**metadata.model_dump(), **fields})
        values["encrypted_metadata"] = _encrypt_metadata(cipher, owner_id, record_id, metadata)
    if changes.password is not None:
        values["encrypted_password"] = _encrypt_password(
            cipher, owner_id, record_id, changes.password.get_secret_value()
        )
    db.execute(
        update(Credential)
        .where(Credential.owner_id == owner_id, Credential.id == record_id)
        .values(**values)
    )
    view = CredentialView(id=record_id, created_at=record.created_at, **metadata.model_dump())
    db.commit()
    return view


def delete_credential(db: Session, owner_id: UUID, record_id: UUID) -> bool:
    deleted = db.scalar(
        delete(Credential)
        .where(Credential.owner_id == owner_id, Credential.id == record_id)
        .returning(Credential.id)
    )
    db.commit()
    return deleted is not None

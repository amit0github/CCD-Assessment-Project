"""Persist encrypted document metadata and publish only completed uploads."""

from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document
from app.schemas import DocumentMetadata, DocumentView
from app.security.encryption import InvalidEnvelope, VaultCipher, VaultField
from app.services.file_validation import validate_document
from app.storage.local import LocalStorage


def create_document(
    db: Session,
    cipher: VaultCipher,
    store: LocalStorage,
    owner_id: UUID,
    filename: str,
    content_type: str,
    data: bytes,
) -> DocumentView:
    metadata = validate_document(filename, content_type, data)
    record_id = uuid4()
    identity = {"owner_id": owner_id, "record_id": record_id}
    record = Document(
        id=record_id,
        owner_id=owner_id,
        encrypted_metadata=cipher.encrypt(
            metadata.model_dump_json().encode(), field=VaultField.DOCUMENT_METADATA, **identity
        ),
    )
    ciphertext = cipher.encrypt(data, field=VaultField.DOCUMENT_CONTENT, **identity)
    # Persist the pending identity before writing the object so interruptions can be reconciled.
    db.add(record)
    db.commit()
    store.put(record_id, ciphertext)
    record.state = "ready"
    db.flush()
    view = DocumentView(id=record_id, created_at=record.created_at, **metadata.model_dump())
    db.commit()
    return view


def list_documents(
    db: Session, cipher: VaultCipher, owner_id: UUID, limit: int, offset: int
) -> list[DocumentView]:
    query = (
        select(Document)
        .where(Document.owner_id == owner_id, Document.state == "ready")
        .order_by(Document.created_at.desc(), Document.id.desc())
        .limit(limit)
        .offset(offset)
    )
    views = []
    for record in db.scalars(query):
        payload = cipher.decrypt(
            record.encrypted_metadata,
            owner_id=owner_id,
            record_id=record.id,
            field=VaultField.DOCUMENT_METADATA,
        )
        try:
            metadata = DocumentMetadata.model_validate_json(payload)
        except ValidationError:
            raise InvalidEnvelope("Invalid document metadata") from None
        views.append(
            DocumentView(id=record.id, created_at=record.created_at, **metadata.model_dump())
        )
    return views

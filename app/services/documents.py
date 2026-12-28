"""Owner-scoped document operations and recoverable storage transitions."""

from hashlib import sha256
from uuid import UUID, uuid4, uuid5

from pydantic import ValidationError
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.models import Document
from app.schemas import DocumentMetadata, DocumentView, StoredDocumentMetadata
from app.security.encryption import HEADER_SIZE, TAG_SIZE, InvalidEnvelope, VaultCipher, VaultField
from app.services.file_validation import MAX_FILE_BYTES, validate_document
from app.storage import DocumentStore


class UploadConflict(ValueError):
    """An upload key was reused for a different document or a pending deletion."""


def _metadata(cipher: VaultCipher, record: Document) -> StoredDocumentMetadata:
    payload = cipher.decrypt(
        record.encrypted_metadata,
        owner_id=record.owner_id,
        record_id=record.id,
        field=VaultField.DOCUMENT_METADATA,
    )
    try:
        metadata = StoredDocumentMetadata.model_validate_json(payload)
    except ValidationError:
        raise InvalidEnvelope("Invalid document metadata") from None
    if metadata.size_bytes > MAX_FILE_BYTES:
        raise InvalidEnvelope("Invalid document size")
    return metadata


def _view(record: Document, metadata: StoredDocumentMetadata) -> DocumentView:
    return DocumentView(
        id=record.id,
        created_at=record.created_at,
        **metadata.model_dump(exclude={"content_digest"}),
    )


def _read_content(
    store: DocumentStore, cipher: VaultCipher, record: Document, metadata: StoredDocumentMetadata
) -> bytes:
    expected = metadata.size_bytes + HEADER_SIZE + TAG_SIZE
    envelope = store.get(record.id, expected)
    if len(envelope) != expected:
        raise InvalidEnvelope("Invalid document length")
    data = cipher.decrypt(
        envelope, owner_id=record.owner_id, record_id=record.id, field=VaultField.DOCUMENT_CONTENT
    )
    if metadata.content_digest and sha256(data).hexdigest() != metadata.content_digest:
        raise InvalidEnvelope("Document content mismatch")
    return data


def _publish(db: Session, owner_id: UUID, record_id: UUID) -> None:
    published = db.scalar(
        update(Document)
        .where(
            Document.id == record_id,
            Document.owner_id == owner_id,
            Document.state == "pending_upload",
        )
        .values(state="ready")
        .returning(Document.id)
    )
    if published is None:
        raise UploadConflict
    db.commit()


def create_document(
    db: Session,
    cipher: VaultCipher,
    store: DocumentStore,
    owner_id: UUID,
    filename: str,
    content_type: str,
    data: bytes,
    upload_key: UUID | None = None,
) -> DocumentView:
    validated = validate_document(filename, content_type, data)
    metadata = StoredDocumentMetadata(
        **validated.model_dump(), content_digest=sha256(data).hexdigest()
    )
    # The same retry key produces a stable ID only within this account.
    record_id = uuid5(owner_id, upload_key.hex) if upload_key else uuid4()
    identity = {"owner_id": owner_id, "record_id": record_id}
    statement = insert(Document).values(
        id=record_id,
        owner_id=owner_id,
        encrypted_metadata=cipher.encrypt(
            metadata.model_dump_json().encode(), field=VaultField.DOCUMENT_METADATA, **identity
        ),
    )
    inserted = db.scalar(
        statement.on_conflict_do_nothing(index_elements=[Document.id]).returning(Document.id)
    )
    record = db.scalar(
        select(Document).where(Document.id == record_id, Document.owner_id == owner_id)
    )
    if record is None or record.state == "pending_delete":
        raise UploadConflict
    view = _view(record, metadata)
    if inserted is None:
        if _metadata(cipher, record) != metadata:
            raise UploadConflict
        if record.state == "ready":
            return view
    # Persist the pending identity before writing the object so interruptions can be reconciled.
    db.commit()
    ciphertext = cipher.encrypt(data, field=VaultField.DOCUMENT_CONTENT, **identity)
    try:
        store.put(record_id, ciphertext)
    except FileExistsError:
        # Conditional writes distinguish a retry from an absent object without ListBucket.
        if inserted is not None:
            raise UploadConflict from None
        _read_content(store, cipher, record, metadata)
    _publish(db, owner_id, record_id)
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
    return [_view(record, _metadata(cipher, record)) for record in db.scalars(query)]


def download_document(
    db: Session, cipher: VaultCipher, store: DocumentStore, owner_id: UUID, record_id: UUID
) -> tuple[DocumentMetadata, bytes] | None:
    record = db.scalar(
        select(Document).where(
            Document.id == record_id, Document.owner_id == owner_id, Document.state == "ready"
        )
    )
    if record is None:
        return None
    metadata = _metadata(cipher, record)
    return metadata, _read_content(store, cipher, record, metadata)


def _remove_pending(db: Session, owner_id: UUID, record_id: UUID, state: str) -> None:
    db.execute(
        delete(Document).where(
            Document.id == record_id, Document.owner_id == owner_id, Document.state == state
        )
    )
    db.commit()


def delete_document(db: Session, store: DocumentStore, owner_id: UUID, record_id: UUID) -> bool:
    marked = db.scalar(
        update(Document)
        .where(
            Document.id == record_id,
            Document.owner_id == owner_id,
            Document.state.in_(("ready", "pending_delete")),
        )
        .values(state="pending_delete")
        .returning(Document.id)
    )
    db.commit()
    if marked is None:
        return False
    store.delete(record_id)
    _remove_pending(db, owner_id, record_id, "pending_delete")
    return True


def reconcile_document(
    db: Session, cipher: VaultCipher, store: DocumentStore, record: Document, *, apply: bool
) -> str:
    """Inspect or finish one interrupted operation while the application is offline."""
    owner_id, record_id = record.owner_id, record.id
    if record.state == "pending_delete":
        if apply:
            delete_document(db, store, owner_id, record_id)
        return "finish deletion"
    if record.state != "pending_upload":
        raise ValueError("Only pending documents can be reconciled")
    metadata = _metadata(cipher, record)
    try:
        _read_content(store, cipher, record, metadata)
    except FileNotFoundError:
        if apply:
            _remove_pending(db, owner_id, record_id, "pending_upload")
        return "remove missing upload"
    if apply:
        _publish(db, owner_id, record_id)
    return "publish verified upload"

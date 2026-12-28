"""Persistent records. Times are UTC Unix seconds and vault payloads are opaque bytes."""

from time import time
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> int:
    return int(time())


class Base(DeclarativeBase):
    pass


class Record:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[int] = mapped_column(default=now)


class User(Record, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(collation="NOCASE"), unique=True)
    password_hash: Mapped[str]


class OwnedRecord(Record):
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)


class Session(OwnedRecord, Base):
    __tablename__ = "sessions"

    token_digest: Mapped[bytes] = mapped_column(unique=True)
    last_seen_at: Mapped[int] = mapped_column(default=now)
    expires_at: Mapped[int]


class Credential(OwnedRecord, Base):
    __tablename__ = "credentials"

    encrypted_metadata: Mapped[bytes]
    encrypted_password: Mapped[bytes]


class Document(OwnedRecord, Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "state IN ('pending_upload', 'ready', 'pending_delete')",
            name="ck_documents_state",
        ),
    )

    encrypted_metadata: Mapped[bytes]
    state: Mapped[str] = mapped_column(server_default="pending_upload")

from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from app.database import make_engine
from app.models import Credential, Document, Session, User


def test_migration_matches_models_and_can_be_reversed(database, migration_config):
    tables = {"users", "sessions", "credentials", "documents", "alembic_version"}
    assert set(inspect(database).get_table_names()) == tables
    command.check(migration_config)
    command.downgrade(migration_config, "base")
    assert inspect(database).get_table_names() == ["alembic_version"]
    command.upgrade(migration_config, "head")
    assert set(inspect(database).get_table_names()) == tables


def test_records_survive_reopening_database(database, migration_config):
    with DBSession(database, expire_on_commit=False) as db:
        user = User(email="owner@example.test", password_hash="fixture-hash")
        db.add(user)
        db.flush()
        session = Session(owner_id=user.id, token_digest=b"digest", expires_at=2000000000)
        credential = Credential(
            owner_id=user.id, encrypted_metadata=b"metadata", encrypted_password=b"payload"
        )
        document = Document(owner_id=user.id, encrypted_metadata=b"document")
        db.add_all([session, credential, document])
        db.commit()

    database.dispose()
    reopened = make_engine(migration_config.attributes["db_path"])
    try:
        with DBSession(reopened) as db:
            assert db.get(User, user.id).email == user.email
            assert db.get(Session, session.id).token_digest == b"digest"
            assert db.get(Credential, credential.id).encrypted_password == b"payload"
            assert db.get(Document, document.id).state == "pending_upload"
            for record in (session, credential, document):
                assert record.id.version == 4
                assert db.get(type(record), record.id).owner_id == user.id
    finally:
        reopened.dispose()


def test_email_uniqueness_and_rollback(database):
    with DBSession(database) as db:
        db.add(User(email="owner@example.test", password_hash="fixture-hash"))
        db.commit()
        db.add(User(email="OWNER@example.test", password_hash="fixture-hash"))
        with pytest.raises(IntegrityError, match="UNIQUE constraint failed"):
            db.commit()
        db.rollback()
        assert db.query(User).count() == 1


@pytest.mark.parametrize(
    "record",
    [
        Session(token_digest=b"digest", expires_at=2000000000),
        Credential(encrypted_metadata=b"metadata", encrypted_password=b"payload"),
        Document(encrypted_metadata=b"document"),
    ],
)
def test_missing_owner_is_rejected(database, record):
    record.owner_id = uuid4()
    with DBSession(database) as db:
        db.add(record)
        with pytest.raises(IntegrityError, match="FOREIGN KEY constraint failed"):
            db.commit()


def test_session_token_digest_is_unique(database):
    with DBSession(database) as db:
        user = User(email="owner@example.test", password_hash="fixture-hash")
        db.add(user)
        db.flush()
        for _ in range(2):
            db.add(Session(owner_id=user.id, token_digest=b"digest", expires_at=2000000000))
        with pytest.raises(IntegrityError, match="UNIQUE constraint failed: sessions.token_digest"):
            db.commit()


def test_invalid_document_state_is_rejected(database):
    with DBSession(database) as db:
        user = User(email="owner@example.test", password_hash="fixture-hash")
        db.add(user)
        db.flush()
        db.add(Document(owner_id=user.id, encrypted_metadata=b"metadata", state="unknown"))
        with pytest.raises(IntegrityError, match="ck_documents_state"):
            db.commit()

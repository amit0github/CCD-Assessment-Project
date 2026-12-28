"""Offline inspection and recovery of interrupted local document operations."""

import argparse
import os

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import make_engine
from app.models import Document
from app.security.encryption import InvalidEnvelope
from app.security.keys import KeyConfigurationError, load_cipher
from app.services.documents import UploadConflict, reconcile_document
from app.storage.local import LocalStorage


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="Apply changes with the server stopped"
    )
    args = parser.parse_args()
    if os.getenv("CLOUDVAULT_ENV", "local") != "local":
        parser.error("This command supports local storage only")
    try:
        cipher = load_cipher(production=False)
        if cipher is None:
            parser.error("Set CLOUDVAULT_KEY_PATH before reconciliation")
        store = LocalStorage.configured()
        if args.apply and not store.directory.is_dir():
            parser.error("Verify the local object directory exists before applying recovery")
        engine = make_engine()
    except (KeyConfigurationError, OSError, ValueError):
        parser.error("Check the local database, storage and key configuration")

    failed = False
    mode = "apply" if args.apply else "dry run"
    try:
        with Session(engine) as db:
            pending = db.scalars(
                select(Document).where(Document.state.in_(("pending_upload", "pending_delete")))
            ).all()
            print(f"{mode}: {len(pending)} pending documents")
            for record in pending:
                record_id = record.id
                try:
                    action = reconcile_document(db, cipher, store, record, apply=args.apply)
                except (OSError, InvalidEnvelope, UploadConflict, SQLAlchemyError):
                    db.rollback()
                    failed = True
                    action = "unresolved; inspect before retrying"
                print(f"{record_id}: {action}")
    except SQLAlchemyError:
        parser.error("Unable to read the local document database")
    finally:
        engine.dispose()
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())

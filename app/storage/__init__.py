"""Encrypted document storage adapters."""

from collections.abc import Iterator
from contextlib import closing, contextmanager
from typing import Protocol
from uuid import UUID

from app.storage.local import LocalStorage
from app.storage.s3 import S3Storage


class DocumentStore(Protocol):
    def put(self, document_id: UUID, ciphertext: bytes) -> None: ...
    def get(self, document_id: UUID, max_bytes: int) -> bytes: ...
    def delete(self, document_id: UUID) -> None: ...


@contextmanager
def configured_storage(production: bool) -> Iterator[DocumentStore]:
    if production:
        store = S3Storage.configured()
        with closing(store.client):
            yield store
    else:
        yield LocalStorage.configured()

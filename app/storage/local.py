"""Local ciphertext storage. Only generated UUIDs are used in object paths."""

import os
from pathlib import Path
from uuid import UUID

from app.database import ROOT


class LocalStorage:
    def __init__(self, directory: Path):
        self.directory = directory

    @classmethod
    def configured(cls) -> "LocalStorage":
        directory = (ROOT / os.getenv("CLOUDVAULT_DOCUMENT_DIR", "data/documents")).resolve()
        if directory.is_relative_to(ROOT / "app" / "static"):
            raise ValueError("Document storage must be outside the public static directory")
        return cls(directory)

    def put(self, document_id: UUID, ciphertext: bytes) -> None:
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = self.directory / document_id.hex
        # Exclusive creation prevents an existing object from being overwritten.
        fd = os.open(
            target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600
        )
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(ciphertext)
                output.flush()
                os.fsync(output.fileno())
        except OSError:
            target.unlink(missing_ok=True)
            raise

    def get(self, document_id: UUID, max_bytes: int) -> bytes:
        with (self.directory / document_id.hex).open("rb") as source:
            return source.read(max_bytes + 1)

    def delete(self, document_id: UUID) -> None:
        (self.directory / document_id.hex).unlink(missing_ok=True)

"""Authenticated, versioned envelopes for recoverable vault data."""

from enum import Enum
from os import urandom
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VERSION = b"\x01"
NONCE_SIZE = 12
TAG_SIZE = 16
HEADER_SIZE = len(VERSION) + NONCE_SIZE


class VaultField(Enum):
    CREDENTIAL_METADATA = b"credential.metadata"
    CREDENTIAL_PASSWORD = b"credential.password"
    DOCUMENT_METADATA = b"document.metadata"
    DOCUMENT_CONTENT = b"document.content"


class InvalidEnvelope(ValueError):
    """The stored value could not be authenticated for the requested record."""


def _context(owner_id: UUID, record_id: UUID, field: VaultField) -> bytes:
    # Fixed-width UUIDs keep the authenticated context unambiguous.
    return VERSION + owner_id.bytes + record_id.bytes + field.value


class VaultCipher:
    def __init__(self, key: bytes):
        if len(key) != 32:
            raise ValueError("AES-256 requires a 32-byte key")
        self._aes = AESGCM(key)

    def encrypt(
        self, plaintext: bytes, *, owner_id: UUID, record_id: UUID, field: VaultField
    ) -> bytes:
        nonce = urandom(NONCE_SIZE)
        sealed = self._aes.encrypt(nonce, plaintext, _context(owner_id, record_id, field))
        return VERSION + nonce + sealed

    def decrypt(
        self, envelope: bytes, *, owner_id: UUID, record_id: UUID, field: VaultField
    ) -> bytes:
        if len(envelope) < HEADER_SIZE + TAG_SIZE or not envelope.startswith(VERSION):
            raise InvalidEnvelope("Vault data could not be authenticated")
        nonce = envelope[len(VERSION) : HEADER_SIZE]
        try:
            return self._aes.decrypt(
                nonce, envelope[HEADER_SIZE:], _context(owner_id, record_id, field)
            )
        except InvalidTag:
            raise InvalidEnvelope("Vault data could not be authenticated") from None

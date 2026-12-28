from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.database import Database
from app.schemas import CredentialCreate, CredentialView
from app.security.encryption import VaultCipher
from app.security.sessions import CurrentUser
from app.services import credentials

router = APIRouter(prefix="/api/v1/credentials", tags=["Credentials"])


def get_cipher(request: Request) -> VaultCipher:
    cipher = request.app.state.vault_cipher
    if cipher is None:
        raise HTTPException(status_code=503, detail="Vault encryption is unavailable")
    return cipher


Cipher = Annotated[VaultCipher, Depends(get_cipher)]


@router.post("", status_code=201)
def create(
    data: CredentialCreate, db: Database, user: CurrentUser, cipher: Cipher
) -> CredentialView:
    """Encrypt and save a credential for the signed-in account."""
    return credentials.create_credential(db, cipher, user.id, data)


@router.get("")
def listing(
    db: Database,
    user: CurrentUser,
    cipher: Cipher,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=2**63 - 1),
) -> list[CredentialView]:
    """Return a page of personal credential metadata, newest first."""
    return credentials.list_credentials(db, cipher, user.id, limit, offset)


@router.get("/{record_id}")
def detail(record_id: UUID, db: Database, user: CurrentUser, cipher: Cipher) -> CredentialView:
    """Read one personal credential's metadata without decrypting its password."""
    record = credentials.get_credential(db, cipher, user.id, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Credential not found")
    return record

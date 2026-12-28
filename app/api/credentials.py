from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.database import Database
from app.schemas import (
    CredentialCreate,
    CredentialSearch,
    CredentialUpdate,
    CredentialView,
    PasswordReveal,
)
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


@router.post("/search")
def search(
    filters: CredentialSearch, db: Database, user: CurrentUser, cipher: Cipher
) -> list[CredentialView]:
    """Match personal metadata and optionally restrict results to an exact category."""
    return credentials.search_credentials(db, cipher, user.id, filters)


@router.get("/categories")
def categories(db: Database, user: CurrentUser, cipher: Cipher) -> list[str]:
    """List the signed-in user's distinct category names."""
    return credentials.list_categories(db, cipher, user.id)


@router.get("/{record_id}")
def detail(record_id: UUID, db: Database, user: CurrentUser, cipher: Cipher) -> CredentialView:
    """Read one personal credential's metadata without decrypting its password."""
    record = credentials.get_credential(db, cipher, user.id, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Credential not found")
    return record


@router.post("/{record_id}/reveal")
def reveal(record_id: UUID, db: Database, user: CurrentUser, cipher: Cipher) -> PasswordReveal:
    """Reveal the saved password for this credential only."""
    password = credentials.reveal_password(db, cipher, user.id, record_id)
    if password is None:
        raise HTTPException(status_code=404, detail="Credential not found")
    return PasswordReveal(password=password)


@router.patch("/{record_id}")
def edit(
    record_id: UUID, changes: CredentialUpdate, db: Database, user: CurrentUser, cipher: Cipher
) -> CredentialView:
    """Update only the supplied fields. Use null to clear the URL or category."""
    record = credentials.update_credential(db, cipher, user.id, record_id, changes)
    if record is None:
        raise HTTPException(status_code=404, detail="Credential not found")
    return record


@router.delete("/{record_id}", status_code=204)
def remove(record_id: UUID, db: Database, user: CurrentUser) -> Response:
    """Delete the signed-in owner's credential without decrypting it."""
    if not credentials.delete_credential(db, user.id, record_id):
        raise HTTPException(status_code=404, detail="Credential not found")
    return Response(status_code=204)

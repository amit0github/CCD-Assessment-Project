from typing import Annotated

from fastapi import Depends, HTTPException, Request

from app.security.encryption import VaultCipher


def get_cipher(request: Request) -> VaultCipher:
    cipher = request.app.state.vault_cipher
    if cipher is None:
        raise HTTPException(status_code=503, detail="Vault encryption is unavailable")
    return cipher


Cipher = Annotated[VaultCipher, Depends(get_cipher)]

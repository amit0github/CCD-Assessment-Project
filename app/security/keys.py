"""Load a vault key without accepting key material in configuration or logs."""

import os
import stat
from pathlib import Path

from app.security.encryption import VaultCipher

REPOSITORY = Path(__file__).resolve().parents[2]


class KeyConfigurationError(RuntimeError):
    """A required key is missing or its storage is unsafe."""


def _check_file(info: os.stat_result, service_uid: int | None) -> None:
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise KeyConfigurationError("The vault key must be a regular file without hard links")
    if service_uid is None:
        return
    if info.st_uid != service_uid or stat.S_IMODE(info.st_mode) not in (0o400, 0o600):
        raise KeyConfigurationError("The key must be owned by the service with mode 0400 or 0600")


def load_cipher(*, production: bool) -> VaultCipher | None:
    configured = os.getenv("CLOUDVAULT_KEY_PATH")
    if not configured:
        if production:
            raise KeyConfigurationError("CLOUDVAULT_KEY_PATH is required in production")
        return None

    path = Path(configured)
    if not path.is_absolute():
        raise KeyConfigurationError("The vault key path must be absolute")
    if production and os.name != "posix":
        raise KeyConfigurationError("Production key loading requires POSIX permissions")

    try:
        if path.is_symlink() or path.resolve(strict=True).is_relative_to(REPOSITORY):
            raise KeyConfigurationError("Use a regular key file outside the repository")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        if os.name == "posix":
            flags |= os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path, flags), "rb") as source:
            service_uid = os.geteuid() if os.name == "posix" else None
            _check_file(os.fstat(source.fileno()), service_uid)
            key = source.read(33)
    except (OSError, ValueError):
        raise KeyConfigurationError("Unable to read the vault key file") from None

    if len(key) != 32:
        raise KeyConfigurationError("The vault key must contain exactly 32 raw bytes")
    return VaultCipher(key)

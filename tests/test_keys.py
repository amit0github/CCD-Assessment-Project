import os
import stat
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app import main
from app.security import keys
from app.security.encryption import InvalidEnvelope, VaultField
from app.security.keys import KeyConfigurationError, load_cipher


@pytest.mark.anyio
async def test_missing_production_key_prevents_startup(monkeypatch, anyio_backend):
    monkeypatch.setattr(main, "environment", "production")
    monkeypatch.delenv("CLOUDVAULT_KEY_PATH", raising=False)
    with pytest.raises(KeyConfigurationError, match="required in production"):
        async with main.app.router.lifespan_context(main.app):
            pytest.fail("Application started without a production key")


@pytest.mark.parametrize("size", [0, 16, 31, 33, 64])
def test_invalid_key_file_lengths_fail(tmp_path, monkeypatch, size):
    path = tmp_path / "vault.key"
    path.write_bytes(os.urandom(size))
    path.chmod(0o600)
    monkeypatch.setenv("CLOUDVAULT_KEY_PATH", str(path))
    with pytest.raises(KeyConfigurationError, match="32 raw bytes"):
        load_cipher(production=False)


def test_missing_file_is_never_created(tmp_path, monkeypatch):
    path = tmp_path / "missing.key"
    monkeypatch.setenv("CLOUDVAULT_KEY_PATH", str(path))
    with pytest.raises(KeyConfigurationError, match="Unable to read"):
        load_cipher(production=False)
    assert not path.exists()


def test_hard_linked_key_is_rejected():
    info = SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_nlink=2, st_uid=1000)
    with pytest.raises(KeyConfigurationError, match="hard links"):
        keys._check_file(info, service_uid=1000)


def test_relative_paths_and_repository_files_are_rejected(monkeypatch):
    for path in ("vault.key", str(keys.REPOSITORY / "pyproject.toml")):
        monkeypatch.setenv("CLOUDVAULT_KEY_PATH", path)
        with pytest.raises(KeyConfigurationError):
            load_cipher(production=False)


@pytest.mark.parametrize("mode,uid", [(0o644, 1000), (0o660, 1000), (0o600, 1001)])
def test_insecure_permissions_or_owner_fail(mode, uid):
    info = SimpleNamespace(st_mode=stat.S_IFREG | mode, st_nlink=1, st_uid=uid)
    with pytest.raises(KeyConfigurationError, match="owned by the service"):
        keys._check_file(info, service_uid=1000)


@pytest.mark.parametrize("mode", [0o400, 0o600])
def test_private_service_owned_key_permissions_pass(mode):
    info = SimpleNamespace(st_mode=stat.S_IFREG | mode, st_nlink=1, st_uid=1000)
    keys._check_file(info, service_uid=1000)


@pytest.mark.anyio
async def test_startup_loads_configured_key_and_clears_state(tmp_path, monkeypatch, anyio_backend):
    monkeypatch.setenv("CLOUDVAULT_DB_PATH", str(tmp_path / "vault.sqlite3"))
    monkeypatch.setenv("CLOUDVAULT_DOCUMENT_DIR", str(tmp_path / "objects"))
    path = tmp_path / "vault.key"
    path.write_bytes(AESGCM.generate_key(bit_length=256))
    path.chmod(0o600)
    monkeypatch.setenv("CLOUDVAULT_KEY_PATH", str(path))
    async with main.app.router.lifespan_context(main.app):
        assert main.app.state.vault_cipher is not None
    assert not hasattr(main.app.state, "vault_cipher")


def test_key_recovery_with_disposable_files(tmp_path, monkeypatch):
    original = tmp_path / "original.key"
    recovery = tmp_path / "recovery.key"
    original.write_bytes(AESGCM.generate_key(bit_length=256))
    original.chmod(0o600)
    recovery.write_bytes(original.read_bytes())
    recovery.chmod(0o600)
    monkeypatch.setenv("CLOUDVAULT_KEY_PATH", str(original))
    identity = {"owner_id": uuid4(), "record_id": uuid4(), "field": VaultField.DOCUMENT_CONTENT}
    envelope = load_cipher(production=False).encrypt(b"sample document", **identity)
    original.write_bytes(AESGCM.generate_key(bit_length=256))
    with pytest.raises(InvalidEnvelope):
        load_cipher(production=False).decrypt(envelope, **identity)
    monkeypatch.setenv("CLOUDVAULT_KEY_PATH", str(recovery))
    assert load_cipher(production=False).decrypt(envelope, **identity) == b"sample document"

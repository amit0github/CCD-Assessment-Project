# Vault key management

CloudVault uses one application key for this educational prototype. The service can decrypt every vault. A stolen key and a copy of the data would expose every vault. Use fictional records and keep the key separate from the database, the source tree and the release package.

## Configuration and startup

Set `CLOUDVAULT_KEY_PATH` to an absolute path outside the repository. The file must contain exactly 32 raw random bytes. Configure only the path. Avoid putting key material in environment variables, shell arguments, logs or screenshots.

- Production requires a POSIX host and a service-owned regular file with mode `0400` or `0600`. Use a private directory with mode `0700`. The loader rejects symlinks, hard links, repository paths and invalid lengths. Startup fails if the key is missing or unsafe.
- Local health checks and documentation work with no key configured. In that case the application has no cipher. Tests generate disposable keys. For local Windows experiments, restrict the key directory with NTFS permissions. The loader does not verify Windows ACLs, so reserve this mode for fictional fixtures.
- The application never creates or replaces a key automatically. A valid but unrelated 32-byte file passes the startup format check. Existing envelopes will fail authentication with the wrong key.

## First setup on Linux

For a new, empty installation only, run the following as the dedicated service account in its private directory. Set the environment path for the service separately. The example assumes the administrator has already prepared the directory and assigned ownership to the service account.

```bash
export CLOUDVAULT_KEY_PATH=/etc/cloudvault/vault.key
umask 077
python -c 'import os, secrets; f = open(os.environ["CLOUDVAULT_KEY_PATH"], "xb"); f.write(secrets.token_bytes(32)); f.close()'
chmod 400 "$CLOUDVAULT_KEY_PATH"
```

Exclusive creation prevents overwriting an existing key. If the database or S3 already contains encrypted records, recover the matching key before opening the service for use.

## Backup and recovery

1. Store an encrypted recovery copy in a separate, access-controlled location. Record the backup date and the corresponding data backup identifier without recording the key. Keep only authorised recovery personnel able to decrypt the backup.
2. Rehearse recovery using a disposable database and fictional records. Stop writes and restore the matching database, objects and key in an isolated environment. Restore the file directly into the private directory, verify service ownership and reapply mode `0400`.
3. Start the service and verify a known fixture by decrypting it and checking its expected value without printing it. Check both credential fields and a document when document storage is available. A health response alone cannot prove that the key matches the data.
4. If authentication fails, stop writes and investigate the backup pairing. Preserve the original data and key. Generating another key cannot recover existing records.
5. For a suspected compromise, isolate the service and assess exposure. This version has no automatic rotation. A planned rotation requires authenticated decryption with the old key, re-encryption under a fresh key, verification and a recoverable transition for every affected record and object.

The local recovery test verifies that a separately copied disposable key restores access to a synthetic payload after the original is replaced. It does not exercise a real backup service or an AWS recovery.

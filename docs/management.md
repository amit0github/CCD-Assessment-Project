# Document recovery

Use this procedure with the server stopped. It operates on all pending rows in the configured SQLite database. It can complete deletions and remove pending rows for confirmed missing objects. Use the same database, storage profile and key as the application.

1. Stop Uvicorn and any other writers. Verify `CLOUDVAULT_ENV`, `CLOUDVAULT_DB_PATH` and `CLOUDVAULT_KEY_PATH`. For local storage, check `CLOUDVAULT_DOCUMENT_DIR`. For production, verify `CLOUDVAULT_S3_BUCKET`, `AWS_REGION` and the [instance role](s3.md). Back up the database and encrypted objects together and keep the recovery key separate.
2. From the repository root, inspect the pending operations. The default command reports actions without changing records or objects.

   ```powershell
   .\.venv\Scripts\python.exe -m app.reconcile_documents
   ```

3. Review the proposed actions. If the storage location or key is wrong, stop and correct the configuration first. If the actions are expected, run the command with `--apply`.

   ```powershell
   .\.venv\Scripts\python.exe -m app.reconcile_documents --apply
   ```

4. Repeat the dry run. A clean pass reports zero pending documents. Restart only after reviewing unresolved cases. Verify a known fictional download and confirm deleted IDs are absent. Keep the command output private because it contains document IDs.

| State | Recovery behaviour |
|---|---|
| Pending upload with a complete object | Authenticate the metadata and content, check length and available digest, then publish the original record. |
| Pending upload with no object | Remove the pending row after authenticating the metadata. The user can upload the original file again. |
| S3 read returns 403 | Preserve the row and report an unresolved operation. Verify the object and role permissions with an authorised administrator. Retry a keyed upload with the original content. |
| Pending upload with damaged data or a wrong key | Leave the record hidden. Check the key and backup pairing, restore a matching object if available, then rerun the dry run. |
| Pending deletion | Remove the object if present, then remove the pending row. Repeating this step is safe after an interrupted removal. |

The command reports unresolved operations with a nonzero exit status. It leaves ready records alone. It only reconciles tracked pending operations, so it does not inspect untracked files. For ordinary online retries, see the [document API](api.md).

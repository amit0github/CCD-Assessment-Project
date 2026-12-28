# CloudVault

CloudVault is an educational web application for managing personal credentials and documents. The browser client supports account access, credential management and private document uploads, downloads and deletion. FastAPI serves the client and REST API, with SQLite for account and vault records. Use fictional data throughout development.

## Run locally

Use Python 3.12 and run the commands from the repository root. On Windows, check that `python --version` reports Python 3.12. If the Windows Store shortcut opens, use the full path to a working Python 3.12 executable for the first command.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On Linux or macOS, use `python3.12` to create the environment and `.venv/bin/python` for the remaining commands.

Open [the local client](http://127.0.0.1:8000/). The page requests [GET /health](http://127.0.0.1:8000/health) and displays **API online** and **HTTP 200** for a successful response. Select **Check again** to repeat the request. The [interactive API documentation](http://127.0.0.1:8000/docs) and [OpenAPI schema](http://127.0.0.1:8000/openapi.json) are available locally. Stop the server with Ctrl+C.

The health response is `{"status":"ok"}`. It confirms that the service responded. Initialise the database before using the account API.

## Configuration

The application reads `CLOUDVAULT_ENV` from the process environment. The default is `local`. Setting it to `production` disables the documentation routes and their navigation link. The [configuration example](.env.example) lists the supported setting. In PowerShell, set it with `$env:CLOUDVAULT_ENV = "local"` before starting the server.

Production requires `CLOUDVAULT_KEY_PATH` to point to a service-owned 32-byte key file outside the repository on a POSIX host. Local health checks and tests require no configured key. See [vault key management](docs/key-management.md) before creating or restoring a key.

Set `CLOUDVAULT_ORIGIN` in production to the exact public HTTPS origin, including any non-default port and omitting the trailing slash. Local development defaults to the current loopback origin. Use the same hostname and port throughout an account flow.

Production requires `CLOUDVAULT_S3_BUCKET` and `AWS_REGION`. The service uses the EC2 instance role through boto3 and fails startup when either setting is missing or malformed. See the [private S3 checklist and permissions](docs/s3.md). Local tests use Botocore Stubber with fictional credentials.

## Initialise the database

Run the migration from the repository root after installing the dependencies. The status page runs independently of the database.

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic check
```

The default file is `data/cloudvault.sqlite3`. Set `CLOUDVAULT_DB_PATH` to override it. Relative paths resolve from the repository root. The migration creates the parent directory if needed. The initial revision is `0001`. Alembic tracks the version, so repeating the upgrade preserves existing records.

**Rollback removes the application tables and their data.** Use `python -m alembic downgrade base` only with a disposable database when testing this initial revision. The automated tests use isolated temporary files.

## Use the browser client

Configure `CLOUDVAULT_KEY_PATH` before starting the server to load encrypted vault lists. See [vault key management](docs/key-management.md). The account screens work without a key. In that configuration the vault shows a service unavailable message.

1. Open [registration](http://127.0.0.1:8000/register) and enter a fictional email and a test password of 12 to 128 characters. Registration gives the same confirmation for new and existing addresses.
2. Use [Sign in](http://127.0.0.1:8000/login) to open the vault. Select **Add credential** and enter a title, username and password. The website and category are optional. The generator supports 8–72 characters and selectable character groups. Strength feedback is an estimate for passwords up to 72 characters.
3. Search by title, username, website or category. Select a category to narrow the results, then select **Search**. Use **Clear** to return to the full list. Saving or deleting a record also resets the filters.
4. Select **Reveal** to view a password and enable **Copy**. The password hides after 30 seconds, on navigation or when the tab becomes hidden. Clear the system clipboard separately after copying.
5. Use **Edit** and leave the password blank to retain it. **Delete** requires confirmation.
6. Open **Documents** and choose a JPEG, PNG or PDF up to 5 MiB. Check the type and size, then select **Upload**. If the connection fails, retry with the same selection. For an invalid file, choose a different file.
7. Select **Download** to save a local copy. Select **Delete** and confirm to remove the vault copy. The browser saves downloads outside the vault.
8. Select **Sign out** to end the current session. After expiry, opening a vault page prompts you to sign in again.

## Try the account API locally

After running the migrations, open [Swagger UI](http://127.0.0.1:8000/docs) and expand **Accounts**. Use **Try it out** with a fictional email and a password of 12–128 characters. Register and then log in with the same JSON fields, `email` and `password`.

1. Execute `GET /api/v1/auth/csrf` and copy the returned `csrf_token` into the `X-CSRF-Token` field for each POST. The browser sends the corresponding HttpOnly cookie automatically.
2. After login, fetch a fresh token before logout. Login rotates the session and invalidates the pre-login token. After logout, fetch another token before registering or logging in again.
3. For a non-browser client, retain the cookie jar and send the exact `Origin` on every POST. Keep token values out of URLs, logs and evidence.

| Route under `/api/v1/auth` | Expected result |
|---|---|
| `GET /csrf` | 200 with a token bound to the current browser cookie. |
| `POST /register` | 202 for a valid request, including duplicate addresses. An existing account keeps its password. |
| `POST /login` | 200 with the account ID and email and a new session cookie. Unknown addresses and incorrect passwords both return 401. |
| `GET /me` | 200 with the active account or 401 without a valid session. |
| `POST /logout` | 204 with an empty body. The current session is revoked and the cookie cleared. |

Repeat `GET /me` after logout to verify the 401 response. Sessions expire after 15 minutes of inactivity or eight hours from login. A missing or invalid CSRF token or an untrusted origin returns 403. After five failed logins from the same client IP within 60 seconds, the next attempt returns 429 with a `Retry-After` header.

## Try encrypted credentials

Set `CLOUDVAULT_KEY_PATH` before starting the server to create or read credentials. Use an existing private 32-byte file outside the repository. See [key management](docs/key-management.md) and the [credential API examples](docs/api.md). The local account API can run without a key, but the credential endpoints return 503 until a key is configured.

The [API guide](docs/api.md) also covers private search, category filtering, password generation and local strength analysis. Use a fresh CSRF token after login for each protected operation. The password tools work independently of vault storage.

## Try document uploads and downloads

Use a fictional JPEG, PNG or PDF up to 5 MiB with the [document API](docs/api.md). The upload requires a signed-in session, a fresh CSRF token and the same vault key used for credentials. The local adapter writes encrypted objects under `data/documents` by default. Set `CLOUDVAULT_DOCUMENT_DIR` to choose a private directory outside the web root. Keep local data and the recovery key separate.

Use the returned document ID to download or delete the file. Supply a fresh UUIDv4 in `Idempotency-Key` for each new upload and reuse it only when retrying that upload. See the [offline recovery procedure](docs/management.md) for interrupted operations.

## Verify CloudVault locally

```powershell
.\.venv\Scripts\python.exe -m pytest -q -W error
.\.venv\Scripts\python.exe -m ruff check app tests migrations
.\.venv\Scripts\python.exe -m ruff format --check app tests migrations
.\.venv\Scripts\python.exe -m pip check
```

The development lock includes runtime and testing dependencies. To regenerate it after an intentional dependency change, run the uv command recorded at the top of [requirements.lock](requirements.lock) and repeat the checks in a clean environment.

### Browser verification

Install Node.js 24 and use the Python environment from the local setup. Run these commands from the repository root. The browser tool has its own lockfile under [tests/browser](tests/browser).

```powershell
Push-Location tests/browser
npm.cmd ci --ignore-scripts
npx.cmd --no-install playwright install --only-shell chromium
Pop-Location
.\.venv\Scripts\python.exe tests/browser/run.py
```

On Linux or macOS use `npm` and `npx` without the `.cmd` suffix and run `.venv/bin/python tests/browser/run.py`. On a clean Linux runner add `--with-deps` to the browser installation command. The test starts its own loopback server, creates a temporary database, key and sample files, and removes them after the run. It needs no AWS credentials or running CloudVault instance.

The [verification workflow](.github/workflows/verify.yml) runs Python checks and the Chromium journey on pushes and pull requests targeting `main`. The [local evidence](docs/evidence/index.md#checkpoint-15--local-end-to-end-verification) records the test results and dependency review.

## Project documentation

- [Requirements and assessment mapping](docs/requirements.md)
- [Architecture decisions and provider comparison](docs/architecture.md)
- [Use-case diagram](docs/diagrams/use-cases.png)
- [Database relationship diagram](docs/diagrams/vault-schema.png)
- [Encryption sequence](docs/diagrams/encryption.png) and [key management](docs/key-management.md)
- [Account and session sequence](docs/diagrams/authentication.png)
- [Private S3 data flow](docs/diagrams/s3-flow.png) and [storage permissions](docs/s3.md)
- [Report evidence and local test results](docs/evidence/index.md)

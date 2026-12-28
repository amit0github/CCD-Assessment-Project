# CloudVault

CloudVault is an educational web application for managing personal credentials and documents. The first checkpoint implements the service status page, its FastAPI endpoint and local API documentation. Use fictional data throughout development.

## Run locally

Use Python 3.12 and run the commands from the repository root. On Windows, check that `python --version` reports Python 3.12. If the Windows Store shortcut opens, use the full path to a working Python 3.12 executable for the first command.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On Linux or macOS, use `python3.12` to create the environment and `.venv/bin/python` for the remaining commands.

Open [the local client](http://127.0.0.1:8000/). The page requests [GET /health](http://127.0.0.1:8000/health) and displays **API online** and **HTTP 200** for a successful response. Select **Check again** to repeat the request. The [interactive API documentation](http://127.0.0.1:8000/docs) and [OpenAPI schema](http://127.0.0.1:8000/openapi.json) are available locally. Stop the server with Ctrl+C.

The health response is `{"status":"ok"}`. It confirms that the service responded. The planned database and S3 integrations have their own future verification steps.

## Configuration

The application reads `CLOUDVAULT_ENV` from the process environment. The default is `local`. Setting it to `production` disables the documentation routes and their navigation link. The [configuration example](.env.example) lists the supported setting. In PowerShell, set it with `$env:CLOUDVAULT_ENV = "local"` before starting the server. No credentials are required for this checkpoint.

## Verify the foundation

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m ruff format --check app tests
.\.venv\Scripts\python.exe -m pip check
```

The development lock includes runtime and testing dependencies. To regenerate it after an intentional dependency change, run the uv command recorded at the top of [requirements.lock](requirements.lock) and repeat the checks in a clean environment.

## Project documentation

- [Requirements and assessment mapping](docs/requirements.md)
- [Architecture decisions and provider comparison](docs/architecture.md)
- [Use-case diagram](docs/diagrams/use-cases.png)
- [Report evidence and local test results](docs/evidence/index.md)

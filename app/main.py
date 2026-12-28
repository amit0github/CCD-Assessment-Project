import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi_offline import FastAPIOffline
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import router as auth_router
from app.api.credentials import router as credentials_router
from app.api.documents import router as documents_router
from app.api.password_tools import router as password_router
from app.database import make_engine
from app.security.csrf import configured_origin, protect_mutations
from app.security.encryption import InvalidEnvelope
from app.security.keys import load_cipher
from app.security.login_limits import LoginLimiter
from app.services.credentials import SearchLimitExceeded
from app.services.documents import UploadConflict
from app.storage import configured_storage

APP_DIR = Path(__file__).resolve().parent
environment = os.getenv("CLOUDVAULT_ENV", "local")
if environment not in {"local", "production"}:
    raise ValueError("CLOUDVAULT_ENV must be local or production")


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.production = environment == "production"
    application.state.vault_cipher = load_cipher(production=application.state.production)
    application.state.origin = configured_origin(application.state.production)
    application.state.login_limiter = LoginLimiter()
    with configured_storage(application.state.production) as store:
        application.state.document_store = store
        application.state.engine = make_engine()
        try:
            yield
        finally:
            application.state.engine.dispose()
            del application.state.engine
            del application.state.document_store
            del application.state.vault_cipher


docs_url = "/docs" if environment == "local" else None
if docs_url:
    app = FastAPIOffline(
        docs_url=docs_url,
        redoc_url=None,
        title="CloudVault API",
        version="0.1.0",
        lifespan=lifespan,
    )
else:
    app = FastAPI(
        title="CloudVault API",
        version="0.1.0",
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
app.include_router(auth_router, dependencies=[Depends(protect_mutations)])
app.include_router(credentials_router, dependencies=[Depends(protect_mutations)])
app.include_router(documents_router, dependencies=[Depends(protect_mutations)])
app.include_router(password_router, dependencies=[Depends(protect_mutations)])
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
templates = Jinja2Templates(directory=APP_DIR / "templates")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    headers = response.headers
    headers["X-Content-Type-Options"] = "nosniff"
    headers["X-Frame-Options"] = "DENY"
    headers["Referrer-Policy"] = "same-origin"
    headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/api/") or request.url.path in {
        "/login",
        "/register",
        "/vault",
    }:
        headers["Cache-Control"] = "no-store"
    if request.app.state.production:
        headers["Strict-Transport-Security"] = "max-age=31536000"
    policy = "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    if request.url.path == docs_url:
        # Swagger UI uses inline bootstrap code and styles in the local profile.
        policy += "; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:"
    headers["Content-Security-Policy"] = policy
    return response


@app.exception_handler(SearchLimitExceeded)
async def search_limit(request: Request, exc: SearchLimitExceeded) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": "Vault exceeds the search limit"})


@app.exception_handler(UploadConflict)
async def upload_conflict(request: Request, exc: UploadConflict) -> JSONResponse:
    return JSONResponse(
        status_code=409, content={"detail": "Upload key conflicts with an existing document"}
    )


@app.exception_handler(SQLAlchemyError)
async def database_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "Database unavailable"})


@app.exception_handler(InvalidEnvelope)
async def invalid_vault_data(request: Request, exc: InvalidEnvelope) -> JSONResponse:
    return JSONResponse(status_code=500, content={"detail": "Vault data could not be read"})


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Validation details can contain the original password or other private input.
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.get("/health", summary="Check service availability")
def health() -> dict[str, str]:
    """Confirm the API can respond without disclosing host or configuration details."""
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"docs_url": docs_url},
    )


@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
@app.get("/register", response_class=HTMLResponse, include_in_schema=False)
def account_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="account.html",
        context={"register": request.url.path == "/register"},
    )


@app.get("/vault", response_class=HTMLResponse, include_in_schema=False)
def vault_page(
    request: Request, section: Literal["credentials", "documents"] = "credentials"
) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request, name="vault.html", context={"section": section}
    )

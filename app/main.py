import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi_offline import FastAPIOffline

from app.security.keys import load_cipher

APP_DIR = Path(__file__).resolve().parent
environment = os.getenv("CLOUDVAULT_ENV", "local")
if environment not in {"local", "production"}:
    raise ValueError("CLOUDVAULT_ENV must be local or production")


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.vault_cipher = load_cipher(production=environment == "production")
    try:
        yield
    finally:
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
    app = FastAPI(title="CloudVault API", version="0.1.0", openapi_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
templates = Jinja2Templates(directory=APP_DIR / "templates")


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

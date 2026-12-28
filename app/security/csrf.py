"""Same-origin request checks and CSRF tokens bound to a private browser cookie."""

import hmac
import os
from secrets import token_urlsafe
from urllib.parse import urlsplit

from fastapi import Header, HTTPException, Request, Response

from app.security.sessions import COOKIE_NAME

PRELOGIN_COOKIE = "cloudvault_prelogin"
CSRF_HEADER = "X-CSRF-Token"


def configured_origin(production: bool) -> str | None:
    origin = os.getenv("CLOUDVAULT_ORIGIN")
    if not origin and not production:
        return None
    parsed = urlsplit(origin or "")
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.scheme not in {"http", "https"}
        or (production and parsed.scheme != "https")
        or origin != f"{parsed.scheme}://{parsed.netloc}"
    ):
        raise ValueError("CLOUDVAULT_ORIGIN must be an exact origin with HTTPS in production")
    return origin


def _check_origin(request: Request) -> None:
    expected = request.app.state.origin
    if expected is None and request.url.hostname in {"localhost", "127.0.0.1", "::1"}:
        expected = f"{request.url.scheme}://{request.url.netloc}"
    origin = request.headers.get("origin")
    if origin is None and (referer := request.headers.get("referer")):
        try:
            parsed = urlsplit(referer)
            origin = f"{parsed.scheme}://{parsed.netloc}"
        except ValueError:
            origin = None
    if not expected or origin != expected or request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(status_code=403, detail="Untrusted request origin")


def _token(cookie: str) -> str:
    # The browser receives a proof derived from the cookie, never the HttpOnly value.
    return hmac.digest(cookie.encode(), b"cloudvault.csrf.v1", "sha256").hex()


def issue_token(request: Request, response: Response) -> dict[str, str]:
    """Return a token for X-CSRF-Token. Request a fresh token after login or logout."""
    if (
        "origin" in request.headers
        or "referer" in request.headers
        or request.headers.get("sec-fetch-site") == "cross-site"
    ):
        _check_origin(request)
    cookie = request.cookies.get(COOKIE_NAME) or request.cookies.get(PRELOGIN_COOKIE)
    if not cookie:
        cookie = token_urlsafe(32)
        response.set_cookie(
            PRELOGIN_COOKIE,
            cookie,
            max_age=600,
            httponly=True,
            secure=request.app.state.production or request.url.scheme == "https",
            samesite="strict",
        )
    return {"csrf_token": _token(cookie)}


def protect_mutations(
    request: Request,
    csrf_token: str = Header(
        default="",
        alias=CSRF_HEADER,
        description="Required for writes. Obtain from GET /api/v1/auth/csrf.",
    ),
) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    _check_origin(request)
    cookie = request.cookies.get(COOKIE_NAME) or request.cookies.get(PRELOGIN_COOKIE)
    if not cookie or not hmac.compare_digest(csrf_token.encode(), _token(cookie).encode()):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

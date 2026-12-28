from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from app.database import Database
from app.models import User
from app.security.csrf import PRELOGIN_COOKIE, issue_token
from app.security.passwords import hash_password, verify_password
from app.security.sessions import (
    COOKIE_NAME,
    SESSION_SECONDS,
    CurrentUser,
    SessionCookie,
    revoke_session,
    rotate_session,
)

router = APIRouter(prefix="/api/v1/auth", tags=["Accounts"])
router.get("/csrf")(issue_token)


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=128)


class Registration(Login):
    password: SecretStr = Field(min_length=12, max_length=128)


class Account(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str


@router.post("/register", status_code=202)
def register(data: Registration, db: Database) -> dict[str, str]:
    # A single insert handles concurrent registrations without replacing an existing hash.
    statement = insert(User).values(
        email=data.email.casefold(), password_hash=hash_password(data.password.get_secret_value())
    )
    db.execute(statement.on_conflict_do_nothing(index_elements=[User.email]))
    db.commit()
    return {"message": "Registration request processed"}


@router.post("/login")
def login(
    data: Login, db: Database, request: Request, response: Response, token: SessionCookie = None
) -> Account:
    user = db.scalar(select(User).where(User.email == data.email.casefold()))
    account = Account.model_validate(user) if user else None
    stored_hash = user.password_hash if user else None
    # Release the SQLite read transaction before the expensive password check.
    db.rollback()
    address = request.client.host if request.client else "unknown"
    with request.app.state.login_limiter.attempt(address):
        if not verify_password(data.password.get_secret_value(), stored_hash) or account is None:
            raise HTTPException(status_code=401, detail="Invalid email or password")

    new_token = rotate_session(db, account.id, token)
    response.set_cookie(
        COOKIE_NAME,
        new_token,
        max_age=SESSION_SECONDS,
        httponly=True,
        secure=request.app.state.production or request.url.scheme == "https",
        samesite="strict",
    )
    response.delete_cookie(
        PRELOGIN_COOKIE,
        httponly=True,
        samesite="strict",
        secure=request.app.state.production or request.url.scheme == "https",
    )
    return account


@router.get("/me")
def me(user: CurrentUser) -> Account:
    return Account.model_validate(user)


@router.post("/logout", status_code=204)
def logout(db: Database, request: Request, token: SessionCookie = None) -> Response:
    revoke_session(db, token)
    db.commit()
    response = Response(status_code=204)
    response.delete_cookie(
        COOKIE_NAME,
        httponly=True,
        secure=request.app.state.production or request.url.scheme == "https",
        samesite="strict",
    )
    return response

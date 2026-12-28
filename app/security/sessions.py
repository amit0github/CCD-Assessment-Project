"""Opaque browser sessions with server-side revocation."""

from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, HTTPException
from sqlalchemy import delete, update

from app.database import Database
from app.models import Session, User, now

COOKIE_NAME = "cloudvault_session"
SESSION_SECONDS = 8 * 60 * 60
IDLE_SECONDS = 15 * 60
SessionCookie = Annotated[str | None, Cookie(alias=COOKIE_NAME)]


def _digest(token: str) -> bytes:
    return sha256(token.encode()).digest()


def revoke_session(db: Database, token: str | None) -> None:
    if token:
        db.execute(delete(Session).where(Session.token_digest == _digest(token)))


def rotate_session(db: Database, owner_id: UUID, previous: str | None) -> str:
    token = token_urlsafe(32)
    revoke_session(db, previous)
    timestamp = now()
    db.add(
        Session(
            owner_id=owner_id,
            token_digest=_digest(token),
            created_at=timestamp,
            last_seen_at=timestamp,
            expires_at=timestamp + SESSION_SECONDS,
        )
    )
    db.commit()
    return token


def current_user(db: Database, token: SessionCookie = None) -> User:
    if token:
        timestamp = now()
        owner_id = db.scalar(
            update(Session)
            .where(
                Session.token_digest == _digest(token),
                Session.expires_at > timestamp,
                Session.last_seen_at > timestamp - IDLE_SECONDS,
            )
            .values(last_seen_at=timestamp)
            .returning(Session.owner_id)
        )
        db.commit()
        if owner_id is not None and (user := db.get(User, owner_id)) is not None:
            return user
    raise HTTPException(status_code=401, detail="Authentication required")


CurrentUser = Annotated[User, Depends(current_user)]

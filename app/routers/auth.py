"""Authentication endpoints."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..deps import api_error, get_current_user
from ..models import utcnow
from ..security import create_access_token, hash_password, verify_password
from ..serializers import user_to_dict

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _start_session(db: Session, user: models.User) -> tuple[str, int]:
    """Create the account's only active session and return its access token.

    The session id is stored in ``user_sessions`` and embedded in the JWT as
    the ``sid`` claim.  Replacing the row invalidates every token issued to a
    previous login, so only the most recent login stays usable.
    """
    session_id = secrets.token_urlsafe(32)
    now = utcnow()
    sessions = models.UserSession.__table__
    statement = sqlite_insert(sessions).values(
        user_id=user.id, session_id=session_id, created_at=now
    )
    # One row per account: a later login atomically overwrites the previous
    # session id, so there is no window in which two devices are both valid.
    statement = statement.on_conflict_do_update(
        index_elements=[sessions.c.user_id],
        set_={"session_id": session_id, "created_at": now},
    )
    db.execute(statement)
    user.last_login_at = now
    db.commit()
    token, expires_in = create_access_token(
        user.id,
        {"username": user.username, "sid": session_id},
        password_hash=user.password_hash,
    )
    return token, expires_in


@router.post("/login")
def login(payload: schemas.LoginRequest, db: Session = Depends(get_db)) -> dict:
    # Usernames are matched case-insensitively so the fixed ``Admin`` account
    # can still be reached by typing ``admin`` (or any other casing).
    username = payload.username.strip()
    user = (
        db.query(models.User)
        .filter(func.lower(models.User.username) == username.lower())
        .first()
    )
    if user is None or not verify_password(payload.password, user.password_hash):
        raise api_error(401, "auth.invalid_credentials")
    if not user.is_active:
        raise api_error(403, "auth.account_disabled")

    token, expires_in = _start_session(db, user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": user_to_dict(user),
    }


@router.get("/me")
def me(user: models.User = Depends(get_current_user)) -> dict:
    return user_to_dict(user)


@router.post("/logout")
def logout(
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """End the current session; every copied copy of its token stops working."""
    session = db.get(models.UserSession, user.id)
    if session is not None:
        db.delete(session)
        db.commit()
    return {"ok": True}


@router.post("/change-password")
def change_password(
    payload: schemas.ChangePasswordRequest,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if not verify_password(payload.current_password, user.password_hash):
        raise api_error(400, "auth.wrong_password")
    user.password_hash = hash_password(payload.new_password)
    token, expires_in = _start_session(db, user)
    return {
        "ok": True,
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
    }

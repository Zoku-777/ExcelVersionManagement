"""Authentication endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..deps import api_error, get_current_user
from ..models import utcnow
from ..security import create_access_token, hash_password, verify_password
from ..serializers import user_to_dict

router = APIRouter(prefix="/api/auth", tags=["auth"])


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

    user.last_login_at = utcnow()
    db.commit()

    token, expires_in = create_access_token(
        user.id,
        {"username": user.username},
        password_hash=user.password_hash,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": user_to_dict(user),
    }


@router.get("/me")
def me(user: models.User = Depends(get_current_user)) -> dict:
    return user_to_dict(user)


@router.post("/change-password")
def change_password(
    payload: schemas.ChangePasswordRequest,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if not verify_password(payload.current_password, user.password_hash):
        raise api_error(400, "auth.wrong_password")
    user.password_hash = hash_password(payload.new_password)
    db.commit()
    token, expires_in = create_access_token(
        user.id,
        {"username": user.username},
        password_hash=user.password_hash,
    )
    return {
        "ok": True,
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
    }

"""Dashboard auth (Phase 9): stdlib password hashing (pbkdf2) + an HMAC-signed session cookie.

No bcrypt/passlib/itsdangerous — pbkdf2-HMAC-SHA256 with a random salt is a solid password
hash, and hmac-signed cookies are tamper-proof. get_current_user() gates every dashboard page.
"""

import hashlib
import hmac
import secrets
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User

COOKIE_NAME = "session"
_ITERATIONS = 240_000


class NotAuthenticated(Exception):
    """Raised by get_current_user when there's no valid session; main.py redirects to /login."""


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return f"pbkdf2${_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iters, salt_hex, dk_hex = stored.split("$")
        if scheme != "pbkdf2":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(dk.hex(), dk_hex)
    except (ValueError, AttributeError):
        return False  # malformed/placeholder hash -> never authenticates


def _sign(value: str) -> str:
    sig = hmac.new(settings.session_secret.encode(), value.encode(), hashlib.sha256).hexdigest()
    return f"{value}.{sig}"


def _unsign(token: str) -> str | None:
    value, _, sig = token.rpartition(".")
    expected = hmac.new(settings.session_secret.encode(), value.encode(), hashlib.sha256).hexdigest()
    return value if value and hmac.compare_digest(sig, expected) else None


def set_session(response, user: User) -> None:
    response.set_cookie(COOKIE_NAME, _sign(str(user.id)), httponly=True, samesite="lax", max_age=604800)


def clear_session(response) -> None:
    response.delete_cookie(COOKIE_NAME)


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(COOKIE_NAME)
    uid = _unsign(token) if token else None
    user = None
    if uid:
        try:
            user = db.get(User, UUID(uid))
        except ValueError:
            user = None
    if user is None:
        raise NotAuthenticated()
    return user

# Password hashing, JWT creation and verification, and FastAPI auth dependencies.

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from snopout.config import get_jwt_expire_minutes, get_jwt_secret

ALGORITHM = "HS256"
MAX_PASSWORD_BYTES = 72  # bcrypt cannot use more than this

# auto_error=False so that we raise 401 ourselves, consistently for every failure.
bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class User:
    username: str
    role: str


def hash_password(password: str) -> str:
    data = password.encode()
    if len(data) > MAX_PASSWORD_BYTES:
        raise ValueError("password longer than 72 bytes")
    return bcrypt.hashpw(data, bcrypt.gensalt()).decode()  # the salt is stored inside the hash


def verify_password(password: str, password_hash: str) -> bool:
    data = password.encode()
    if len(data) > MAX_PASSWORD_BYTES:
        return False
    return bcrypt.checkpw(data, password_hash.encode())


# Checked when the username does not exist, so response time does not reveal real usernames.
_DUMMY_HASH = hash_password("not-a-real-password")


def authenticate_user(conn: sqlite3.Connection, username: str, password: str) -> User | None:
    row = conn.execute("SELECT password_hash, role FROM users WHERE username = ?", (username,)).fetchone()
    ok = verify_password(password, row["password_hash"] if row else _DUMMY_HASH)
    return User(username, row["role"]) if row and ok else None


def create_access_token(username: str, role: str, minutes: int | None = None) -> str:
    now = datetime.now(timezone.utc)
    lifetime = timedelta(minutes=get_jwt_expire_minutes() if minutes is None else minutes)
    claims = {"sub": username, "role": role, "iat": now, "exp": now + lifetime}
    return jwt.encode(claims, get_jwt_secret(), algorithm=ALGORITHM)


def decode_token(token: str) -> User:
    # algorithms is fixed here: never trust the algorithm named inside the token itself.
    claims = jwt.decode(token, get_jwt_secret(), algorithms=[ALGORITHM], options={"require": ["exp", "sub"]})
    if claims.get("role") not in ("admin", "viewer"):
        raise jwt.InvalidTokenError("unknown role")
    return User(claims["sub"], claims["role"])


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def get_current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)) -> User:
    if creds is None:
        raise _unauthorized("Not authenticated")
    try:
        return decode_token(creds.credentials)
    except jwt.InvalidTokenError:  # covers bad signature, expired, malformed
        raise _unauthorized("Invalid or expired token") from None


def require_role(*allowed: str):
    # Returns a dependency that lets only the listed roles through.
    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
        return user

    return checker
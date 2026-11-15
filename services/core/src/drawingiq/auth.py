"""Sign-in: password hashing, signed session cookies, a login rate limit, and a user command.

Passwords are kept only as salted scrypt hashes. A session is a signed cookie (HMAC-SHA256 over the
user id, the issue time and a fingerprint of the password hash), HTTP-only and SameSite=Lax; changing
a user's password ends their sessions.

Create or reset a user (the password is read from DIQ_NEW_PASSWORD, or asked for):

    uv run python -m drawingiq.auth set-password someone@example.com

On a fresh install, DIQ_ADMIN_EMAIL and DIQ_ADMIN_PASSWORD create the first user at start-up
when there is none.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets as pysecrets
import sys
import time
from collections import defaultdict, deque
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from drawingiq.ai.secrets import signing_key
from drawingiq.config import get_settings
from drawingiq.models import User

COOKIE = "diq_session"
_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = pysecrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(key).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _alg, n, r, p, salt, key = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(base64.b64decode(key)))
        return hmac.compare_digest(got, base64.b64decode(key))
    except (ValueError, TypeError):
        return False


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _fingerprint(user: User) -> str:
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:16]


def make_token(user: User, now: float | None = None) -> str:
    body = _b64(json.dumps({"u": str(user.id), "t": int(now or time.time()), "p": _fingerprint(user)}).encode())
    sig = _b64(hmac.new(signing_key("session"), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def read_token(s: Session, token: str | None, now: float | None = None) -> User | None:
    """The signed-in user, or None for a missing, forged, expired or outdated token."""
    if not token or "." not in token:
        return None
    body, sig = token.rsplit(".", 1)
    want = _b64(hmac.new(signing_key("session"), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, want):
        return None
    try:
        data = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if (now or time.time()) - data.get("t", 0) > get_settings().session_hours * 3600:
        return None
    import uuid

    try:
        user = s.get(User, uuid.UUID(data.get("u", "")))
    except ValueError:
        return None
    if user is None or data.get("p") != _fingerprint(user):
        return None
    return user


def find_user(s: Session, email: str) -> User | None:
    return s.scalars(select(User).where(func.lower(User.email) == email.strip().lower())).first()


def set_password(s: Session, email: str, password: str) -> User:
    if len(password) < 8:
        raise ValueError("use at least 8 characters")
    user = find_user(s, email)
    if user is None:
        user = User(email=email.strip().lower(), password_hash=hash_password(password))
        s.add(user)
    else:
        user.password_hash = hash_password(password)
    s.commit()
    return user


def seed_from_env(s: Session) -> None:
    """First start-up: create the user named by DIQ_ADMIN_EMAIL / DIQ_ADMIN_PASSWORD if there are no users."""
    email, password = os.environ.get("DIQ_ADMIN_EMAIL"), os.environ.get("DIQ_ADMIN_PASSWORD")
    if email and password and s.scalar(select(func.count()).select_from(User)) == 0:
        set_password(s, email, password)


def touch_login(s: Session, user: User) -> None:
    user.last_login_at = datetime.now(UTC)
    s.commit()


# ---------------------------------------------------------------- rate limit

class LoginLimiter:
    """At most `limit` failed sign-ins per key (address) in `window` seconds."""

    def __init__(self, limit: int = 5, window: float = 60.0):
        self.limit, self.window = limit, window
        self.fails: dict[str, deque[float]] = defaultdict(deque)

    def blocked(self, key: str, now: float | None = None) -> float:
        """Seconds to wait, or 0."""
        now = now or time.time()
        q = self.fails[key]
        while q and now - q[0] > self.window:
            q.popleft()
        return 0.0 if len(q) < self.limit else self.window - (now - q[0])

    def fail(self, key: str, now: float | None = None) -> None:
        self.fails[key].append(now or time.time())

    def clear(self, key: str) -> None:
        self.fails.pop(key, None)


limiter = LoginLimiter()
all_limiter = LoginLimiter(limit=30, window=60.0)     # every address together: a cap behind a proxy


def client_address(request) -> str:
    """The visitor's address. Behind the Vercel proxy and the tunnel every request arrives from the
    tunnel, so the first X-Forwarded-For entry (set by the proxy) is the visitor; the overall cap in
    all_limiter still holds if that header is made up."""
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def main(argv: list[str]) -> None:
    if len(argv) != 2 or argv[0] != "set-password":
        sys.exit("usage: python -m drawingiq.auth set-password EMAIL   (password from DIQ_NEW_PASSWORD or prompt)")
    import getpass

    from drawingiq.db import SessionLocal

    password = os.environ.get("DIQ_NEW_PASSWORD") or getpass.getpass("New password: ")
    with SessionLocal() as s:
        user = set_password(s, argv[1], password)
        print(f"password set for {user.email}")


if __name__ == "__main__":
    main(sys.argv[1:])

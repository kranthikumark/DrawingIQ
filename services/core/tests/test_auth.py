"""Sign-in: password hashes, signed sessions, the API lock, the rate limit."""

import time

import pytest

from drawingiq import auth
from drawingiq.config import get_settings

EMAIL, PASSWORD = "engineer@example.com", "a-test-password-1"


@pytest.fixture
def locked(client, monkeypatch):
    """The API with sign-in switched on, and one user."""
    from drawingiq.db import SessionLocal

    monkeypatch.setattr(get_settings(), "auth_required", True)
    with SessionLocal() as s:
        auth.set_password(s, EMAIL, PASSWORD)
    auth.limiter.fails.clear()
    auth.all_limiter.fails.clear()
    client.cookies.clear()
    yield client
    client.cookies.clear()


def test_passwords_are_salted_hashes():
    h1, h2 = auth.hash_password("secret-pass"), auth.hash_password("secret-pass")
    assert h1 != h2 and "secret" not in h1 and h1.startswith("scrypt$")
    assert auth.verify_password("secret-pass", h1) and not auth.verify_password("other-pass", h1)
    assert not auth.verify_password("x", "not-a-hash")


def test_short_passwords_are_refused(client):
    from drawingiq.db import SessionLocal

    with SessionLocal() as s, pytest.raises(ValueError, match="8 characters"):
        auth.set_password(s, "short@example.com", "1234567")


def test_tokens_expire_and_cannot_be_forged_or_outlive_a_password_change(client):
    from drawingiq.db import SessionLocal

    with SessionLocal() as s:
        user = auth.set_password(s, "token@example.com", "first-password")
        token = auth.make_token(user)
        assert auth.read_token(s, token).email == "token@example.com"
        body, sig = token.rsplit(".", 1)
        assert auth.read_token(s, body + "." + sig[:-2] + "AA") is None             # forged signature
        old = auth.make_token(user, now=time.time() - (get_settings().session_hours * 3600 + 5))
        assert auth.read_token(s, old) is None                                       # expired
        auth.set_password(s, "token@example.com", "second-password")
        assert auth.read_token(s, token) is None                                     # password changed


def test_the_api_needs_a_session_and_sign_in_opens_it(locked):
    assert locked.get("/health").status_code == 200
    assert locked.get("/projects").status_code == 401
    assert locked.get("/auth/me").status_code == 401
    r = locked.post("/auth/login", json={"email": "Engineer@Example.com", "password": PASSWORD})
    assert r.status_code == 200 and r.json() == {"email": EMAIL}
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert locked.get("/projects").status_code == 200
    assert locked.get("/auth/me").json()["email"] == EMAIL
    locked.post("/auth/logout")
    locked.cookies.clear()
    assert locked.get("/projects").status_code == 401


def test_wrong_password_and_rate_limit(locked):
    for _ in range(5):
        r = locked.post("/auth/login", json={"email": EMAIL, "password": "wrong-password"})
        assert r.status_code == 401 and "not right" in r.json()["detail"]
    r = locked.post("/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert r.status_code == 429                                  # locked out even with the right password
    auth.limiter.fails.clear()
    assert locked.post("/auth/login", json={"email": "nobody@example.com", "password": PASSWORD}).status_code == 401


def test_first_user_from_environment(client, monkeypatch):
    from sqlalchemy import delete

    from drawingiq.db import SessionLocal
    from drawingiq.models import User

    monkeypatch.setenv("DIQ_ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("DIQ_ADMIN_PASSWORD", "admin-password-1")
    with SessionLocal() as s:
        s.execute(delete(User))
        s.commit()
        auth.seed_from_env(s)
        assert auth.find_user(s, "admin@example.com") is not None
        auth.seed_from_env(s)                                     # only when there are no users
        assert len(s.query(User).all()) == 1


def test_behind_a_proxy_each_visitor_is_limited_separately_and_cookies_are_secure(locked):
    bad = {"email": EMAIL, "password": "wrong-password"}
    for _ in range(5):
        locked.post("/auth/login", json=bad, headers={"X-Forwarded-For": "203.0.113.7, 10.0.0.1"})
    assert locked.post("/auth/login", json=bad, headers={"X-Forwarded-For": "203.0.113.7"}).status_code == 429
    r = locked.post("/auth/login", json={"email": EMAIL, "password": PASSWORD},
                    headers={"X-Forwarded-For": "198.51.100.2", "X-Forwarded-Proto": "https"})
    assert r.status_code == 200 and "secure" in r.headers["set-cookie"].lower()

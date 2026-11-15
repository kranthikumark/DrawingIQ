"""Encrypt API keys at rest.

The encryption key comes from `DIQ_SECRET_KEY` (a Fernet key) when set; otherwise one is made
on first use and kept in `<storage dir>/../secret.key` (inside the git-ignored data folder),
readable by the owner only. Losing that file means re-entering the stored API keys.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from drawingiq.config import get_settings


def _key_file() -> Path:
    return get_settings().storage_dir.resolve().parent / "secret.key"


@lru_cache
def _fernet() -> Fernet:
    env = os.environ.get("DIQ_SECRET_KEY")
    if env:
        return Fernet(env.encode())
    path = _key_file()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(Fernet.generate_key())
        path.chmod(0o600)
    return Fernet(path.read_bytes().strip())


def encrypt(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("the stored API key cannot be decrypted: the secret key changed; enter the key again") from exc


def hint(plain: str) -> str:
    """What may be shown of a key: its last four characters."""
    return plain[-4:] if len(plain) >= 8 else ""


def signing_key(purpose: str) -> bytes:
    """A key for signing (sessions, ...), derived from the same secret so there is one thing to keep."""
    import hashlib

    _fernet()                                   # makes sure the secret exists
    env = os.environ.get("DIQ_SECRET_KEY")
    base = env.encode() if env else _key_file().read_bytes().strip()
    return hashlib.sha256(purpose.encode() + b"\0" + base).digest()

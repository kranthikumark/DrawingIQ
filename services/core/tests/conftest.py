"""Test setup: a throwaway SQLite database and local storage per test session.

Tests that need the real Kaneka drawings read them from DIQ_SAMPLE_DIR and are
skipped when it is not set. Client drawings are never copied into the repo.
"""

import os
import tempfile
from pathlib import Path

import pytest

_tmp = Path(tempfile.mkdtemp(prefix="diq-test-"))
os.environ["DIQ_DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["DIQ_STORAGE_BACKEND"] = "local"
os.environ["DIQ_STORAGE_DIR"] = str(_tmp / "files")
os.environ["DIQ_JOBS_INLINE"] = "true"
os.environ["DIQ_AUTH_REQUIRED"] = "false"       # test_auth.py turns sign-in on for its own tests

SAMPLE_DIR = Path(os.environ["DIQ_SAMPLE_DIR"]) if os.environ.get("DIQ_SAMPLE_DIR") else None


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from drawingiq.api.main import app
    from drawingiq.db import Base, engine

    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def sample_dir() -> Path:
    if SAMPLE_DIR is None or not SAMPLE_DIR.is_dir():
        pytest.skip("set DIQ_SAMPLE_DIR to the folder with the Kaneka PDFs")
    return SAMPLE_DIR

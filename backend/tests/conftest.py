import os
import tempfile
from pathlib import Path

# Some tests import this file again as tests.conftest: keep the same database then.
_TMP = Path(os.environ.setdefault("MF_TEST_TMP", "") or tempfile.mkdtemp(prefix="mf-test-"))
os.environ["MF_TEST_TMP"] = str(_TMP)
os.environ["DATABASE_URL"] = f"sqlite+pysqlite:///{_TMP}/test.db"
os.environ["AUTH_SECRET"] = "test-secret"
os.environ["STORAGE_ROOT"] = str(_TMP / "storage")
os.environ["RUN_JOBS_INLINE"] = "true"
os.environ["APP_ENV"] = "test"
os.environ["DEFAULT_CHANNEL_LANGUAGE"] = "en"
os.environ["PATTERN_MIN_VIDEOS"] = "2"
os.environ["OPENAI_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["YOUTUBE_API_KEY"] = ""
os.environ["RESEARCH_FIXTURES"] = "false"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6399/15"
os.environ["CORS_ORIGINS"] = "http://localhost:3000"
os.environ["VIDEO_ENCODER"] = "libx264"
os.environ["LOCAL_IMAGES_ENABLED"] = "false"  # never start the local picture model in tests
os.environ["LOCAL_LLM_URL"] = "http://127.0.0.1:9"  # never talk to a real Ollama in tests
os.environ["GPU_LOCK_PATH"] = str(_TMP / "gpu.lock")
os.environ["RUN_DIR"] = str(_TMP / "run")
os.environ["NARRATOR_ROTATION"] = "false"  # tests use the offline test voice; rotation has its own unit test

import pytest
from sqlalchemy import delete

from app.cli import create_admin
from app.core.config import get_settings
from app.core.db import get_engine, init_engine
from app.core.tenant import bind_channel
from app.models.entities import Base
from app.modules.channels.service import seed_if_needed

get_settings.cache_clear()

ADMIN_EMAIL, ADMIN_PASSWORD = "admin@example.com", "test-pass-1"


@pytest.fixture(scope="session", autouse=True)
def _schema():
    init_engine()
    Base.metadata.create_all(get_engine())
    yield
    Base.metadata.drop_all(get_engine())


@pytest.fixture(autouse=True)
def db():
    from app.core.db import get_session

    session = get_session()
    try:
        for table in reversed(Base.metadata.sorted_tables):
            session.execute(delete(table))
        session.commit()
        channel = seed_if_needed(session)
        create_admin(session, email=ADMIN_EMAIL, password=ADMIN_PASSWORD, name="Test Admin", phone="+919000000000")
        bind_channel(session, channel)
        yield session
    finally:
        session.close()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def login(client, identifier=ADMIN_EMAIL, password=ADMIN_PASSWORD) -> dict:
    response = client.post("/api/auth/login", json={"identifier": identifier, "password": password})
    assert response.status_code == 200, response.text
    token = response.json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def single_step_scripts(monkeypatch):
    """Tests of the one-step script path (still available with SCRIPT_TWO_STEP=false)."""
    monkeypatch.setattr(get_settings(), "script_two_step", False)

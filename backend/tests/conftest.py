"""Test harness: real PostgreSQL + PostGIS database, migrated once per session, truncated between tests."""

from __future__ import annotations

import os
import tempfile

os.environ.setdefault("HEALER_ENVIRONMENT", "test")
os.environ.setdefault("HEALER_DATABASE_URL", "postgresql+psycopg://healer:healer_dev_only@localhost:5432/healer_test")
os.environ["HEALER_FILE_STORAGE_DIR"] = tempfile.mkdtemp(prefix="healer-files-")
os.environ.setdefault("HEALER_REDIS_URL", "")
os.environ["HEALER_EMAIL_BACKEND"] = "console"

import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from alembic import command  # noqa: E402
from app.core import ratelimit  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.db import session_factory  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="session", autouse=True)
def _migrated_db():
    url = get_settings().database_url
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;"))
    engine.dispose()
    cfg = Config(os.path.join(HERE, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "alembic"))
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, "head")
    yield


KEEP = {"alembic_version", "regulators", "spatial_ref_sys"}


@pytest.fixture(autouse=True)
def _clean_db():
    yield
    db = session_factory()()
    try:
        tables = [
            r[0]
            for r in db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'")).all()
            if r[0] not in KEEP
        ]
        db.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " RESTART IDENTITY CASCADE"))
        db.commit()
    finally:
        db.close()
    ratelimit.backend().reset()


@pytest.fixture
def client():
    from app.main import app

    return TestClient(app)


@pytest.fixture
def db():
    s = session_factory()()
    try:
        yield s
    finally:
        s.close()

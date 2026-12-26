from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.cache import build_cache
from app.core.database import build_engine
from app.main import create_app
from app.services.auth import setup_user

USERNAME = "test-owner"
PASSWORD = "test-only-password-31"


@pytest.fixture(scope="session")
def migrated_db():
    base = Settings()
    assert base.environment == "test", "Integration tests require TRADEPILOT_ENVIRONMENT=test"
    name = f"tradepilot_test_{uuid4().hex}"
    settings = base.model_copy(update={"postgres_database": name})
    admin = build_engine(base)
    engine = build_engine(settings)
    config = Config("alembic.ini", attributes={"settings": settings})
    try:
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql(f"CREATE DATABASE {name}")
        command.upgrade(config, "head")
        yield settings, engine, config
    finally:
        engine.dispose()
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql(f"DROP DATABASE IF EXISTS {name}")
        admin.dispose()


@pytest.fixture
def database(migrated_db):
    settings, engine, _ = migrated_db
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE users, auth_sessions, trading_accounts, audit_logs, "
                "telegram_state CASCADE"
            )
        )
    with Session(engine, expire_on_commit=False) as db:
        setup_user(db, USERNAME, PASSWORD)
        yield db


@pytest.fixture
def api(migrated_db, database):
    settings, _, _ = migrated_db
    cache = build_cache(settings)
    cache.delete("tradepilot:test:login:global", "tradepilot:test:login:address:testclient")
    with TestClient(create_app(settings)) as client:
        yield client, settings
    cache.close()

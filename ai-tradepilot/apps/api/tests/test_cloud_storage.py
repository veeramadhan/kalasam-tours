import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.cloud.storage import categorize, check_database, main, retention_report
from app.config import DatabaseSettings, Settings


def test_storage_ignores_frontend_origin_and_preserves_raw_db_credentials(monkeypatch):
    password = "synthetic@:/?#%worker-password"
    settings = {
        "ENVIRONMENT": "production",
        "RUNTIME_MODE": "scheduled-cloud",
        "FRONTEND_ORIGIN": "",
        "POSTGRES_SSLMODE": "verify-full",
        "POSTGRES_POOL": "session",
        "POSTGRES_USER": "tradepilot_cloud_worker.example",
        "POSTGRES_PASSWORD": password,
    }
    for key, value in settings.items():
        monkeypatch.setenv(f"TRADEPILOT_{key}", value)
    db = DatabaseSettings()
    assert db.database_url.username == settings["POSTGRES_USER"]
    assert db.database_url.password == password
    assert password not in str(db.database_url)
    with pytest.raises(ValueError):
        Settings()


@pytest.mark.parametrize(
    ("state", "message", "phase", "expected"),
    [
        (None, "could not translate host name", "connection", "dns_or_network_failure"),
        (None, "connection timeout expired", "connection", "dns_or_network_failure"),
        (None, "SSL error: certificate verify failed", "connection", "tls_verification_failure"),
        (None, "tenant or user not found", "connection", "authentication_failure"),
        ("28P01", "password authentication failed", "connection", "authentication_failure"),
        ("42501", "permission denied", "storage_queries", "insufficient_database_privileges"),
        (
            "42P01",
            "relation does not exist",
            "schema_and_access",
            "missing_table_or_schema_mismatch",
        ),
        ("57014", "statement timeout", "storage_queries", "sql_query_failure"),
    ],
)
def test_safe_error_classification(state, message, phase, expected):
    class DriverError(Exception):
        sqlstate = state

    error = DBAPIError("private statement", (), DriverError(message))
    assert categorize(error, phase) == expected


def test_cli_configuration_error_is_sanitized(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["storage", "--check-only"])
    monkeypatch.setenv("TRADEPILOT_POSTGRES_PORT", "synthetic-input-not-for-output")
    assert main() == 1
    captured = capsys.readouterr()
    assert "configuration_validation_failure" in captured.err
    assert "synthetic-input-not-for-output" not in captured.err


def test_storage_queries_with_the_deployed_worker_grants(migrated_db):
    _, engine, _ = migrated_db
    # Isolated regression database only. Roles are transaction-scoped by rollback.
    grants = (Path(__file__).resolve().parents[3] / "infrastructure/cloud/grants.sql").read_text()
    body = grants.split("BEGIN;", 1)[1].rsplit("COMMIT;", 1)[0]
    with engine.connect() as connection, connection.begin() as transaction:
        connection.exec_driver_sql(
            "CREATE ROLE tradepilot_cloud_worker NOLOGIN; CREATE ROLE tradepilot_cloud_api NOLOGIN"
        )
        connection.exec_driver_sql(body)
        connection.exec_driver_sql(
            "CREATE SCHEMA storage_test_private; CREATE TABLE storage_test_private.internal(id int)"
        )
        connection.exec_driver_sql("SET LOCAL ROLE tradepilot_cloud_worker")
        with Session(bind=connection) as db:
            check_database(db)
            report = retention_report(db, datetime.now(UTC))
            assert report["dry_run"]
            assert report["database_bytes"] > 0
            assert report["relations"]
            assert not db.scalar(text("SELECT has_table_privilege('paper_orders', 'INSERT')"))
        transaction.rollback()

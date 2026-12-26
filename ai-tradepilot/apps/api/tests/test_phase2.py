from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select, text

from app.main import create_app
from app.models import AuditLog, AuthSession, TradingAccount, User
from app.services.auth import setup_user
from tests.conftest import PASSWORD, USERNAME

BASE = "/api/v1"


def login(client, settings, password=PASSWORD):
    return client.post(
        f"{BASE}/auth/login",
        json={"username": USERNAME, "password": password},
        headers={"Origin": settings.frontend_origin},
    )


def test_login_account_and_audit(api, database):
    client, settings = api
    response = login(client, settings)
    assert response.status_code == 200
    assert response.json()["username"] == USERNAME
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "samesite=strict" in response.headers["set-cookie"].lower()
    assert response.headers["cache-control"] == "no-store"
    assert client.get(f"{BASE}/auth/session").json() == response.json()
    account = client.get(f"{BASE}/accounts/paper/summary").json()
    assert account["initial_capital"] == account["cash_balance"] == account["equity"] == "10000.00"
    assert account["currency"] == "INR" and account["mode"] == "paper"
    assert account["remaining_daily_risk"] == "200.00"
    raw_token = client.cookies[settings.cookie_name]
    record = database.scalar(select(AuthSession))
    assert len(record.token_hash) == 64 and record.token_hash != raw_token
    assert database.scalar(select(User.password_hash)).startswith("$argon2id$")
    assert database.scalar(select(AuditLog.action).where(AuditLog.action == "auth.login"))


def test_failed_login_and_unauthorized_access(api):
    client, settings = api
    response = login(client, settings, "wrong")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"
    assert response.headers["x-request-id"] == response.json()["error"]["request_id"]
    assert "set-cookie" not in response.headers
    for path in ("/auth/session", "/accounts/paper/summary"):
        assert client.get(BASE + path).status_code == 401
    malformed = client.post(
        BASE + "/auth/login",
        json={"password": "must-not-be-reflected"},
        headers={"Origin": settings.frontend_origin},
    )
    assert malformed.status_code == 422
    assert "must-not-be-reflected" not in malformed.text


def test_session_expiration(api, database):
    client, settings = api
    assert login(client, settings).status_code == 200
    session = database.scalar(select(AuthSession))
    session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    database.commit()
    assert client.get(BASE + "/auth/session").status_code == 401


def test_logout_revocation_and_csrf(api, database):
    client, settings = api
    assert (
        client.post(
            BASE + "/auth/login",
            json={
                "username": USERNAME,
                "password": PASSWORD,
            },
        ).status_code
        == 403
    )
    session = login(client, settings).json()
    cookie = client.cookies[settings.cookie_name]
    logout = BASE + "/auth/logout"
    assert client.post(logout, headers={"Origin": settings.frontend_origin}).status_code == 403
    assert (
        client.post(
            logout,
            headers={
                "Origin": settings.frontend_origin,
                "X-CSRF-Token": "incorrect",
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            logout,
            headers={
                "Origin": "https://other.example",
                "X-CSRF-Token": session["csrf_token"],
            },
        ).status_code
        == 403
    )
    response = client.post(
        logout,
        headers={
            "Origin": settings.frontend_origin,
            "X-CSRF-Token": session["csrf_token"],
        },
    )
    assert response.status_code == 204
    assert "Max-Age=0" in response.headers["set-cookie"]
    client.cookies.set(settings.cookie_name, cookie)
    assert client.get(BASE + "/auth/session").status_code == 401
    assert database.scalar(select(AuthSession.revoked_at)) is not None


def test_secure_production_cookie(migrated_db, database):
    settings, _, _ = migrated_db
    production = settings.model_copy(
        update={
            "environment": "production",
            "frontend_origin": "https://workspace.example",
        }
    )
    with TestClient(
        create_app(production),
        base_url=production.frontend_origin,
        client=("production-cookie-test", 50000),
    ) as client:
        response = login(client, production)
        assert response.status_code == 200
        header = response.headers["set-cookie"].lower()
        assert header.startswith("__host-tradepilot_session=")
        assert "secure" in header and "httponly" in header and "samesite=strict" in header
        assert "path=/" in header and "domain=" not in header


def test_rate_limit(api):
    client, settings = api
    for _ in range(settings.login_attempts):
        assert login(client, settings, "wrong").status_code == 401
    response = login(client, settings)
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "login_rate_limited"


def test_duplicate_user_and_initial_funding(database):
    with pytest.raises(ValueError, match="already configured"):
        setup_user(database, "another-owner", PASSWORD)
    assert database.scalar(select(func.count()).select_from(User)) == 1
    account = database.scalar(select(TradingAccount))
    assert account.cash_balance == account.initial_capital == Decimal("10000.00")


def test_migration_upgrade_and_schema_drift(migrated_db):
    _, engine, config = migrated_db
    command.check(config)
    with engine.connect() as connection:
        assert (
            connection.scalar(text("SELECT version_num FROM alembic_version"))
            == "0009_scheduled_cloud"
        )
        assert connection.scalar(text("SHOW server_version_num"))[:2] == "17"
    assert {
        "users",
        "auth_sessions",
        "trading_accounts",
        "instruments",
        "strategies",
        "audit_logs",
        "telegram_state",
        "telegram_deliveries",
    } <= set(inspect(engine).get_table_names())


def test_postgres_redis_and_cors(api):
    client, settings = api
    assert client.get(BASE + "/health").json() == {"status": "ok"}
    assert client.get(BASE + "/health/ready").json() == {
        "status": "ready",
        "checks": {"postgres": "ready", "redis": "ready"},
    }
    headers = {"Origin": settings.frontend_origin, "Access-Control-Request-Method": "POST"}
    allow = client.options(BASE + "/auth/login", headers=headers)
    assert allow.headers["access-control-allow-origin"] == settings.frontend_origin
    deny = client.options(BASE + "/auth/login", headers={**headers, "Origin": "https://other.test"})
    assert deny.status_code == 400
    assert "access-control-allow-origin" not in deny.headers

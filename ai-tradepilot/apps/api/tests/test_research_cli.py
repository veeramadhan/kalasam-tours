import json
import sys
from contextlib import nullcontext
from datetime import timedelta

import httpx
import pytest
from psycopg.errors import InsufficientPrivilege
from sqlalchemy.exc import ProgrammingError

from app.agent.service import records
from app.brokers.base import INDEX_KEYS
from app.brokers.upstox.client import UpstoxClient
from app.cloud import research
from app.config import DatabaseSettings, Settings
from app.market_data.candles import CandleSnapshot
from app.models import AgentRecord
from tests import test_scheduled_cloud

scheduled = test_scheduled_cloud.scheduled
START = test_scheduled_cloud.START
PRIVATE = "phase15-fixture-secret-value"


@pytest.fixture
def actions_env(monkeypatch):
    for name in Settings.model_fields:
        monkeypatch.delenv(f"TRADEPILOT_{name.upper()}", raising=False)
    settings = {
        "ENVIRONMENT": "production",
        "RUNTIME_MODE": "scheduled-cloud",
        "POSTGRES_HOST": "db.example.invalid",
        "POSTGRES_PORT": "5432",
        "POSTGRES_DATABASE": "staging",
        "POSTGRES_USER": "worker",
        "POSTGRES_PASSWORD": PRIVATE,
        "POSTGRES_SSLMODE": "verify-full",
        "POSTGRES_SSLROOTCERT": "/fixture/ca.pem",
        "POSTGRES_POOL": "session",
        "FRONTEND_ORIGIN": "https://app.example.invalid",
        "MARKET_PROVIDER": "upstox",
        "MARKET_STREAM_ENABLED": "false",
        "UPSTOX_ANALYTICS_TOKEN": PRIVATE,
        "UPSTOX_ANALYTICS_EXPIRES_ON": "",
        "TELEGRAM_ENABLED": "false",
        "TELEGRAM_BOT_TOKEN": "",
        "TELEGRAM_CHAT_ID": "",
    }
    for field, value in settings.items():
        monkeypatch.setenv(f"TRADEPILOT_{field}", value)
    monkeypatch.setattr(sys, "argv", ["scheduled-research"])


@pytest.mark.parametrize(
    ("field", "value", "stage", "category"),
    [
        ("frontend_origin", "", "settings_validation", "validation_failure"),
        ("frontend_origin", f"https://example.invalid/{PRIVATE}", "settings_validation",
         "validation_failure"),
        ("frontend_origin", "http://example.invalid", "settings_validation",
         "validation_failure"),
        ("frontend_origin", "https://example.invalid:abc", "settings_validation",
         "validation_failure"),
        ("postgres_password", None, "settings_validation", "validation_failure"),
        ("postgres_sslmode", "disable", "settings_validation", "validation_failure"),
        ("upstox_analytics_expires_on", PRIVATE, "settings_validation", "validation_failure"),
        ("upstox_analytics_token", "", "upstox_provider_initialization", "token_missing"),
        ("upstox_analytics_token", None, "upstox_provider_initialization", "token_missing"),
        ("upstox_analytics_token", PRIVATE + "\n", "upstox_provider_initialization",
         "invalid_token_format"),
    ],
)
def test_actions_settings_failure(actions_env, monkeypatch, capsys, field, value, stage, category):
    key = f"TRADEPILOT_{field.upper()}"
    if value is None:
        monkeypatch.delenv(key)
    else:
        monkeypatch.setenv(key, value)
    if field == "frontend_origin":
        assert DatabaseSettings().postgres_sslmode == "verify-full"

    def unexpected(_):
        pytest.fail("Invalid worker settings must fail before opening the database")

    monkeypatch.setattr(research, "build_engine", unexpected)
    assert research.main() == 1
    captured = capsys.readouterr()
    assert PRIVATE not in captured.err + captured.out
    assert json.loads(captured.err) == {
        "status": "failed", "stage": stage, "category": category, "fields": [field],
    }


@pytest.fixture
def cli_database(actions_env, monkeypatch):
    class Engine:
        def connect(self):
            return nullcontext(object())

        def dispose(self):
            pass

    monkeypatch.setattr(research, "build_engine", lambda _: Engine())
    monkeypatch.setattr(research, "schema_state_on_connection", lambda _: "ready")


def test_disabled_telegram_allows_empty_credentials(cli_database, monkeypatch, capsys):
    def unexpected(*_):
        pytest.fail("Disabled Telegram must not deliver")

    settings = Settings()
    assert not settings.telegram_enabled
    assert not settings.telegram_configured
    assert settings.upstox_analytics_expires_on is None
    monkeypatch.setattr(research, "deliver", unexpected)
    monkeypatch.setattr(
        research.ScheduledResearch, "run", lambda *_, **__: {
            "status": "skipped", "reason": "no_session",
        }
    )
    assert research.main() == 0
    assert json.loads(capsys.readouterr().out)["status"] == "skipped"


@pytest.mark.parametrize(
    "stage", ["database_connection", "schema_verification", "agent_state_loading"],
)
def test_database_permission_diagnostic(cli_database, monkeypatch, capsys, stage):
    def denied(*_, **kwargs):
        if "progress" in kwargs:
            kwargs["progress"].stage = stage
        raise ProgrammingError("private query", (PRIVATE,), InsufficientPrivilege(PRIVATE))

    if stage == "database_connection":
        monkeypatch.setattr(research, "build_engine", denied)
    elif stage == "schema_verification":
        monkeypatch.setattr(research, "schema_state_on_connection", denied)
    else:
        monkeypatch.setattr(research.ScheduledResearch, "run", denied)
    assert research.main() == 1
    captured = capsys.readouterr()
    assert PRIVATE not in captured.err + captured.out
    assert json.loads(captured.err) == {
        "status": "failed", "stage": stage, "category": "insufficient_database_privileges",
    }


def test_deadline_reports_interrupted_stage(cli_database, monkeypatch, capsys):
    monkeypatch.setattr(research, "schema_state_on_connection", research.timed_out)
    assert research.main() == 1
    assert json.loads(capsys.readouterr().err) == {
        "status": "failed", "stage": "execution_deadline", "category": "deadline_exceeded",
        "during": "schema_verification",
    }


def test_provider_initialization_failure(cli_database, monkeypatch, capsys):
    def broken_client(_):
        raise OSError(PRIVATE)

    monkeypatch.setattr(research, "UpstoxClient", broken_client)
    assert research.main() == 1
    assert json.loads(capsys.readouterr().err) == {
        "status": "failed", "stage": "upstox_provider_initialization", "category": "OSError",
    }


def test_telegram_invalid_credentials_are_reported_only_when_enabled(
    cli_database, monkeypatch, capsys,
):
    monkeypatch.setenv("TRADEPILOT_TELEGRAM_ENABLED", "true")
    monkeypatch.setattr(
        research.ScheduledResearch, "run", lambda *_, **__: {"status": "skipped"},
    )
    assert research.main() == 1
    assert json.loads(capsys.readouterr().out)["telegram"] == {
        "status": "invalid_configuration", "attempts": 0,
        "stage": "telegram_delivery", "category": "invalid_configuration",
    }


@pytest.mark.parametrize("status", [200, 401, 403])
def test_cli_session_lookup_and_closed_skip(scheduled, actions_env, monkeypatch, capsys, status):
    runner, time, owner, db = scheduled
    time.now = START - timedelta(days=1)
    clock = runner.clock
    original_worker = research.ScheduledResearch
    monkeypatch.setattr(research, "build_engine", lambda _: runner.engine)
    monkeypatch.setattr(
        research, "ScheduledResearch",
        lambda engine, market, **options: original_worker(engine, market, clock=clock, **options),
    )

    def timings(request):
        assert request.url.path.startswith("/v2/market/timings/")
        assert request.headers["Authorization"] == f"Bearer {PRIVATE}"
        body = {"status": "success", "data": []} if status == 200 else {"message": PRIVATE}
        return httpx.Response(status, json=body)

    monkeypatch.setattr(
        research, "UpstoxClient",
        lambda token: UpstoxClient(token, transport=httpx.MockTransport(timings)),
    )
    code = research.main()
    captured = capsys.readouterr()
    assert PRIVATE not in captured.err + captured.out
    result = json.loads(captured.out)
    if status == 200:
        assert code == 0
        assert (result["status"], result["reason"], result["processed"]) == (
            "skipped", "no_session", 0,
        )
        assert research.main() == 0
        assert not list(db.scalars(records(owner, "cloud-slot")))
    else:
        assert code == 1
        assert result["stage"] == "market_session_lookup"
        assert result["category"] == (
            "authentication_failed" if status == 401 else "permission_denied"
        )
        assert not list(db.scalars(records(owner, "cloud-slot")))


def test_closed_session_reconciliation_is_idempotent(scheduled):
    runner, time, owner, db = scheduled
    time.now = START + timedelta(hours=7)
    assert runner.run()["processed"] > 0
    first = list(db.scalars(records(owner, "cloud-slot")))
    assert runner.run()["status"] == "skipped"
    after = list(db.scalars(records(owner, "cloud-slot").order_by(AgentRecord.key)))
    assert {row.id for row in after} == {row.id for row in first}
    assert len(after) == len(first) >= len(INDEX_KEYS)
    assert len(list(db.scalars(records(owner, "report")))) == 1


def test_candle_auth_failure_reports_research_stage_and_keeps_slots_unclaimed(scheduled):
    runner, _, owner, db = scheduled
    runner.market.candle_data.snapshot = lambda *_: CandleSnapshot(
        [], error="authentication_failed"
    )
    result = runner.run()
    assert result["status"] == "provider_error"
    assert result["stage"] == "research_execution"
    assert result["category"] == "authentication_failed"
    assert not list(db.scalars(records(owner, "cloud-slot")))

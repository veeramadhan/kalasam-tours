from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError


def expected_schema_heads() -> set[str]:
    root = Path(__file__).resolve().parents[2]
    config = Config()
    config.set_main_option("script_location", str(root / "alembic"))
    return set(ScriptDirectory.from_config(config).get_heads())


def schema_state(engine: Engine, *, local=False) -> str:
    try:
        with engine.connect() as connection:
            return schema_state_on_connection(connection, local=local)
    except SQLAlchemyError:
        return "unavailable"


def schema_state_on_connection(connection: Connection, *, local=False) -> str:
    expected = expected_schema_heads()
    actual = set(MigrationContext.configure(connection).get_current_heads())
    compatible = (
        local
        and expected == {"0009_scheduled_cloud"}
        and actual == {"0008_telegram_notifications"}
    )
    return "ready" if actual == expected or compatible else "migration_required"


def readiness(engine: Engine, cache: Redis, *, cloud: bool = False) -> dict[str, str]:
    limiter = "login_limiter" if cloud else "redis"
    checks = {"postgres": schema_state(engine, local=not cloud), limiter: "unavailable"}
    try:
        if cache.ping():
            checks[limiter] = "ready"
    except (RedisError, SQLAlchemyError):
        pass
    return checks

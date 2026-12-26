from redis import Redis
from redis.exceptions import RedisError

from app.config import Settings
from app.core.exceptions import ApiError

INCREMENT_WINDOW = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""


def build_cache(settings: Settings) -> Redis:
    return Redis.from_url(
        settings.redis_url.get_secret_value(), socket_timeout=2, socket_connect_timeout=2
    )


def check_login_limit(cache, settings: Settings, address: str) -> None:
    if settings.cloud:
        return cache.check(settings, address)
    try:
        # The shared limit protects the single account even when source addresses rotate.
        for bucket, limit in (
            (f"address:{address}", settings.login_attempts),
            ("global", settings.login_attempts * 4),
        ):
            count = cache.eval(
                INCREMENT_WINDOW,
                1,
                f"tradepilot:{settings.environment}:login:{bucket}",
                settings.login_window_seconds,
            )
            if count > limit:
                raise ApiError(429, "login_rate_limited", "Too many attempts. Try again later.")
    except RedisError:
        raise ApiError(
            503, "authentication_unavailable", "Authentication is unavailable."
        ) from None


class PostgresLoginLimiter:
    """One locked, bounded window shared by all cloud API instances."""

    def __init__(self, engine):
        self.engine = engine

    def ping(self):
        from sqlalchemy import text

        with self.engine.connect() as connection:
            return connection.execute(
                text("SELECT to_regclass('cloud_login_window') IS NOT NULL")
            ).scalar_one()

    def close(self):
        pass

    def check(self, settings, address):
        from hashlib import sha256

        from sqlalchemy import text
        from sqlalchemy.dialects.postgresql import insert
        from sqlalchemy.exc import SQLAlchemyError
        from sqlalchemy.orm import Session

        from app.models import CloudLoginWindow

        key = sha256(address.encode()).hexdigest()
        try:
            with Session(self.engine) as db, db.begin():
                now = db.scalar(text("SELECT clock_timestamp()"))
                db.execute(
                    insert(CloudLoginWindow)
                    .values(id=1, started_at=now, attempts=0, addresses={})
                    .on_conflict_do_nothing()
                )
                window = db.get(CloudLoginWindow, 1, with_for_update=True)
                now = db.scalar(text("SELECT clock_timestamp()"))
                if (now - window.started_at).total_seconds() >= settings.login_window_seconds:
                    window.started_at, window.attempts, window.addresses = now, 0, {}
                count = window.addresses.get(key, 0)
                allowed = (
                    window.attempts < settings.login_attempts * 4
                    and count < settings.login_attempts
                )
                if allowed:
                    window.attempts += 1
                    window.addresses = {**window.addresses, key: count + 1}
        except SQLAlchemyError:
            raise ApiError(
                503, "authentication_unavailable", "Authentication is unavailable."
            ) from None
        if not allowed:
            raise ApiError(429, "login_rate_limited", "Too many attempts. Try again later.")

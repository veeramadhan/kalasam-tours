from sqlalchemy import Engine, create_engine
from sqlalchemy.pool import NullPool

from app.config import DatabaseSettings


def build_engine(settings: DatabaseSettings) -> Engine:
    connect = {"connect_timeout": 3}
    if settings.postgres_sslmode == "verify-full":
        connect.update(sslmode="verify-full", sslrootcert=settings.postgres_sslrootcert)
    if settings.cloud:
        if settings.postgres_pool == "transaction":
            connect["prepare_threshold"] = None
        return create_engine(
            settings.database_url, poolclass=NullPool, connect_args=connect, hide_parameters=True
        )
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_timeout=3,
        connect_args={**connect, "options": "-c timezone=UTC"},
    )

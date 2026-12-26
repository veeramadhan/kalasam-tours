import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.config import DatabaseSettings
from app.core.database import build_engine
from app.models import AgentState, MarketObservation
from app.services.health import expected_schema_heads

WARNING_BYTES = 250_000_000
LIMIT_BYTES = 300_000_000
TARGET_BYTES = 350_000_000


def usage(db):
    size = db.scalar(text("SELECT pg_database_size(current_database())"))
    return {
        "database_bytes": size,
        "level": "limit" if size >= LIMIT_BYTES else "warning" if size >= WARNING_BYTES else "ok",
        "optional_capture_allowed": size < LIMIT_BYTES,
        "large_imports_allowed": size < LIMIT_BYTES,
    }


def retention_report(db, now, *, diagnostics_days=7, candles_days=90):
    report = usage(db)
    report["dry_run"] = True
    candidates = []
    for kinds, days in (
        (("quote_rest", "option_snapshot"), diagnostics_days),
        (("candle_5m", "candle_15m"), candles_days),
    ):
        cutoff = now - timedelta(days=days)
        rows = db.execute(
            select(
                MarketObservation.kind,
                func.count(),
                func.coalesce(
                    func.sum(func.pg_column_size(MarketObservation.__table__.table_valued())), 0
                ),
            )
            .where(MarketObservation.kind.in_(kinds), MarketObservation.received_at < cutoff)
            .group_by(MarketObservation.kind)
        )
        for kind, count, tuple_bytes in rows:
            candidates.append(
                {
                    "kind": kind,
                    "older_than": cutoff.isoformat(),
                    "rows": count,
                    "tuple_bytes": tuple_bytes,
                    "dependency_review_required": kind.startswith("candle_"),
                }
            )
    report["candidates"] = candidates
    report["relations"] = [
        dict(row)
        for row in db.execute(
            text("""
            SELECT relid::regclass::text AS name, pg_total_relation_size(relid) AS bytes,
                   n_live_tup AS live_rows_estimate, n_dead_tup AS dead_rows_estimate
            FROM pg_stat_user_tables ORDER BY bytes DESC LIMIT 15
        """)
        ).mappings()
    ]
    return report


class AuditFailure(Exception):
    def __init__(self, category):
        self.category = category


def check_database(db):
    heads = set(db.scalars(text("SELECT version_num FROM public.alembic_version")))
    if heads != expected_schema_heads():
        raise AuditFailure("migration_mismatch")
    # PostgreSQL checks SELECT privileges even when no rows are requested.
    db.execute(text("SELECT kind, received_at FROM public.market_observations LIMIT 0"))


def worker_access(db, settings):
    expected = {
        "agent_state": ("SELECT", "INSERT", "UPDATE"),
        "agent_records": ("SELECT", "INSERT", "UPDATE"),
        "cloud_evidence": ("SELECT", "INSERT"),
        "historical_bars": ("SELECT", "INSERT", "UPDATE"),
        "history_coverage": ("SELECT", "INSERT", "UPDATE"),
        "instruments": ("SELECT", "INSERT", "UPDATE"),
        "market_observations": ("SELECT", "INSERT", "UPDATE"),
        "ml_models": ("SELECT",),
        "research_sessions": ("SELECT", "INSERT"),
        "telegram_deliveries": ("SELECT", "INSERT", "UPDATE"),
        "telegram_state": ("SELECT", "INSERT", "UPDATE"),
    }
    privileges = text(
        "SELECT has_table_privilege(current_user, 'public.' || :relation, :privilege)"
    )
    for relation, grants in expected.items():
        for grant in grants:
            if not db.scalar(privileges, {"relation": relation, "privilege": grant}):
                raise AuditFailure("insufficient_database_privileges")
    db.execute(text("SELECT id FROM public.users LIMIT 0"))
    mode = db.scalar(select(AgentState.mode))
    _, _, project = settings.postgres_user.partition(".")
    identity = "|".join(
        (settings.postgres_host, str(settings.postgres_port), settings.postgres_database, project)
    )
    return {
        "worker_role_matches": db.scalar(text("SELECT current_user = 'tradepilot_cloud_worker'")),
        "agent_mode": mode or "missing",
        "database_identity": sha256(identity.encode()).hexdigest()[:16] if project else None,
    }


def categorize(error, phase):
    if isinstance(error, AuditFailure):
        return error.category
    if isinstance(error, ValidationError) or phase == "configuration":
        return "configuration_validation_failure"
    if isinstance(error, DBAPIError):
        original = error.orig
        state = getattr(original, "sqlstate", None)
        if state == "42501":
            return "insufficient_database_privileges"
        if state in {"42P01", "3F000", "42703"}:
            return "missing_table_or_schema_mismatch"
        if state in {"28000", "28P01"}:
            return "authentication_failure"
        if phase == "connection":
            # libpq does not always attach SQLSTATE to connection errors.
            message = str(original).lower()
            if any(
                marker in message
                for marker in (
                    "certificate",
                    "root.crt",
                    "does not support ssl",
                    "ssl is required",
                    "tls alert",
                )
            ):
                return "tls_verification_failure"
            if any(
                marker in message
                for marker in (
                    "authentication failed",
                    "password authentication",
                    "tenant or user not found",
                    "tenant/user",
                    "no password supplied",
                    "user not found",
                    "invalid password",
                    "role does not exist",
                    "sasl",
                )
            ):
                return "authentication_failure"
            if "permission denied for database" in message:
                return "insufficient_database_privileges"
            if "could not translate host name" in message or "name or service not known" in message:
                return "dns_or_network_failure"
            if (state and state.startswith("08")) or any(
                marker in message
                for marker in (
                    "timeout",
                    "timed out",
                    "connection refused",
                    "network is unreachable",
                    "no route to host",
                    "server closed the connection",
                    "connection reset",
                    "ssl syscall error",
                    "temporary failure in name resolution",
                )
            ):
                return "dns_or_network_failure"
            return "database_connection_failure"
    return "sql_query_failure" if phase != "connection" else "database_connection_failure"


def main():
    parser = argparse.ArgumentParser(description="Read-only database storage and retention report.")
    parser.add_argument("--diagnostics-days", type=int, default=7)
    parser.add_argument("--candles-days", type=int, default=90)
    parser.add_argument(
        "--check-only", action="store_true", help="Check database access and schema."
    )
    args = parser.parse_args()
    if min(args.diagnostics_days, args.candles_days) < 1:
        parser.error("Retention windows must be positive.")
    phase = "configuration"
    try:
        settings = DatabaseSettings()
        engine = build_engine(settings)
        try:
            phase = "connection"
            with Session(engine) as db:
                db.connection()
                phase = "read_only_transaction"
                db.execute(text("SET TRANSACTION READ ONLY"))
                db.execute(text("SET LOCAL statement_timeout = '20s'"))
                db.execute(text("SET LOCAL search_path = pg_catalog, public"))
                phase = "schema_and_access"
                check_database(db)
                if args.check_only:
                    report = {"status": "ok", "check": "database_connectivity", "read_only": True}
                    if settings.cloud:
                        report.update(worker_access(db, settings), tls=settings.postgres_sslmode)
                else:
                    phase = "storage_queries"
                    report = retention_report(
                        db,
                        datetime.now(UTC),
                        diagnostics_days=args.diagnostics_days,
                        candles_days=args.candles_days,
                    )
            print(json.dumps(report, sort_keys=True))
        finally:
            engine.dispose()
    except Exception as error:
        print(
            json.dumps({"status": "failed", "stage": phase, "category": categorize(error, phase)}),
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

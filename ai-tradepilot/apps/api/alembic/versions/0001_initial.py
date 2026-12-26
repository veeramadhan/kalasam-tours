"""Create identity, session, account, reference, and audit tables."""

import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def identity_columns():
    return (
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def upgrade():
    op.create_table(
        "users",
        *identity_columns(),
        sa.Column(
            "singleton_id", sa.Integer(), server_default=sa.text("1"), nullable=False, unique=True
        ),
        sa.Column("username", sa.String(64), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.CheckConstraint("singleton_id = 1", name="ck_users_singleton"),
    )
    op.create_table(
        "auth_sessions",
        *identity_columns(),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"])
    op.create_table(
        "trading_accounts",
        *identity_columns(),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("mode", sa.String(12), nullable=False),
        sa.Column("initial_capital", sa.Numeric(18, 2), nullable=False),
        sa.Column("cash_balance", sa.Numeric(18, 2), nullable=False),
        sa.CheckConstraint("currency = 'INR'", name="ck_accounts_currency"),
        sa.CheckConstraint("mode = 'paper'", name="ck_accounts_mode"),
        sa.CheckConstraint("initial_capital > 0 AND cash_balance >= 0", name="ck_accounts_amounts"),
    )
    op.create_table(
        "instruments",
        *identity_columns(),
        sa.Column("exchange", sa.String(16), nullable=False),
        sa.Column("symbol", sa.String(96), nullable=False),
        sa.Column("lot_size", sa.Integer()),
        sa.Column("tick_size", sa.Numeric(18, 6)),
        sa.CheckConstraint("lot_size IS NULL OR lot_size > 0", name="ck_instruments_lot_size"),
        sa.CheckConstraint("tick_size IS NULL OR tick_size > 0", name="ck_instruments_tick_size"),
    )
    op.create_index(
        "ix_instruments_exchange_symbol", "instruments", ["exchange", "symbol"], unique=True
    )
    op.create_table(
        "strategies",
        *identity_columns(),
        sa.Column("slug", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_strategies_version"),
    )
    op.create_index("ix_strategies_slug_version", "strategies", ["slug", "version"], unique=True)
    op.create_table(
        "audit_logs",
        *identity_columns(),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("action", sa.String(48), nullable=False),
        sa.Column("request_id", sa.Uuid()),
    )
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])
    op.create_index("ix_audit_logs_action_created_at", "audit_logs", ["action", "created_at"])


def downgrade():
    for table in (
        "audit_logs",
        "strategies",
        "instruments",
        "trading_accounts",
        "auth_sessions",
        "users",
    ):
        op.drop_table(table)

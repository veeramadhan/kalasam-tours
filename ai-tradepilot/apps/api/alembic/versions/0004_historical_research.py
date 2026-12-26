"""Add isolated historical research, backtest runs and results."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_historical_research"
down_revision = "0003_paper_trading"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "historical_bars",
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("interval", sa.String(length=4), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("high", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("low", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("close", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("volume", sa.BigInteger(), nullable=True),
        sa.PrimaryKeyConstraint("symbol", "interval", "observed_at"),
    )
    op.create_table(
        "research_sessions",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("windows", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("day"),
    )
    op.create_table(
        "history_coverage",
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("interval", sa.String(length=4), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("expected", sa.Integer(), nullable=False),
        sa.Column("stored", sa.Integer(), nullable=False),
        sa.Column("missing", sa.Integer(), nullable=False),
        sa.Column("duplicates", sa.Integer(), nullable=False),
        sa.Column("invalid", sa.Integer(), nullable=False),
        sa.Column("conflicts", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.ForeignKeyConstraint(
            ["day"],
            ["research_sessions.day"],
        ),
        sa.PrimaryKeyConstraint("symbol", "interval", "day"),
    )
    op.create_table(
        "research_jobs",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("strategy_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(length=300), nullable=True),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["strategy_id"],
            ["strategies.id"],
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_research_jobs_status_created", "research_jobs", ["status", "created_at"], unique=False
    )
    op.create_index(op.f("ix_research_jobs_user_id"), "research_jobs", ["user_id"], unique=False)
    op.create_table(
        "research_strategy_configs",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("strategy_id", sa.Uuid(), nullable=False),
        sa.Column("parameters", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["strategy_id"],
            ["strategies.id"],
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "strategy_id", name="uq_research_user_strategy"),
    )
    op.create_table(
        "research_equity",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("equity", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("drawdown", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["research_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("job_id", "day"),
    )
    op.create_table(
        "research_results",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["research_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("job_id"),
    )
    op.create_table(
        "research_trades",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["research_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("job_id", "sequence"),
    )

    op.execute("""
        INSERT INTO strategies (id, slug, name, version, enabled)
        VALUES
          ('ab2a50ee-ce20-44c6-9568-51a370a11001', 'research-ema',
           'EMA trend continuation', 1, false),
          ('ab2a50ee-ce20-44c6-9568-51a370a11002', 'research-opening-range',
           'Opening range breakout', 1, false),
          ('ab2a50ee-ce20-44c6-9568-51a370a11003', 'research-mean-reversion',
           'RSI Bollinger mean reversion', 1, false),
          ('ab2a50ee-ce20-44c6-9568-51a370a11004', 'research-previous-day',
           'Previous-day breakout', 1, false),
          ('ab2a50ee-ce20-44c6-9568-51a370a11005', 'research-vwap',
           'VWAP pullback', 1, false)
        ON CONFLICT (slug, version) DO NOTHING
    """)


def downgrade():
    op.drop_table("research_trades")
    op.drop_table("research_results")
    op.drop_table("research_equity")
    op.drop_table("research_strategy_configs")
    op.drop_index(op.f("ix_research_jobs_user_id"), table_name="research_jobs")
    op.drop_index("ix_research_jobs_status_created", table_name="research_jobs")
    op.drop_table("research_jobs")
    op.drop_table("history_coverage")
    op.drop_table("research_sessions")
    op.drop_table("historical_bars")
    op.execute("""
        DELETE FROM strategies
        WHERE version = 1 AND id IN (
            'ab2a50ee-ce20-44c6-9568-51a370a11001',
            'ab2a50ee-ce20-44c6-9568-51a370a11002',
            'ab2a50ee-ce20-44c6-9568-51a370a11003',
            'ab2a50ee-ce20-44c6-9568-51a370a11004',
            'ab2a50ee-ce20-44c6-9568-51a370a11005'
        )
    """)

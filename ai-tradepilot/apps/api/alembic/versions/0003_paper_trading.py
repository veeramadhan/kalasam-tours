"""Add paper execution, risk controls, and the opening cash ledger."""

import sqlalchemy as sa
from alembic import op

revision = "0003_paper_trading"
down_revision = "0002_market_data"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "paper_days",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("opening_equity", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("closing_equity", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("minimum_equity", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("peak_equity", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("drawdown", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("entries", sa.Integer(), nullable=False),
        sa.Column("breached", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
        ),
        sa.PrimaryKeyConstraint("account_id", "day"),
    )
    op.create_table(
        "paper_positions",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("instrument_id", sa.Uuid(), nullable=False),
        sa.Column("instrument_key", sa.String(length=96), nullable=False),
        sa.Column("symbol", sa.String(length=96), nullable=False),
        sa.Column("tick_size", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("entry_price", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("entry_fee", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("stop", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("target", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("mark", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("marked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exit_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exit_required", sa.String(length=32), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_reason", sa.String(length=32), nullable=True),
        sa.Column("exit_price", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("exit_fee", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("net_pnl", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("notes", sa.String(length=2000), server_default=sa.text("''"), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "quantity > 0 AND entry_price > 0 AND stop > 0 AND stop < entry_price",
            name="ck_paper_position_amounts",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_paper_positions_account_id"), "paper_positions", ["account_id"], unique=False
    )
    op.create_index(
        "uq_paper_single_open",
        "paper_positions",
        ["account_id"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.create_table(
        "paper_risk",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("spread_bps", sa.Integer(), server_default=sa.text("500"), nullable=False),
        sa.Column("freshness_seconds", sa.Integer(), server_default=sa.text("5"), nullable=False),
        sa.Column("slippage_ticks", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "brokerage",
            sa.Numeric(precision=18, scale=2),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("statutory_bps", sa.Integer(), server_default=sa.text("5"), nullable=False),
        sa.Column("transaction_bps", sa.Integer(), server_default=sa.text("5"), nullable=False),
        sa.Column("killed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("kill_reason", sa.String(length=300), nullable=True),
        sa.Column("kill_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "slippage_ticks BETWEEN 1 AND 20 AND brokerage >= 0 "
            "AND statutory_bps >= 0 AND transaction_bps >= 0",
            name="ck_paper_costs",
        ),
        sa.CheckConstraint(
            "spread_bps BETWEEN 1 AND 5000 AND freshness_seconds BETWEEN 1 AND 30",
            name="ck_paper_quote_limits",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
        ),
        sa.PrimaryKeyConstraint("account_id"),
    )
    op.create_table(
        "paper_events",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("position_id", sa.Uuid(), nullable=True),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("code", sa.String(length=48), nullable=False),
        sa.Column("detail", sa.String(length=300), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["position_id"],
            ["paper_positions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_paper_events_account_id"), "paper_events", ["account_id"], unique=False
    )
    op.create_table(
        "paper_orders",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("position_id", sa.Uuid(), nullable=True),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("instrument_key", sa.String(length=96), nullable=False),
        sa.Column("side", sa.String(length=4), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=True),
        sa.Column("rejection", sa.String(length=48), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["position_id"],
            ["paper_positions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "idempotency_key", name="uq_paper_order_key"),
    )
    op.create_index(
        op.f("ix_paper_orders_account_id"), "paper_orders", ["account_id"], unique=False
    )
    op.create_table(
        "paper_fills",
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("price", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("charges", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("quote_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["paper_orders.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id"),
    )
    op.create_table(
        "paper_ledger",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("fill_id", sa.Uuid(), nullable=True),
        sa.Column("reference", sa.String(length=48), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("cash_after", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["trading_accounts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["fill_id"],
            ["paper_fills.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "reference", name="uq_paper_ledger_reference"),
        sa.UniqueConstraint("fill_id"),
    )
    op.create_index(
        op.f("ix_paper_ledger_account_id"), "paper_ledger", ["account_id"], unique=False
    )

    op.execute("""
        INSERT INTO paper_risk (account_id) SELECT id FROM trading_accounts
    """)
    op.execute("""
        INSERT INTO paper_ledger (id, account_id, reference, kind, amount, cash_after)
        SELECT gen_random_uuid(), id, 'opening', 'funding', cash_balance, cash_balance
        FROM trading_accounts
    """)

    op.execute("""
        CREATE FUNCTION paper_ledger_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          RAISE EXCEPTION 'paper ledger entries are append-only';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER paper_ledger_immutable BEFORE UPDATE OR DELETE ON paper_ledger
        FOR EACH ROW EXECUTE FUNCTION paper_ledger_append_only()
    """)


def downgrade():
    op.execute("DROP TRIGGER paper_ledger_immutable ON paper_ledger")
    op.execute("DROP FUNCTION paper_ledger_append_only()")
    op.drop_index(op.f("ix_paper_ledger_account_id"), table_name="paper_ledger")
    op.drop_table("paper_ledger")
    op.drop_table("paper_fills")
    op.drop_index(op.f("ix_paper_orders_account_id"), table_name="paper_orders")
    op.drop_table("paper_orders")
    op.drop_index(op.f("ix_paper_events_account_id"), table_name="paper_events")
    op.drop_table("paper_events")
    op.drop_table("paper_risk")
    op.drop_index(
        "uq_paper_single_open",
        table_name="paper_positions",
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.drop_index(op.f("ix_paper_positions_account_id"), table_name="paper_positions")
    op.drop_table("paper_positions")
    op.drop_table("paper_days")

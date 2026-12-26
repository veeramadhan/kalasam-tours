"""Add provider metadata and normalized market observations."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_market_data"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("instruments", sa.Column("provider_key", sa.String(96)))
    op.add_column("instruments", sa.Column("underlying_key", sa.String(96)))
    op.add_column("instruments", sa.Column("expiry", sa.Date()))
    op.add_column("instruments", sa.Column("strike", sa.Numeric(18, 6)))
    op.add_column("instruments", sa.Column("option_side", sa.String(2)))
    op.add_column("instruments", sa.Column("synchronized_at", sa.DateTime(timezone=True)))
    op.create_unique_constraint("uq_instruments_provider_key", "instruments", ["provider_key"])
    op.create_index("ix_instruments_underlying_key", "instruments", ["underlying_key"])
    op.create_table(
        "market_observations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "instrument_id",
            sa.Uuid(),
            sa.ForeignKey("instruments.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("identity", sa.String(64), unique=True, nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True)),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("quality", sa.String(24), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
    )
    op.create_index(
        "ix_market_observations_lookup",
        "market_observations",
        ["instrument_id", "kind", "observed_at"],
    )


def downgrade():
    op.drop_table("market_observations")
    op.drop_index("ix_instruments_underlying_key", table_name="instruments")
    op.drop_constraint("uq_instruments_provider_key", "instruments", type_="unique")
    for column in (
        "synchronized_at",
        "option_side",
        "strike",
        "expiry",
        "underlying_key",
        "provider_key",
    ):
        op.drop_column("instruments", column)

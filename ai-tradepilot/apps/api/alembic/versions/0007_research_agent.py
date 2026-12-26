"""Persist research monitoring configuration and its scoped journal."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007_research_agent"
down_revision = "0006_local_market_analyst"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agent_state",
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("config", JSONB, nullable=False),
        sa.Column("runtime", JSONB, nullable=False),
        sa.Column("mode", sa.String(12), nullable=False),
        sa.Column("heartbeat", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "agent_records",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("key", sa.String(180), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("read", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("user_id", "kind", "key"),
    )
    op.create_index(
        "ix_agent_records_history", "agent_records", ["user_id", "kind", "created_at", "id"]
    )


def downgrade():
    op.drop_table("agent_records")
    op.drop_table("agent_state")

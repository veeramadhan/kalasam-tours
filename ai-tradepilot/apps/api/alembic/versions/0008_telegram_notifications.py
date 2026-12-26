"""Persist Telegram polling state and the notification outbox."""

import sqlalchemy as sa
from alembic import op

revision = "0008_telegram_notifications"
down_revision = "0007_research_agent"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "telegram_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("destination", sa.String(64), nullable=False),
        sa.Column("next_offset", sa.BigInteger()),
        sa.Column("last_update", sa.DateTime(timezone=True)),
        sa.Column("heartbeat", sa.DateTime(timezone=True)),
        sa.Column("poll_ok", sa.DateTime(timezone=True)),
        sa.Column("poll_error", sa.String(32)),
        sa.Column("last_command", sa.DateTime(timezone=True)),
        sa.Column("send_after", sa.DateTime(timezone=True)),
        sa.Column("last_health", sa.String(32)),
        sa.Column("health_reported", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "telegram_deliveries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("event_key", sa.String(240), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error", sa.String(32)),
        sa.UniqueConstraint("user_id", "event_key"),
    )
    op.create_index("ix_telegram_delivery_due", "telegram_deliveries", ["status", "available_at"])
    op.create_index(
        "ix_telegram_delivery_history", "telegram_deliveries", ["user_id", "created_at"]
    )


def downgrade():
    op.drop_table("telegram_deliveries")
    op.drop_table("telegram_state")

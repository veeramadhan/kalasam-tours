"""Add scheduled research evidence and shared login throttling."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009_scheduled_cloud"
down_revision = "0008_telegram_notifications"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "cloud_login_window",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("addresses", JSONB(), nullable=False),
    )
    op.create_table(
        "cloud_evidence",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("content", JSONB(), nullable=False),
    )


def downgrade():
    op.drop_table("cloud_evidence")
    op.drop_table("cloud_login_window")

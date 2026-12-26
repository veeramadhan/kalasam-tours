"""Add research-only ML datasets, model registry, evaluation and inference audit."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005_ml_signal_research"
down_revision = "0004_historical_research"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ml_datasets",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("coverage", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("feature_schema", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["job_id"], ["research_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_id"),
    )
    op.create_index(op.f("ix_ml_datasets_user_id"), "ml_datasets", ["user_id"], unique=False)
    op.create_table(
        "ml_job_logs",
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("message", sa.String(length=200), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["job_id"], ["research_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_ml_job_logs_job_id"), "ml_job_logs", ["job_id"], unique=False)
    op.create_table(
        "ml_models",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("algorithm", sa.String(length=16), nullable=False),
        sa.Column("symbol", sa.String(length=16), nullable=False),
        sa.Column("interval", sa.String(length=4), nullable=False),
        sa.Column("horizon", sa.Integer(), nullable=False),
        sa.Column("feature_schema", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("library_versions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("artifact", sa.Text(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["dataset_id"], ["ml_datasets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["job_id"], ["research_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("job_id", "algorithm", name="uq_ml_run_algorithm"),
    )
    op.create_index(op.f("ix_ml_models_user_id"), "ml_models", ["user_id"], unique=False)
    op.create_index(
        "uq_ml_approved_scope",
        "ml_models",
        ["user_id", "symbol", "interval", "horizon"],
        unique=True,
        postgresql_where=sa.text("status = 'approved'"),
    )
    op.create_table(
        "ml_approval_audit",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["model_id"], ["ml_models.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_ml_approval_audit_user_id"), "ml_approval_audit", ["user_id"], unique=False
    )
    op.create_table(
        "ml_evaluations",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["model_id"], ["ml_models.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("model_id"),
    )
    op.create_table(
        "ml_predictions",
        sa.Column("model_id", sa.Uuid(), nullable=False),
        sa.Column("candle_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("threshold_bps", sa.Integer(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["model_id"], ["ml_models.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "model_id", "candle_at", "threshold_bps", name="uq_ml_prediction_candle"
        ),
    )


def downgrade():
    op.drop_table("ml_predictions")
    op.drop_table("ml_evaluations")
    op.drop_index(op.f("ix_ml_approval_audit_user_id"), table_name="ml_approval_audit")
    op.drop_table("ml_approval_audit")
    op.drop_index(
        "uq_ml_approved_scope",
        table_name="ml_models",
        postgresql_where=sa.text("status = 'approved'"),
    )
    op.drop_index(op.f("ix_ml_models_user_id"), table_name="ml_models")
    op.drop_table("ml_models")
    op.drop_index(op.f("ix_ml_job_logs_job_id"), table_name="ml_job_logs")
    op.drop_table("ml_job_logs")
    op.drop_index(op.f("ix_ml_datasets_user_id"), table_name="ml_datasets")
    op.drop_table("ml_datasets")

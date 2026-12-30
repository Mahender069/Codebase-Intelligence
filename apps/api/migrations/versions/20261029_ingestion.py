"""Add repository-scoped ingestion jobs and AST chunk metadata.

Revision ID: 20261029_ingestion
Revises: 20241029_initial
Create Date: 2026-10-29 12:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "20261029_ingestion"
down_revision = "20241029_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "repositories",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("source_url", sa.String(length=1024), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("current_revision", sa.String(length=128), nullable=True),
        sa.Column("last_indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "source_url", name="uq_repositories_tenant_source"),
    )
    op.create_table(
        "ingestion_jobs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("repository_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("retry_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("revision", sa.String(length=128), nullable=True),
        sa.Column("counts", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'retrying', 'completed', 'failed')",
            name="ck_ingestion_jobs_status",
        ),
        sa.CheckConstraint("retry_count >= 0", name="ck_ingestion_jobs_retry_count"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_ingestion_jobs_status", "ingestion_jobs", ["status"])
    op.create_index("idx_ingestion_jobs_repository", "ingestion_jobs", ["repository_id"])

    op.add_column(
        "chunks",
        sa.Column("tenant_id", sa.String(length=36), server_default="legacy", nullable=False),
    )
    op.add_column("chunks", sa.Column("repository_id", sa.String(length=36), nullable=True))
    op.add_column("chunks", sa.Column("start_line", sa.Integer(), nullable=True))
    op.add_column("chunks", sa.Column("end_line", sa.Integer(), nullable=True))
    op.add_column("chunks", sa.Column("content_hash", sa.String(length=64), nullable=True))
    op.add_column("chunks", sa.Column("source_hash", sa.String(length=64), nullable=True))
    op.add_column("chunks", sa.Column("symbol", sa.String(length=160), nullable=True))
    op.add_column("chunks", sa.Column("parser", sa.String(length=64), nullable=True))
    op.add_column("chunks", sa.Column("chunker", sa.String(length=64), nullable=True))
    op.add_column("chunks", sa.Column("embedding_model", sa.String(length=128), nullable=True))
    op.add_column("chunks", sa.Column("embedding_dimensions", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_chunks_repository_id_repositories",
        "chunks",
        "repositories",
        ["repository_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("idx_chunks_repository_path", "chunks", ["repository_id", "file_path"])
    op.create_unique_constraint(
        "uq_chunks_repository_file_span_hash",
        "chunks",
        ["repository_id", "file_path", "content_hash", "start_line", "end_line"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_chunks_repository_file_span_hash", "chunks", type_="unique")
    op.drop_index("idx_chunks_repository_path", table_name="chunks")
    op.drop_constraint("fk_chunks_repository_id_repositories", "chunks", type_="foreignkey")
    for column in (
        "embedding_dimensions",
        "embedding_model",
        "chunker",
        "parser",
        "symbol",
        "source_hash",
        "content_hash",
        "end_line",
        "start_line",
        "repository_id",
        "tenant_id",
    ):
        op.drop_column("chunks", column)
    op.drop_index("idx_ingestion_jobs_repository", table_name="ingestion_jobs")
    op.drop_index("idx_ingestion_jobs_status", table_name="ingestion_jobs")
    op.drop_table("ingestion_jobs")
    op.drop_table("repositories")

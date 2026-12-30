"""Store public GitHub issues, pull requests, comments, commits and changed files.

Revision ID: 20261029_history
Revises: 20261029_graph
"""

import sqlalchemy as sa
from alembic import op

revision = "20261029_history"
down_revision = "20261029_graph"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "repositories",
        sa.Column("history_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "repositories",
        sa.Column("history_accessible", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.create_table(
        "repository_documents",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("repository_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.String(length=128), nullable=False),
        sa.Column("parent_source_id", sa.String(length=128), nullable=True),
        sa.Column("source_url", sa.String(length=2048), nullable=False),
        sa.Column("title", sa.String(length=1000), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("author", sa.String(length=128), nullable=True),
        sa.Column("source_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("visibility", sa.String(length=16), server_default="public", nullable=False),
        sa.Column("metadata", sa.JSON(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source_type IN ('issue', 'pull_request', 'issue_comment', "
            "'pull_request_comment', 'commit')",
            name="ck_repository_documents_source_type",
        ),
        sa.CheckConstraint("visibility = 'public'", name="ck_repository_documents_visibility"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "repository_id",
            "source_type",
            "source_id",
            name="uq_repository_documents_source",
        ),
    )
    op.create_index(
        "idx_repository_documents_repository_time",
        "repository_documents",
        ["repository_id", "source_type", "source_created_at"],
    )
    op.execute(
        "CREATE INDEX idx_repository_documents_content_fts ON repository_documents "
        "USING gin (to_tsvector('simple', coalesce(title, '') || ' ' || content))"
    )
    op.create_table(
        "repository_document_files",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("repository_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("file_path", sa.String(length=512), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("additions", sa.Integer(), server_default="0", nullable=False),
        sa.Column("deletions", sa.Integer(), server_default="0", nullable=False),
        sa.Column("changes", sa.Integer(), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(["document_id"], ["repository_documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", "file_path", name="uq_repository_document_file"),
    )
    op.create_index(
        "idx_repository_document_files_repository_path",
        "repository_document_files",
        ["repository_id", "file_path"],
    )


def downgrade() -> None:
    op.drop_index(
        "idx_repository_document_files_repository_path",
        table_name="repository_document_files",
    )
    op.drop_table("repository_document_files")
    op.execute("DROP INDEX IF EXISTS idx_repository_documents_content_fts")
    op.drop_index("idx_repository_documents_repository_time", table_name="repository_documents")
    op.drop_table("repository_documents")
    op.drop_column("repositories", "history_accessible")
    op.drop_column("repositories", "history_enabled")

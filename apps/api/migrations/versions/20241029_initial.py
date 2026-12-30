"""Initial schema

Revision ID: 20241029_initial
Revises:
Create Date: 2024-10-29 10:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "20241029_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    if not op.get_context().as_sql:
        bind = op.get_bind()
    else:
        bind = None
    if bind is not None and bind.scalar(sa.text("SELECT to_regclass('public.chunks')")) is not None:
        columns = {
            column["name"]: column
            for column in sa.inspect(bind).get_columns("chunks", schema="public")
        }
        required_columns = {
            "id",
            "content",
            "source_type",
            "file_path",
            "metadata",
            "created_at",
        }
        missing_columns = required_columns - columns.keys()
        if missing_columns:
            raise RuntimeError(
                "Existing public.chunks table is not compatible with the baseline migration; "
                f"missing columns: {', '.join(sorted(missing_columns))}"
            )

        if "uuid" in str(columns["id"]["type"]).lower():
            op.execute("ALTER TABLE chunks ALTER COLUMN id TYPE VARCHAR(36) USING id::text")
        source_type = bind.execute(
            sa.text(
                "SELECT data_type FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'chunks' "
                "AND column_name = 'source_type'"
            )
        ).scalar_one()
        if source_type == "USER-DEFINED":
            has_oversized_value = bind.scalar(
                sa.text("SELECT EXISTS (SELECT 1 FROM chunks WHERE length(source_type::text) > 32)")
            )
            if has_oversized_value:
                raise RuntimeError(
                    "Existing chunks.source_type contains values longer than VARCHAR(32)"
                )
            op.execute(
                "ALTER TABLE chunks ALTER COLUMN source_type "
                "TYPE VARCHAR(32) USING source_type::text"
            )

        op.execute("CREATE INDEX IF NOT EXISTS idx_chunks_source_type ON chunks (source_type)")
        op.execute("CREATE INDEX IF NOT EXISTS idx_chunks_file_path ON chunks (file_path)")
        return

    op.create_table(
        "chunks",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("file_path", sa.String(length=512), nullable=False),
        sa.Column("language", sa.String(length=64), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("repo_url", sa.String(length=1024), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.create_index("idx_chunks_source_type", "chunks", ["source_type"])
    op.create_index("idx_chunks_file_path", "chunks", ["file_path"])


def downgrade() -> None:
    if not op.get_context().as_sql:
        bind = op.get_bind()
    else:
        bind = None
    if bind is not None and bind.scalar(sa.text("SELECT to_regclass('public.chunks')")) is not None:
        columns = {
            column["name"] for column in sa.inspect(bind).get_columns("chunks", schema="public")
        }
        if {"embedding", "ts_content"} <= columns:
            return
    op.drop_index("idx_chunks_file_path", table_name="chunks")
    op.drop_index("idx_chunks_source_type", table_name="chunks")
    op.drop_table("chunks")

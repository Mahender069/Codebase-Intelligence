"""Persist AST-derived symbols and dependency edges.

Revision ID: 20261029_graph
Revises: 20261029_retrieval
"""

import sqlalchemy as sa
from alembic import op

revision = "20261029_graph"
down_revision = "20261029_retrieval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE repositories ADD COLUMN IF NOT EXISTS graph_version VARCHAR(32)")
    op.create_table(
        "graph_symbols",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("repository_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("file_path", sa.String(length=512), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("qualified_name", sa.String(length=512), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column(
            "extractor_version",
            sa.String(length=32),
            server_default=sa.text("'graph-v1'"),
            nullable=False,
        ),
        sa.Column("start_line", sa.Integer(), nullable=False),
        sa.Column("end_line", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "repository_id",
            "file_path",
            "qualified_name",
            "kind",
            "start_line",
            name="uq_graph_symbols_repository_file_name_line",
        ),
    )
    op.create_index(
        "idx_graph_symbols_repository_name",
        "graph_symbols",
        ["repository_id", "name"],
    )
    op.create_index(
        "idx_graph_symbols_repository_qualified",
        "graph_symbols",
        ["repository_id", "qualified_name"],
    )
    op.create_table(
        "graph_edges",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("repository_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("file_path", sa.String(length=512), nullable=False),
        sa.Column("source_symbol", sa.String(length=512), nullable=False),
        sa.Column("target_symbol", sa.String(length=512), nullable=False),
        sa.Column("edge_type", sa.String(length=16), nullable=False),
        sa.Column(
            "extractor_version",
            sa.String(length=32),
            server_default=sa.text("'graph-v1'"),
            nullable=False,
        ),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("edge_type IN ('call', 'import')", name="ck_graph_edges_type"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "repository_id",
            "file_path",
            "source_symbol",
            "target_symbol",
            "edge_type",
            "line_number",
            name="uq_graph_edges_repository_file_relation_line",
        ),
    )
    op.create_index(
        "idx_graph_edges_repository_target",
        "graph_edges",
        ["repository_id", "target_symbol", "edge_type"],
    )
    op.create_index(
        "idx_graph_edges_repository_source",
        "graph_edges",
        ["repository_id", "source_symbol", "edge_type"],
    )


def downgrade() -> None:
    op.drop_index("idx_graph_edges_repository_source", table_name="graph_edges")
    op.drop_index("idx_graph_edges_repository_target", table_name="graph_edges")
    op.drop_table("graph_edges")
    op.drop_index("idx_graph_symbols_repository_qualified", table_name="graph_symbols")
    op.drop_index("idx_graph_symbols_repository_name", table_name="graph_symbols")
    op.drop_table("graph_symbols")
    op.execute("ALTER TABLE repositories DROP COLUMN IF EXISTS graph_version")

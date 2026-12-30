"""Add model-aware dense retrieval and indexed PostgreSQL full-text search.

Revision ID: 20261029_retrieval
Revises: 20261029_ingestion
"""

from alembic import op

revision = "20261029_retrieval"
down_revision = "20261029_ingestion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("ALTER TABLE chunks ADD COLUMN IF NOT EXISTS embedding vector")
    op.execute("DROP INDEX IF EXISTS chunks_embedding_hnsw_idx")
    op.execute("DROP INDEX IF EXISTS idx_chunks_embedding_hnsw")
    op.execute("ALTER TABLE chunks ALTER COLUMN embedding TYPE vector USING embedding::vector")
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_chunks_embedding_768_hnsw "
        "ON chunks USING hnsw ((embedding::vector(768)) vector_cosine_ops) "
        "WHERE embedding IS NOT NULL AND embedding_dimensions = 768"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_chunks_embedding_1024_hnsw "
        "ON chunks USING hnsw ((embedding::vector(1024)) vector_cosine_ops) "
        "WHERE embedding IS NOT NULL AND embedding_dimensions = 1024"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_chunks_content_fts "
        "ON chunks USING gin (to_tsvector('simple', content))"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_chunks_content_trgm "
        "ON chunks USING gin (content gin_trgm_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_chunks_content_trgm")
    op.execute("DROP INDEX IF EXISTS idx_chunks_content_fts")
    op.execute("DROP INDEX IF EXISTS idx_chunks_embedding_1024_hnsw")
    op.execute("DROP INDEX IF EXISTS idx_chunks_embedding_768_hnsw")

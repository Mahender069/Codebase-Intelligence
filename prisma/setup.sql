CREATE EXTENSION IF NOT EXISTS vector;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'sourcetype') THEN
    CREATE TYPE "SourceType" AS ENUM ('CODE', 'ISSUE', 'DOC');
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS chunks (
  id UUID PRIMARY KEY,
  content TEXT NOT NULL,
  embedding vector(1024),
  ts_content TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
  source_type "SourceType" NOT NULL,
  file_path TEXT NOT NULL,
  repo_url TEXT,
  language TEXT,
  metadata JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS chunks_ts_content_idx
  ON chunks USING GIN (ts_content);

CREATE INDEX IF NOT EXISTS chunks_source_file_idx
  ON chunks (source_type, file_path);

ALTER TABLE chunks ADD COLUMN IF NOT EXISTS repo_url TEXT;

CREATE INDEX IF NOT EXISTS chunks_repo_url_idx
  ON chunks (repo_url);

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw_idx
  ON chunks USING hnsw (embedding vector_cosine_ops);

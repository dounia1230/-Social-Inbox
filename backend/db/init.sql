-- Runs once, when the PostgreSQL volume is created.
-- pgvector is needed by the draft-service (FAQ embeddings, phase 5).
-- Each service creates its own schema at start-up (see common/db.py: init_db).
CREATE EXTENSION IF NOT EXISTS vector;

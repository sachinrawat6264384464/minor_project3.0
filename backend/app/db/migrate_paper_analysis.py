import logging
from sqlalchemy import text
from app.db.session import engine
from app.core.config import settings

logger = logging.getLogger("researchgap.migration.analysis")


def run_paper_analysis_migration() -> dict:
    """
    Idempotent migration creating the 'paper_analyses' table and indexes for Phase 1
    structured research extraction. Supports both PostgreSQL (JSONB + GIN) and SQLite.
    """
    is_sqlite = settings.DATABASE_URL.startswith("sqlite")
    stats = {
        "status": "success",
        "dialect": "sqlite" if is_sqlite else "postgresql",
        "table_created": False,
        "indexes_created": False,
    }

    with engine.connect() as conn:
        trans = conn.begin()
        try:
            if is_sqlite:
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS paper_analyses (
                        id VARCHAR PRIMARY KEY,
                        paper_id VARCHAR NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                        project_id VARCHAR NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        status VARCHAR NOT NULL DEFAULT 'NOT_STARTED',
                        extraction_version VARCHAR NOT NULL DEFAULT '1.0',
                        version_number INTEGER NOT NULL DEFAULT 1,
                        is_active BOOLEAN NOT NULL DEFAULT 0,
                        provider_used VARCHAR,
                        model_used VARCHAR,
                        extraction_data JSON,
                        error_message TEXT,
                        created_at DATETIME,
                        updated_at DATETIME
                    );
                """))
            else:
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS paper_analyses (
                        id VARCHAR PRIMARY KEY,
                        paper_id VARCHAR NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                        project_id VARCHAR NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        status VARCHAR NOT NULL DEFAULT 'NOT_STARTED',
                        extraction_version VARCHAR NOT NULL DEFAULT '1.0',
                        version_number INTEGER NOT NULL DEFAULT 1,
                        is_active BOOLEAN NOT NULL DEFAULT FALSE,
                        provider_used VARCHAR,
                        model_used VARCHAR,
                        extraction_data JSONB,
                        error_message TEXT,
                        created_at TIMESTAMPTZ DEFAULT NOW(),
                        updated_at TIMESTAMPTZ DEFAULT NOW()
                    );
                """))
            stats["table_created"] = True

            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_paper_analyses_paper_id ON paper_analyses (paper_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_paper_analyses_project_id ON paper_analyses (project_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_paper_analyses_status ON paper_analyses (status);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_paper_analyses_active ON paper_analyses (paper_id, is_active);"))

            if not is_sqlite:
                conn.execute(text("""
                    CREATE INDEX IF NOT EXISTS idx_paper_analyses_data_gin
                    ON paper_analyses USING gin (extraction_data);
                """))

            stats["indexes_created"] = True
            trans.commit()
            return stats
        except Exception as e:
            trans.rollback()
            logger.error("PaperAnalysis migration failed: %s", e)
            raise e


def rollback_paper_analysis_migration() -> dict:
    """Safely drops paper_analyses indexes and table."""
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            conn.execute(text("DROP INDEX IF EXISTS idx_paper_analyses_data_gin;"))
            conn.execute(text("DROP INDEX IF EXISTS idx_paper_analyses_active;"))
            conn.execute(text("DROP INDEX IF EXISTS idx_paper_analyses_status;"))
            conn.execute(text("DROP INDEX IF EXISTS idx_paper_analyses_project_id;"))
            conn.execute(text("DROP INDEX IF EXISTS idx_paper_analyses_paper_id;"))
            conn.execute(text("DROP TABLE IF EXISTS paper_analyses;"))
            trans.commit()
            return {"status": "rolled_back"}
        except Exception as e:
            trans.rollback()
            raise e


if __name__ == "__main__":
    print("PaperAnalysis migration result:", run_paper_analysis_migration())

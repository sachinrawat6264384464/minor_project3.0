import logging
from sqlalchemy import text
from app.core.config import settings
from app.db.session import engine

logger = logging.getLogger("researchlens.migration.uploads")


def run_uploaded_files_migration() -> dict:
    """Idempotently create the uploaded_files table and indexes for staged PDF/DOCX uploads."""
    is_sqlite = settings.DATABASE_URL.startswith("sqlite")
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            if is_sqlite:
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS uploaded_files (
                        id VARCHAR PRIMARY KEY,
                        project_id VARCHAR NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        user_id VARCHAR NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        paper_id VARCHAR REFERENCES papers(id) ON DELETE SET NULL,
                        filename VARCHAR NOT NULL,
                        title VARCHAR NOT NULL,
                        notes TEXT,
                        file_type VARCHAR NOT NULL,
                        mime_type VARCHAR,
                        file_size INTEGER DEFAULT 0,
                        file_hash VARCHAR,
                        storage_path VARCHAR NOT NULL,
                        status VARCHAR NOT NULL DEFAULT 'UPLOADED',
                        error_message TEXT,
                        chunks_count INTEGER DEFAULT 0,
                        created_at DATETIME,
                        updated_at DATETIME
                    );
                """))
            else:
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS uploaded_files (
                        id VARCHAR PRIMARY KEY,
                        project_id VARCHAR NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        user_id VARCHAR NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        paper_id VARCHAR REFERENCES papers(id) ON DELETE SET NULL,
                        filename VARCHAR NOT NULL,
                        title VARCHAR NOT NULL,
                        notes TEXT,
                        file_type VARCHAR NOT NULL,
                        mime_type VARCHAR,
                        file_size INTEGER DEFAULT 0,
                        file_hash VARCHAR,
                        storage_path VARCHAR NOT NULL,
                        status VARCHAR NOT NULL DEFAULT 'UPLOADED',
                        error_message TEXT,
                        chunks_count INTEGER DEFAULT 0,
                        created_at TIMESTAMPTZ DEFAULT NOW(),
                        updated_at TIMESTAMPTZ DEFAULT NOW()
                    );
                """))

            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_uploaded_files_project_id ON uploaded_files (project_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_uploaded_files_user_id ON uploaded_files (user_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_uploaded_files_paper_id ON uploaded_files (paper_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_uploaded_files_file_hash ON uploaded_files (file_hash);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_uploaded_files_status ON uploaded_files (status);"))
            trans.commit()
            return {"status": "success", "dialect": "sqlite" if is_sqlite else "postgresql"}
        except Exception as e:
            trans.rollback()
            logger.error("uploaded_files migration failed: %s", e)
            raise


if __name__ == "__main__":
    print(run_uploaded_files_migration())

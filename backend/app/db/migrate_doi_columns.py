import logging
from sqlalchemy import text
from app.db.session import engine
from app.core.config import settings

logger = logging.getLogger("researchlens.migration.doi")

DOI_COLUMNS = [
    ("publisher", "VARCHAR"),
    ("journal_name", "VARCHAR"),
    ("publication_year", "INTEGER"),
    ("landing_page_url", "VARCHAR"),
    ("open_access_status", "VARCHAR"),
    ("verification_status", "VARCHAR"),
    ("metadata_source", "VARCHAR"),
    ("doi_metadata", "JSON"),
    ("updated_at", "TIMESTAMPTZ" if not settings.DATABASE_URL.startswith("sqlite") else "DATETIME"),
]


def run_doi_columns_migration() -> dict:
    """
    Idempotently extend the existing 'papers' table with DOI metadata, verification,
    and Open Access tracking columns while preserving all existing paper records.
    """
    is_sqlite = settings.DATABASE_URL.startswith("sqlite")
    added = []

    with engine.connect() as conn:
        trans = conn.begin()
        try:
            if is_sqlite:
                existing_cols = {
                    row[1]
                    for row in conn.execute(text("PRAGMA table_info(papers);")).fetchall()
                }
                if existing_cols:
                    for col_name, col_type in DOI_COLUMNS:
                        if col_name not in existing_cols:
                            conn.execute(text(f"ALTER TABLE papers ADD COLUMN {col_name} {col_type};"))
                            added.append(col_name)
                    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_papers_project_doi ON papers (project_id, doi);"))
            else:
                for col_name, col_type in DOI_COLUMNS:
                    pg_type = "JSONB" if col_type == "JSON" else col_type
                    conn.execute(text(f"ALTER TABLE papers ADD COLUMN IF NOT EXISTS {col_name} {pg_type};"))
                    added.append(col_name)
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_papers_project_doi ON papers (project_id, doi);"))
                conn.execute(text("""
                    UPDATE papers
                    SET journal_name = COALESCE(journal_name, venue),
                        publication_year = COALESCE(publication_year, year),
                        landing_page_url = COALESCE(landing_page_url, source_url)
                    WHERE (journal_name IS NULL AND venue IS NOT NULL)
                       OR (publication_year IS NULL AND year IS NOT NULL)
                       OR (landing_page_url IS NULL AND source_url IS NOT NULL);
                """))
            trans.commit()
            return {"status": "success", "dialect": "sqlite" if is_sqlite else "postgresql", "columns_ensured": len(added)}
        except Exception as e:
            trans.rollback()
            logger.error("DOI columns migration failed: %s", e)
            raise


if __name__ == "__main__":
    print(run_doi_columns_migration())

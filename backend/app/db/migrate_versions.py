"""
Idempotent database migration for Layer 8: Version-Aware Temporal RAG.

Safe for both PostgreSQL (Neon) and SQLite:
1. Creates `paper_versions` and `version_changes` tables if missing.
2. Adds version columns to `papers`, `document_chunks`, and `conversations`.
3. Creates performance indexes on `paper_id`, `version_id`, `status`, and effective dates.
4. Safely backfills existing papers & chunks into `v1` without modifying embeddings or deleting data.
"""
import hashlib
import uuid
from datetime import datetime, timezone
from sqlalchemy import text
from app.db.session import engine
from app.core.config import settings


def _table_exists(conn, table_name: str, is_sqlite: bool) -> bool:
    if is_sqlite:
        row = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name=:t"),
            {"t": table_name},
        ).fetchone()
        return row is not None
    row = conn.execute(
        text(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_name = :t"
        ),
        {"t": table_name},
    ).fetchone()
    return row is not None


def _get_columns(conn, table_name: str, is_sqlite: bool) -> set[str]:
    if is_sqlite:
        rows = conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
        return {r[1] for r in rows}
    rows = conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = :t"
        ),
        {"t": table_name},
    ).fetchall()
    return {r[0] for r in rows}


def run_versions_migration() -> None:
    """Create and backfill Layer 8 temporal version tables and columns."""
    is_sqlite = settings.DATABASE_URL.startswith("sqlite")
    json_type = "JSON"

    with engine.begin() as conn:
        # 1. paper_versions table
        if not _table_exists(conn, "paper_versions", is_sqlite):
            conn.execute(
                text(
                    f"""
                    CREATE TABLE paper_versions (
                        id VARCHAR(36) PRIMARY KEY,
                        paper_id VARCHAR(36) NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                        project_id VARCHAR(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        version_number INTEGER NOT NULL DEFAULT 1,
                        version_label VARCHAR(100) NOT NULL DEFAULT 'v1',
                        version_type VARCHAR(100) NOT NULL DEFAULT 'Original',
                        publication_status VARCHAR(100) NOT NULL DEFAULT 'Published Version',
                        uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        published_at TIMESTAMP NULL,
                        effective_from TIMESTAMP NULL,
                        effective_to TIMESTAMP NULL,
                        is_latest BOOLEAN NOT NULL DEFAULT TRUE,
                        is_active BOOLEAN NOT NULL DEFAULT TRUE,
                        status VARCHAR(50) NOT NULL DEFAULT 'STAGING',
                        file_hash VARCHAR(64) NULL,
                        local_file_path VARCHAR(1000) NULL,
                        source_file_id VARCHAR(36) NULL,
                        embedding_model VARCHAR(120) NULL,
                        chunks_count INTEGER NOT NULL DEFAULT 0,
                        reused_chunks_count INTEGER NOT NULL DEFAULT 0,
                        page_count INTEGER NOT NULL DEFAULT 0,
                        error_message TEXT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        CONSTRAINT uq_paper_version_number UNIQUE (paper_id, version_number)
                    )
                    """
                )
            )

        # 2. version_changes table
        if not _table_exists(conn, "version_changes", is_sqlite):
            conn.execute(
                text(
                    f"""
                    CREATE TABLE version_changes (
                        id VARCHAR(36) PRIMARY KEY,
                        paper_id VARCHAR(36) NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
                        project_id VARCHAR(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        old_version_id VARCHAR(36) NOT NULL REFERENCES paper_versions(id) ON DELETE CASCADE,
                        new_version_id VARCHAR(36) NOT NULL REFERENCES paper_versions(id) ON DELETE CASCADE,
                        change_type VARCHAR(60) NOT NULL,
                        old_chunk_id VARCHAR(36) NULL,
                        new_chunk_id VARCHAR(36) NULL,
                        old_page INTEGER NULL,
                        new_page INTEGER NULL,
                        section_name VARCHAR(255) NULL,
                        old_content TEXT NULL,
                        new_content TEXT NULL,
                        change_summary TEXT NULL,
                        numeric_changes {json_type} NULL,
                        conflict_detail {json_type} NULL,
                        detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )

        # 3. Extend papers
        if _table_exists(conn, "papers", is_sqlite):
            paper_cols = _get_columns(conn, "papers", is_sqlite)
            if "document_type" not in paper_cols:
                conn.execute(
                    text("ALTER TABLE papers ADD COLUMN document_type VARCHAR(100) DEFAULT 'research_paper'")
                )
            if "current_version_id" not in paper_cols:
                conn.execute(
                    text("ALTER TABLE papers ADD COLUMN current_version_id VARCHAR(36)")
                )

        # 4. Extend document_chunks
        if _table_exists(conn, "document_chunks", is_sqlite):
            chunk_cols = _get_columns(conn, "document_chunks", is_sqlite)
            if "version_id" not in chunk_cols:
                conn.execute(
                    text("ALTER TABLE document_chunks ADD COLUMN version_id VARCHAR(36)")
                )
            if "content_hash" not in chunk_cols:
                conn.execute(
                    text("ALTER TABLE document_chunks ADD COLUMN content_hash VARCHAR(64)")
                )
            if "embedding_model" not in chunk_cols:
                conn.execute(
                    text("ALTER TABLE document_chunks ADD COLUMN embedding_model VARCHAR(120)")
                )
            if "is_active" not in chunk_cols:
                conn.execute(
                    text("ALTER TABLE document_chunks ADD COLUMN is_active BOOLEAN DEFAULT TRUE")
                )

        # 5. Extend conversations
        if _table_exists(conn, "conversations", is_sqlite):
            conv_cols = _get_columns(conn, "conversations", is_sqlite)
            if "version_context" not in conv_cols:
                conn.execute(
                    text(f"ALTER TABLE conversations ADD COLUMN version_context {json_type}")
                )

        # 6. Indexes
        index_statements = [
            "CREATE INDEX IF NOT EXISTS ix_paper_versions_paper_id ON paper_versions (paper_id)",
            "CREATE INDEX IF NOT EXISTS ix_paper_versions_project_id ON paper_versions (project_id)",
            "CREATE INDEX IF NOT EXISTS ix_paper_versions_status ON paper_versions (status)",
            "CREATE INDEX IF NOT EXISTS ix_paper_versions_effective_from ON paper_versions (effective_from)",
            "CREATE INDEX IF NOT EXISTS ix_paper_versions_effective_to ON paper_versions (effective_to)",
            "CREATE INDEX IF NOT EXISTS idx_paper_versions_lookup ON paper_versions (paper_id, is_active, is_latest, status)",
            "CREATE INDEX IF NOT EXISTS ix_version_changes_paper_id ON version_changes (paper_id)",
            "CREATE INDEX IF NOT EXISTS idx_version_changes_pair ON version_changes (old_version_id, new_version_id)",
            "CREATE INDEX IF NOT EXISTS ix_document_chunks_version_id ON document_chunks (version_id)",
            "CREATE INDEX IF NOT EXISTS idx_document_chunks_version_idx ON document_chunks (paper_id, version_id, is_active)",
            "CREATE INDEX IF NOT EXISTS ix_papers_current_version_id ON papers (current_version_id)",
        ]
        for stmt in index_statements:
            conn.execute(text(stmt))

        # 7. Safe additive backfill for existing indexed papers lacking PaperVersion v1
        if _table_exists(conn, "papers", is_sqlite) and _table_exists(conn, "document_chunks", is_sqlite):
            existing_papers = conn.execute(
                text(
                    "SELECT p.id, p.project_id, p.file_hash, p.local_file_path, p.ingestion_status, p.created_at, p.current_version_id "
                    "FROM papers p "
                    "WHERE NOT EXISTS (SELECT 1 FROM paper_versions pv WHERE pv.paper_id = p.id)"
                )
            ).fetchall()

            for row in existing_papers:
                paper_id, project_id, file_hash, local_file_path, p_status, created_at, curr_vid = row
                chunk_stats = conn.execute(
                    text(
                        "SELECT COUNT(*), MAX(page_number) FROM document_chunks WHERE paper_id = :pid"
                    ),
                    {"pid": paper_id},
                ).fetchone()
                chunks_count = int(chunk_stats[0] or 0)
                max_page = int(chunk_stats[1] or 0)

                ver_id = curr_vid or str(uuid.uuid4())
                ver_status = "INDEXED" if (p_status == "INDEXED" or chunks_count > 0) else (p_status or "PENDING")
                eff_from = created_at or datetime.now(timezone.utc).replace(tzinfo=None)

                conn.execute(
                    text(
                        """
                        INSERT INTO paper_versions (
                            id, paper_id, project_id, version_number, version_label,
                            version_type, publication_status, uploaded_at, effective_from,
                            is_latest, is_active, status, file_hash, local_file_path,
                            embedding_model, chunks_count, reused_chunks_count, page_count, created_at
                        ) VALUES (
                            :id, :paper_id, :project_id, 1, 'v1',
                            'Original', 'Published Version', :eff_from, :eff_from,
                            TRUE, TRUE, :status, :file_hash, :local_file_path,
                            :embedding_model, :chunks_count, 0, :page_count, :eff_from
                        )
                        """
                    ),
                    {
                        "id": ver_id,
                        "paper_id": paper_id,
                        "project_id": project_id,
                        "eff_from": eff_from,
                        "status": ver_status,
                        "file_hash": file_hash,
                        "local_file_path": local_file_path,
                        "embedding_model": settings.EMBEDDING_MODEL_NAME,
                        "chunks_count": chunks_count,
                        "page_count": max_page,
                    },
                )
                conn.execute(
                    text("UPDATE papers SET current_version_id = :vid WHERE id = :pid AND current_version_id IS NULL"),
                    {"vid": ver_id, "pid": paper_id},
                )
                conn.execute(
                    text(
                        "UPDATE document_chunks SET version_id = :vid, is_active = TRUE, "
                        "embedding_model = COALESCE(embedding_model, :emodel) "
                        "WHERE paper_id = :pid AND version_id IS NULL"
                    ),
                    {"vid": ver_id, "pid": paper_id, "emodel": settings.EMBEDDING_MODEL_NAME},
                )

            # Backfill missing content_hash for any existing chunks
            null_hash_chunks = conn.execute(
                text("SELECT id, content FROM document_chunks WHERE content_hash IS NULL LIMIT 5000")
            ).fetchall()
            for cid, ctext in null_hash_chunks:
                norm = " ".join((ctext or "").split())
                chash = hashlib.sha256(norm.encode("utf-8")).hexdigest()
                conn.execute(
                    text("UPDATE document_chunks SET content_hash = :h WHERE id = :cid"),
                    {"h": chash, "cid": cid},
                )

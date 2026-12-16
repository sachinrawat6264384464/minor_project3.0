import logging
from sqlalchemy import text
from app.db.session import engine

logger = logging.getLogger("researchlens.migration.btree")

BTREE_INDEX_STATEMENTS = [
    ("ix_projects_user_id", "CREATE INDEX IF NOT EXISTS ix_projects_user_id ON projects (user_id);"),
    ("ix_papers_project_id", "CREATE INDEX IF NOT EXISTS ix_papers_project_id ON papers (project_id);"),
    ("ix_papers_ingestion_status", "CREATE INDEX IF NOT EXISTS ix_papers_ingestion_status ON papers (ingestion_status);"),
    ("ix_document_chunks_paper_id", "CREATE INDEX IF NOT EXISTS ix_document_chunks_paper_id ON document_chunks (paper_id);"),
    ("ix_document_chunks_project_id", "CREATE INDEX IF NOT EXISTS ix_document_chunks_project_id ON document_chunks (project_id);"),
    (
        "idx_document_chunks_project_paper_idx",
        "CREATE INDEX IF NOT EXISTS idx_document_chunks_project_paper_idx ON document_chunks (project_id, paper_id, chunk_index);",
    ),
    ("ix_conversations_project_id", "CREATE INDEX IF NOT EXISTS ix_conversations_project_id ON conversations (project_id);"),
    ("ix_messages_conversation_id", "CREATE INDEX IF NOT EXISTS ix_messages_conversation_id ON messages (conversation_id);"),
    (
        "idx_messages_conv_created",
        "CREATE INDEX IF NOT EXISTS idx_messages_conv_created ON messages (conversation_id, created_at);",
    ),
    ("ix_research_gap_analyses_project_id", "CREATE INDEX IF NOT EXISTS ix_research_gap_analyses_project_id ON research_gap_analyses (project_id);"),
    ("ix_candidate_gaps_analysis_id", "CREATE INDEX IF NOT EXISTS ix_candidate_gaps_analysis_id ON candidate_gaps (analysis_id);"),
    ("ix_gap_evidence_candidate_gap_id", "CREATE INDEX IF NOT EXISTS ix_gap_evidence_candidate_gap_id ON gap_evidence (candidate_gap_id);"),
    ("ix_gap_evidence_paper_id", "CREATE INDEX IF NOT EXISTS ix_gap_evidence_paper_id ON gap_evidence (paper_id);"),
    ("ix_graph_entities_project_id", "CREATE INDEX IF NOT EXISTS ix_graph_entities_project_id ON graph_entities (project_id);"),
    (
        "idx_graph_entities_project_type",
        "CREATE INDEX IF NOT EXISTS idx_graph_entities_project_type ON graph_entities (project_id, entity_type);",
    ),
    ("ix_graph_relationships_project_id", "CREATE INDEX IF NOT EXISTS ix_graph_relationships_project_id ON graph_relationships (project_id);"),
    ("ix_graph_relationships_source_id", "CREATE INDEX IF NOT EXISTS ix_graph_relationships_source_id ON graph_relationships (source_id);"),
    ("ix_graph_relationships_target_id", "CREATE INDEX IF NOT EXISTS ix_graph_relationships_target_id ON graph_relationships (target_id);"),
    ("ix_reports_project_id", "CREATE INDEX IF NOT EXISTS ix_reports_project_id ON reports (project_id);"),
]


def run_btree_index_migration() -> dict:
    """
    Idempotently create missing B-tree and composite indexes on existing tables
    across PostgreSQL/Neon and SQLite without locking or altering table data.
    """
    applied = []
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            for idx_name, sql in BTREE_INDEX_STATEMENTS:
                conn.execute(text(sql))
                applied.append(idx_name)
            trans.commit()
            return {"status": "success", "indexes_ensured": len(applied), "indexes": applied}
        except Exception as e:
            trans.rollback()
            logger.error("B-tree index migration failed: %s", e)
            raise


if __name__ == "__main__":
    print(run_btree_index_migration())

# 06 — Database Schema & Data Models

ResearchLens.ai runs on **Neon Serverless PostgreSQL** (with `pgvector` and English Full-Text Search GIN indexes) in production/integration setups and supports **SQLite** transparently via SQLAlchemy `Base.metadata` and JSON/JSONB dialect variants.

---

## 1. Entity Relationship Diagram

```mermaid
erDiagram
    USERS ||--o{ PROJECTS : owns
    PROJECTS ||--o{ PAPERS : contains
    PROJECTS ||--o{ CONVERSATIONS : tracks
    PROJECTS ||--o{ RESEARCH_GAP_ANALYSES : runs
    PROJECTS ||--o{ REPORTS : generates
    PROJECTS ||--o{ GRAPH_ENTITIES : scaffolds

    PAPERS ||--o{ PAPER_SECTIONS : splits_into
    PAPERS ||--o{ DOCUMENT_CHUNKS : chunks_into
    PAPERS ||--o{ PAPER_ANALYSES : extracts_to
    PAPERS ||--o{ GAP_EVIDENCE : cited_by_nullable

    CONVERSATIONS ||--o{ MESSAGES : stores
    RESEARCH_GAP_ANALYSES ||--o{ CANDIDATE_GAPS : produces
    CANDIDATE_GAPS ||--o{ GAP_EVIDENCE : backed_by

    GRAPH_ENTITIES ||--o{ GRAPH_RELATIONSHIPS : source
    GRAPH_ENTITIES ||--o{ GRAPH_RELATIONSHIPS : target
```

*Explanation:* All core tenant resources roll up to `USERS -> PROJECTS` with `cascade="all, delete-orphan"`. Phase 1 adds versioned `PAPER_ANALYSES` linked to `PAPERS` and `PROJECTS` (`ondelete="CASCADE"`), referencing chunk IDs inside `extraction_data` JSONB. `GRAPH_ENTITIES` and `GRAPH_RELATIONSHIPS` are unused schema placeholders.

---

## 2. Verified Database Tables Inventory

All **14 tables** declared across `backend/app/models/*.py` and migrations (`migrate_vector_fts.py`, `migrate_paper_analysis.py`):

| Table | Purpose | Important Fields | Relationships & Cascade Rules |
|---|---|---|---|
| `users` | Authenticated researchers & lockout tracking | `id` (UUID PK), `email` (uniq, idx), `username` (uniq, idx), `hashed_password`, `full_name`, `role`, `is_active`, `failed_login_attempts`, `locked_until` | One-to-many -> `projects` (`delete-orphan`) |
| `projects` | Multi-tenant research workspaces | `id` (PK), `user_id` (FK `users.id`), `title`, `description`, `research_topic`, `primary_question`, `created_at`, `updated_at` | Belongs to `users`; cascade delete to `papers`, `conversations`, `research_gap_analyses`, `reports` |
| `papers` | Uploaded/discovered literature metadata | `id` (PK), `project_id` (FK `projects.id`), `doi` (idx), `title` (idx), `abstract`, `authors` (JSON), `year` (idx), `venue`, `file_hash` (idx), `local_file_path`, `ingestion_status`, `extracted_findings` (JSON) | Belongs to `projects`; cascade delete to `paper_sections`, `document_chunks`, `paper_analyses` |
| `paper_sections` | Parsed layout sections with page spans | `id` (PK), `paper_id` (FK `papers.id`), `section_name`, `start_page`, `end_page`, `content` (truncated `<=50,000` chars) | Belongs to `papers` |
| `paper_analyses` | Phase 1 versioned 9-field structured extractions | `id` (PK), `paper_id` (FK `papers.id` CASCADE, idx), `project_id` (FK `projects.id` CASCADE, idx), `status` (idx), `extraction_version`, `version_number`, `is_active` (idx), `provider_used`, `model_used`, `extraction_data` (`JSONB` on Postgres / `JSON` on SQLite), `error_message` | Belongs to `papers` and `projects` (`version_number` + `is_active` support safe re-extraction) |
| `document_chunks` | Indexed retrieval passages & vectors | `id` (PK), `paper_id` (FK `papers.id`), `project_id` (FK `projects.id`), `chunk_index`, `content`, `section_name`, `page_number`, `embedding` (JSON), `embedding_vec` (`vector(384)` on Postgres), `tsv_content` (`tsvector` SQL col), `parent_id` *(unused, `None`)*, `chunk_metadata` (JSON) | Belongs to `papers` & `projects` |
| `conversations` | Project-scoped chat threads | `id` (PK), `project_id` (FK `projects.id`), `title`, `created_at` | Belongs to `projects`; cascade -> `messages` |
| `messages` | User/assistant turns with grounded citations | `id` (PK), `conversation_id` (FK `conversations.id`), `role`, `content`, `citations` (JSON list), `created_at` | Belongs to `conversations` |
| `research_gap_analyses` | Gap analysis run status records | `id` (PK), `project_id` (FK `projects.id`), `topic`, `status`, `progress`, `summary`, `created_at` | Belongs to `projects`; cascade -> `candidate_gaps` |
| `candidate_gaps` | Candidate gaps generated per run *(currently mocked templates)* | `id` (PK), `analysis_id` (FK `research_gap_analyses.id`), `title`, `category`, `description`, `confidence_score`, `evidence_strength`, `potential_question`, `suggested_experiment` | Belongs to `research_gap_analyses`; cascade -> `gap_evidence` |
| `gap_evidence` | Evidence rows linked to candidate gaps | `id` (PK), `candidate_gap_id` (FK `candidate_gaps.id`), `paper_id` (nullable FK `papers.id`), `paper_title`, `page_number`, `excerpt`, `evidence_type`, `is_explicit` | Belongs to `candidate_gaps` (`paper_id` currently unset by mock generator) |
| `reports` | Persisted Markdown literature reports | `id` (PK), `project_id` (FK `projects.id`), `title`, `report_type`, `content_markdown`, `file_path` *(unused)*, `metadata_json` (JSON) | Belongs to `projects` |
| `graph_entities` | **Unused** KG node scaffold | `id` (PK), `project_id` (FK `projects.id`), `name` (idx), `entity_type`, `attributes` (JSON) | Zero runtime callers |
| `graph_relationships` | **Unused** KG edge scaffold | `id` (PK), `project_id` (FK `projects.id`), `source_id` / `target_id` (FK `graph_entities.id`), `relation_type`, `confidence` | Zero runtime callers |

---

## 3. PostgreSQL Extensions, Indexes & Migrations

Although `alembic` is listed in `requirements.txt`, runtime schema evolution uses two idempotent Python/SQL migrations invoked automatically on startup in `backend/app/db/init_db.py`:

1. **`backend/app/db/migrate_vector_fts.py`** (PostgreSQL only; skipped on SQLite):
   - Enables `CREATE EXTENSION IF NOT EXISTS vector;` (`pgvector`).
   - Adds `embedding_vec vector(384)` to `document_chunks` and backfills from JSON `embedding`.
   - Creates HNSW cosine similarity index:
     `idx_document_chunks_embedding_hnsw` USING `hnsw (embedding_vec vector_cosine_ops) WITH (m = 16, ef_construction = 64)`.
   - Creates `tsv_content tsvector` column, trigger function `document_chunks_tsv_trigger()` (`trg_document_chunks_tsv` updating on `INSERT OR UPDATE OF content, section_name`), and GIN index `idx_document_chunks_tsv` USING `gin (tsv_content)`.
   - Provides `rollback_migration()` dropping indexes/triggers/columns safely.

2. **`backend/app/db/migrate_paper_analysis.py`** (PostgreSQL & SQLite):
   - Creates `paper_analyses` (`JSONB` on Postgres, `JSON` on SQLite) with `ON DELETE CASCADE` foreign keys.
   - Creates B-tree indexes: `idx_paper_analyses_paper_id`, `idx_paper_analyses_project_id`, `idx_paper_analyses_status`, and composite `idx_paper_analyses_active (paper_id, is_active)`.
   - On PostgreSQL, creates GIN index `idx_paper_analyses_data_gin` on `extraction_data` (`JSONB`) for fast field-level JSON querying in future phases.
   - Provides `rollback_paper_analysis_migration()`.

3. **`backend/app/db/init_db.py` Schema Patch & Seeding:**
   - Runs `migrate_vector_fts` (Postgres), `Base.metadata.create_all`, `migrate_paper_analysis`, and `ALTER TABLE users ADD COLUMN IF NOT EXISTS ...` for Postgres user columns (`username`, `role`, `failed_login_attempts`, `locked_until`).
   - Seeds default demo account `scholar@example.com` **only** when `settings.DEMO_MODE` is `True`.

---

## 4. Database Session & Pooling Strategy

Configured in `backend/app/db/session.py`:
- **Connection URL Normalization:** Rewrites `postgres://` or `postgresql://` prefixes to `postgresql+psycopg2://`.
- **PostgreSQL Pooling:** Uses `pool_pre_ping=True` and `pool_recycle=300` (5 minutes) to prevent stale Neon serverless SSL connections across normal requests.
- **Background Task Safety:** Request endpoints use FastAPI `Depends(get_db)`, whereas background workers (`process_and_index_paper_background`, `run_extraction_background`) explicitly create and close `SessionLocal()` inside `try/finally` blocks.

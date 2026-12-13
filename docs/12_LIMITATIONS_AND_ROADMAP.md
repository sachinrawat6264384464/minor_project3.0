# 12 — Current Limitations & Future Roadmap

## Part A: Verified Current Limitations & Technical Risks

Every limitation listed below was observed directly in source inspection or empirical test runs:

### 1. Mocked or Incomplete Downstream Intelligence Modules
- **Research Gap Analysis (`MOCKED`):** `ResearchGapEngine` (`backend/app/services/gap_analysis.py`) does not use `llm_service`, `PaperAnalysis`, or `DocumentChunk`; it inserts 3 templated placeholder gaps with synthetic page numbers (`"7"`, `"12"`). The frontend Counter-Evidence tab ignores `counterEv` and displays a static green message.
- **Knowledge Graph (`MOCKED`):** `GraphEntity` and `GraphRelationship` ORM tables are unused; `/api/v1/graph/project/{project_id}` returns a hardcoded `"Hybrid RAG / Vector Search"` node for every paper.
- **Paper Comparison UI (`MOCKED`):** While backend `/api/v1/compare` reads `Paper.extracted_findings`, `frontend/src/app/compare/page.tsx` renders 2 hardcoded static papers without API calls.
- **Podcast Script & Trends Themes (`MOCKED` / `PARTIAL`):** `/podcast-script` returns a scripted 6-line dialogue; `/trends` always returns 5 hardcoded `top_themes`.
- **Novelty Checker Fallbacks (`PARTIAL`):** Falls back to a synthetic prior-art paper when similarity `<= 0.30` and always returns static `0.92` confidence and templated differentiators.
- **Frontend Wire-Up Gaps:** `/papers` `"Save to Workspace"` triggers `alert()`; `/chat` `"Open Full Document"` button triggers `alert()`; `/settings` saves only to temporary local React state; `Navbar.tsx` displays hardcoded `"Dr. Alex Vance"`.

### 2. PDF Processing & Layout Constraints
- **No OCR:** Scanned image-only PDFs produce empty text because `SectionDetector` skips non-text image blocks (`block["type"] != 0`).
- **No Table/Equation Extractor:** Multi-column tables and mathematical equations are linearized as plain lines; complex quantitative tables may lose row/column alignment.
- **Two-Column & Multi-Line Headings:** Depends on PyMuPDF block ordering, which can occasionally split unusual multi-line titles or subheadings.

### 3. Retrieval, Extraction & Scalability Bottlenecks
- **Unused Advanced RAG Files:** `reranker.py` (`BAAI/bge-reranker-base`), `query_rewriter.py`, `parent_child.py`, and `routing.py` have zero callers in the active retrieval pipeline (`orchestrator.py`).
- **Sequential Batch LLM Extraction:** `ResearchExtractionService` awaits batches sequentially (`for idx, batch in enumerate(batches)`). Very long PDFs (e.g., 40+ pages) execute sequential HTTP round-trips.
- **Local CPU Ollama Latency:** Observed empirically: local CPU `qwen2.5:3b` exceeded `240s` (`ReadTimeout`) generating full 9-key nested JSON objects, making local CPU models impractical without GPU acceleration.
- **Neon Idle Connection During Cold Weight Loads:** `RAGOrchestrator` does not call `db.rollback()` prior to `_retrieve_fallback` if a PostgreSQL connection drops mid-session (`PendingRollbackError` observed when HF Hub download paused for >3 minutes).
- **In-Process Execution & Ephemeral Provider State:** FastAPI `BackgroundTasks` runs in-process (`redis` in `docker-compose.yml` is unused); per-user LLM provider selections reset on server restart; `docker-compose.yml` references missing Dockerfiles.

### 4. Security & Tooling Notes
- **JWT in `localStorage`:** Vulnerable if any XSS script executes; lacks `HttpOnly` cookie session hardening.
- **No Email Verification / Password Reset Flows.**
- **ESLint Unconfigured:** `npm run lint` prompts interactively rather than enforcing lint checks in CI.

---

## Part B: Phased Future Roadmap

### Phase 2 — Real Cross-Paper Comparison & Multi-Paper Structured Gap Synthesis (`Priority: Critical`)
- **What It Solves:** Replaces mocked `ResearchGapEngine` and static `/compare` UI with authentic cross-paper reasoning over persisted Phase 1 `PaperAnalysis` JSONB records.
- **Dependencies:** Phase 1 `paper_analyses` (`idx_paper_analyses_data_gin`), `EvidenceValidator`, `LLMService`.
- **Implementation Approach:**
  - Wire `/compare` frontend page to `POST /api/v1/compare` and upgrade backend comparison to read full 9-field `PaperAnalysis.extraction_data` (including evidence popovers).
  - Rewrite `ResearchGapEngine` to cluster limitations, future work, datasets, and contradictory results across a project's `PaperAnalysis` rows, validate every supporting/contradicting claim against `DocumentChunk` rows, and persist real `GapEvidence.paper_id` links.
  - Render actual `counterEv` records in `frontend/src/app/research-gaps/[projectId]/page.tsx`.

### Phase 3 — Retrieval Quality Upgrade: Reranking, Query Rewriting & Parent-Child Context (`Priority: High`)
- **What It Solves:** Improves precision on complex multi-hop academic queries and removes dead modules in `backend/app/rag/`.
- **Dependencies:** Phase 2 stability, `reranker.py`, `query_rewriter.py`, `parent_child.py`.
- **Implementation Approach:** Wire `AcademicQueryRewriter` (preserving original query), populate `DocumentChunk.parent_id` or sibling-window expansion (`ParentChildContextRetriever`), integrate `CrossEncoderReranker` (`BAAI/bge-reranker-base`) over top-20 RRF candidates -> top-5 final context, and add `db.rollback()` resilience + Retrieval Recall@K / MRR@10 evaluation scripts.

### Phase 4 — Genuine Knowledge Graph & Trend Intelligence (`Priority: Medium`)
- **What It Solves:** Replaces mocked graph/trends endpoints with real entity-relationship discovery (`GraphEntity`, `GraphRelationship`).
- **Dependencies:** Structured `models_algorithms`, `datasets`, `evaluation_metrics` from Phase 1 `PaperAnalysis`.
- **Implementation Approach:** Normalize and populate `graph_entities` and `graph_relationships` (Paper -> `USES_MODEL`, `EVALUATED_ON` Dataset, `MEASURED_BY` Metric, `SHARES_LIMITATION`) directly from verified `PaperAnalysis` outputs; compute real entity frequencies in `/trends/project/{project_id}`.

### Phase 5 — OCR, Table Parsing & PDF Viewer Provenance (`Priority: Medium`)
- **What It Solves:** Handles scanned older PDFs, structured result tables, and direct page jumping from citations.
- **Dependencies:** Optional Tesseract / Docling / pdfplumber integration and PDF.js viewer on frontend.
- **Implementation Approach:** Detect zero-text PDF pages for OCR fallback, extract structured markdown tables cleanly, and replace chat's `"Open Full Document"` alert with an embedded PDF page viewer highlighting evidence excerpts.

### Phase 6 — Production Scalability, Worker Queue & Team Collaboration (`Priority: Standard`)
- **What It Solves:** Eliminates in-process background task loss, volatile provider settings, and unused frontend dependencies.
- **Dependencies:** Redis / ARQ or Celery worker, Dockerfiles, database persistence for user settings and project collaborators.
- **Implementation Approach:** Move PDF ingestion & batch extraction to Redis-backed async workers; persist user LLM preferences in `users`; implement real collaborator invites; clean up unused dependencies (`zustand`, `@tanstack/react-query`, `alembic`) or adopt them consistently; configure ESLint + CI Dockerfiles.

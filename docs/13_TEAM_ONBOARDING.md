# 13 — Team Onboarding Guide

Welcome to the engineering team for **ResearchLens.ai**. Use this guide to get oriented on Day 1, master the architecture in Week 1, and avoid common pitfalls when contributing code.

---

## Day 1: Orientation Checklist

1. **Understand What We Are Building:**
   ResearchLens.ai is a project-scoped academic PDF analysis, Hybrid RAG Q&A, and evidence-grounded structured extraction platform (see [01_PROJECT_OVERVIEW.md](./01_PROJECT_OVERVIEW.md)).
2. **Understand the Two-Tier Layout:**
   - `frontend/` — Next.js 15 (App Router, TypeScript, Tailwind) running on port `3005`.
   - `backend/` — FastAPI Python service running on port `8000`, mounted under `/api/v1`.
3. **Trace Frontend-to-Backend Calls:**
   All browser requests flow through `frontend/src/lib/api.ts` (`apiRequest` / `apiUpload`), reading `localStorage.getItem("token")` and targeting `NEXT_PUBLIC_API_URL` (`http://localhost:8000/api/v1`).
4. **Check Database Connectivity:**
   `backend/app/db/session.py` connects to `DATABASE_URL` (Neon PostgreSQL + `pgvector` HNSW + GIN FTS in production, or SQLite locally) and runs `init_db()` on FastAPI startup.
5. **Run Locally & Pass Baseline Tests:**
   Follow [09_LOCAL_SETUP_AND_DEVELOPMENT.md](./09_LOCAL_SETUP_AND_DEVELOPMENT.md) and execute `pytest tests/test_phase0_security.py tests/test_phase1_extraction.py -v`.

---

## Week 1: Deep Technical Ramp-Up

Work through the codebase in execution order:

1. **Auth & Tenant Isolation:** Read `backend/app/api/routes/auth.py` (`get_current_user`, `verify_project_ownership`), `backend/app/core/security.py`, and `frontend/src/components/ui/FloatingRAGBot.tsx`.
2. **PDF Upload & Ingestion:** Read `backend/app/api/routes/papers.py` (`upload_pdf_paper`) and `backend/app/services/pdf_ingestion.py` (`process_and_index_paper_background`).
3. **Layout Section Detection & Chunking:** Study `backend/app/rag/section_detector.py` (`SectionDetector`) and `PDFIngestionService.chunk_paper_pages` (500 words, 100 overlap).
4. **Embeddings & Hybrid Retrieval:** Study `backend/app/rag/embeddings.py` (`BAAI/bge-small-en-v1.5`, 384-d), `backend/app/rag/orchestrator.py` (Postgres dense `<=>` + `ts_rank_cd` GIN + SQLite fallback), and `backend/app/rag/hybrid_retriever.py` (RRF `k=60`).
5. **RAG Chat Flow:** Trace `backend/app/api/routes/chat.py` -> `citation_builder.py` -> `llm_service.py` -> `frontend/src/app/chat/[projectId]/page.tsx`.
6. **Phase 1 Structured Extraction & Evidence Validation:** Trace `backend/app/schemas/extraction.py` -> `backend/app/services/extraction_service.py` -> `backend/app/rag/evidence_validator.py` -> `backend/app/models/paper.py` (`PaperAnalysis`) -> `frontend/src/app/papers/[paperId]/page.tsx`.
7. **Distinguish Active vs. Mocked Features:** Review [02_PRODUCT_FEATURES.md](./02_PRODUCT_FEATURES.md) so you know why `gaps`, `graph`, `compare` UI, and `reranker.py`/`query_rewriter.py`/`parent_child.py` require Phase 2+ work.

---

## Mandatory Engineering Rules

1. **Never bypass authentication or ownership checks:** Every protected route must call `get_current_user` and `verify_project_ownership` (or explicit `Project.user_id == current_user.id`).
2. **Never expose secrets:** Do not log or commit `.env`, `SECRET_KEY`, `DATABASE_URL`, or LLM API keys. Keep `DEMO_MODE=false` by default.
3. **Never introduce fake AI responses or fabricate evidence:** Never return hardcoded research results on LLM failure; route claims through `EvidenceValidator` and mark absent data `not_found`.
4. **Preserve source provenance:** Every chunk and extracted evidence item must retain real `paper_id`, `page_number`, `original_section`, `normalized_section`, and `chunk_id`.
5. **Use independent sessions in background jobs:** Always open and close `SessionLocal()` inside `try/finally` in `BackgroundTasks` functions—never pass request-scoped `db` from `Depends(get_db)`.
6. **Protect existing data & migrations:** Never truncate or drop Neon production tables; write idempotent migration scripts with rollback helpers.
7. **Always run tests after edits:** Run `test_phase0_security.py`, `test_phase1_extraction.py`, and `tsc --noEmit` + `npm run build` before considering a change done.

---

## Where Should I Make Changes? (Code Map)

| Task | Primary Source File(s) |
|---|---|
| Add or modify user auth / ownership guards | `backend/app/api/routes/auth.py`, `backend/app/core/security.py`, `backend/app/core/config.py` |
| Add a new API endpoint | `backend/app/api/routes/<module>.py` (register new router in `backend/app/main.py`) |
| Change PDF validation rules or upload limits | `backend/app/api/routes/papers.py`, `backend/app/core/config.py`, `backend/app/services/storage_service.py` |
| Improve heading detection or section aliases | `backend/app/rag/section_detector.py` |
| Modify chunk size, overlap, or metadata | `backend/app/services/pdf_ingestion.py` (`chunk_paper_pages`) |
| Change embedding model or dimensions | `backend/app/rag/embeddings.py`, `backend/app/core/config.py`, `backend/app/db/migrate_vector_fts.py` |
| Modify Hybrid RAG scoring or wire reranking/rewriting | `backend/app/rag/orchestrator.py`, `hybrid_retriever.py`, `bm25_retriever.py`, `reranker.py`, `query_rewriter.py` |
| Add a new LLM provider or update JSON prompting | `backend/app/services/llm_service.py`, `backend/app/core/config.py` |
| Update 9-field structured extraction or prompt | `backend/app/schemas/extraction.py`, `backend/app/services/extraction_service.py` |
| Tighten/adjust quote & numeric verification | `backend/app/rag/evidence_validator.py` |
| Add/alter database tables, columns, or indexes | `backend/app/models/*.py` + new migration in `backend/app/db/` wired into `init_db.py` |
| Upgrade gap discovery / comparison / knowledge graph | `backend/app/services/gap_analysis.py`, `routes/compare.py`, `routes/graph.py`, `frontend/src/app/compare/page.tsx` |
| Add a frontend page or update API calls | `frontend/src/app/<route>/page.tsx`, `frontend/src/lib/api.ts`, `frontend/src/types/index.ts` |
| Add automated tests | `backend/tests/test_phase0_security.py`, `test_phase1_extraction.py`, `test_hybrid_retrieval.py` |

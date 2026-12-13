# 10 — Testing & Verification Report

All test statuses below reflect **verified commands executed in this repository**. Mocked tests are explicitly distinguished from live external integration runs.

---

## 1. Automated Verification Matrix

| Test / Check Suite | Type | What It Verifies | Latest Observed Result | Evidence / Scope |
|---|---|---|---|---|
| `tests/test_phase1_extraction.py` (8 test functions) | Unit + FastAPI `TestClient` (SQLite, deterministic mock LLM) | Section detection (headers, aliases, multi-page, `"Unknown"`, bibliography & sidebar exclusion), Pydantic validation, `EvidenceValidator` (quotes, pages, cross-paper IDs, comma numbers, ligatures), retry recovery, fail-fast on non-retryable auth errors, 9-key top-level JSON enforcement, stale `PROCESSING` timeout recovery, 4-provider HTTP contract formatting, re-extraction non-overwrite, IDOR `404` & `401` | `PASSED` (`8 passed`) | Run cleanly in combined suite `task-1677` (`14 passed in 16.04s`) |
| `tests/test_phase0_security.py` (6 test functions) | Unit + FastAPI `TestClient` (SQLite, offline embeddings fallback) | Production config guardrails, `401` unauthenticated rejection, explicit `DEMO_MODE` fallback, cross-user IDOR rejection across projects/papers/gaps/chats/reports, per-user concurrent LLM provider isolation, background PDF upload validation (ext/signature/size) + Hybrid RAG chat | `PASSED` (`6 passed`) | Run cleanly in combined suite `task-1677` (`14 passed in 16.04s`) |
| `tests/test_hybrid_retrieval.py` (5 test functions) | Live Neon PostgreSQL Integration (`pgvector` + FTS + `BAAI/bge-small-en-v1.5`) | Live Postgres DB connection, Dense vector search (`43.2s` incl. weight load), Sparse Postgres FTS (`307ms`), Hybrid RRF fusion + citations (`927ms`), cross-project isolation (`0` leaked rows) | `PASSED` (`5 passed in 57.69s`) | Verified (`task-1678`, offline HF weights cache; note earlier cold-HF run dropped Neon idle SSL during model download) |
| Genuine Multi-Page PDF Layout Audit | Direct execution on real workspace PDFs (`SectionDetector` + `chunk_paper_pages`) | Verified 18-page PDF (`a3616d67...pdf`, 35 chunks) & 10-page arXiv PDF (`8a0a86f9...pdf`, 30 chunks) for heading accuracy, multi-page continuity, arXiv watermark skip, bibliography guard | `PASSED` | Clean canonical section segmentation without bibliography or watermark leakage |
| Live LLM Provider Check — OpenAI (`gpt-4o-mini`) | Live API Test against `8a0a86f9...pdf` | End-to-end cloud extraction attempt via `AsyncOpenAI` | `FAILED` (`AuthenticationError`) | Verified configured key rejected (`401`); confirmed fast fail -> `status="FAILED"` |
| Live LLM Provider Check — Ollama (`qwen2.5:3b`) | Live local REST Test | Warm connectivity (`200 OK`, `12.79s`), pre-fix Abstract JSON response (`119s`), full 9-key nested JSON on CPU against `8a0a86f9...pdf` | `PARTIAL` / `TIMEOUT` (`ReadTimeout` at `240s` on CPU) | Small JSON passes; full 9-field nested JSON generation exceeds `240s` on local CPU |
| Live LLM Provider Check — Gemini & Groq | Live API | Real external extraction | `NOT VERIFIED` | `GEMINI_API_KEY` and `GROQ_API_KEY` not configured in `.env` (HTTP request formatting covered by mocked unit test) |
| Neon `paper_analyses` Migration & Schema Audit | Live Postgres DDL Check (`migrate_paper_analysis.py`) | Created `paper_analyses` table, FKs (`papers`, `projects`), 5 indexes including GIN on `extraction_data` JSONB | `PASSED` | Executed against Neon (`table_created: True`, `indexes_created: True`) |
| Backend Python Bytecode Compile & Diff Check | Static (`python -m compileall -q app tests`, `git diff --check`) | Syntax integrity across all backend modules/tests and trailing whitespace/conflict hygiene | `PASSED` (`exit code 0`) | Executed after final edits |
| Frontend TypeScript & Production Build | `tsc --noEmit` & `npm run build` (Next.js 15) | Strict type checking across `frontend/src/**` and optimized App Router compilation (`15/15` static routes + dynamic `/papers/[paperId]`) | `PASSED` (`exit code 0`, `33.6s`) | Executed after final frontend edit |
| Frontend ESLint | `npm run lint` (`next lint`) | Static code style & React lint checks | `NOT VERIFIED` (Exit `1` setup prompt) | ESLint not configured/installed in `frontend/` |

---

## 2. Unexecuted Legacy Test Scripts in `backend/`

Two legacy standalone scripts exist at `backend/test_e2e_platform.py` and `backend/test_full_academic_user_flow.py`. Neither was executed as part of the current Phase 0/Phase 1 pytest suites (`backend/tests/`).

---

## 3. Clear Summary of Verification Boundaries

- **Verified:** All Phase 0 security controls, Phase 1 schemas, section detection on genuine multi-page PDFs, anti-hallucination evidence validation, Neon PostgreSQL vector/FTS/JSONB migrations, Hybrid RRF retrieval on Neon, mocked multi-batch API workflows, and Next.js 15 production compilation.
- **Blocked / Incomplete:** Live end-to-end 9-field cloud LLM extraction (`OpenAI` key unauthenticated, `Gemini`/`Groq` unconfigured, local `Ollama` CPU `ReadTimeout`), Frontend ESLint (`unconfigured`), and `backend/app/rag/` dead modules (`reranker.py`, `query_rewriter.py`, `parent_child.py`, `routing.py`).

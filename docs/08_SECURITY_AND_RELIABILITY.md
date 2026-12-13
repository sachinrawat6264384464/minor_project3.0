# 08 — Security & Reliability Architecture

This document audits the concrete security and reliability protections implemented during Phase 0 and Phase 1 across `backend/app/` and `frontend/src/`.

---

## 1. Security Controls Implemented

| Control Area | Implementation | Protects Against | Source Reference |
|---|---|---|---|
| **JWT Authentication** | HS256 JWT tokens decoded via `python-jose`; strict `OAuth2PasswordBearer(auto_error=False)` rejecting invalid/missing tokens with `401` | Unauthenticated endpoint access & forged tokens | `backend/app/core/security.py`, `backend/app/api/routes/auth.py` |
| **Explicit Demo Opt-In** | `DEMO_MODE` defaults to `False`; fallback to `scholar@example.com` only triggers if `token is None and settings.DEMO_MODE is True` | Accidental unauthenticated admin/user access in deployments | `backend/app/core/config.py`, `backend/app/api/routes/auth.py` |
| **Password Hashing & Brute-Force Lockout** | 12-round salted `bcrypt` hashes; 3 failed logins lock account (`locked_until`) for 3 minutes returning HTTP `429` | Rainbow-table leaks & credential stuffing | `backend/app/core/security.py`, `backend/app/api/routes/auth.py`, `FloatingRAGBot.tsx` |
| **Project & Resource Authorization (IDOR Defense)** | `verify_project_ownership` checks `Project.id == project_id AND Project.user_id == current_user.id` across Projects, Papers, Extractions, Chat/Conversations, Compare, Research Gaps, Reports, Graph, Trends, Novelty | Insecure Direct Object References (IDOR) & cross-tenant data enumeration (returns `404`) | `backend/app/api/routes/auth.py`, all route modules |
| **Cross-Project Conversation Guard** | `POST /api/v1/chat` confirms `Conversation.project_id == project.id` before loading/appending messages | Cross-project chat history injection via `conversation_id` | `backend/app/api/routes/chat.py` |
| **Per-User LLM Provider Isolation** | `_user_providers[user_id]` stored inside a `threading.Lock()` in `LLMService`; `llm_service.provider` is read-only | Concurrent User A mutating User B's active LLM model backend | `backend/app/services/llm_service.py` |
| **PDF Upload Hardening** | Path basename sanitization, `.pdf` extension check, byte size enforcement (`<= MAX_UPLOAD_SIZE_MB`, `413`), `%PDF` header signature validation (`400`), per-project SHA-256 deduplication | Path traversal, disguised binary uploads, storage exhaustion, duplicate ingestion | `backend/app/api/routes/papers.py` |
| **CORS & Production Config Validator** | Explicit `BACKEND_CORS_ORIGINS`; `@model_validator` in `ENVIRONMENT="production"` rejects short/placeholder `SECRET_KEY` (`<32` chars), `DEMO_MODE=True`, and `"*"` wildcard CORS | CSRF/cross-origin credential leakage & insecure production deploys | `backend/app/core/config.py`, `backend/app/main.py` |
| **Prompt Secret Guardrail** | Regex filter in `/chat/assistant` refuses queries asking for passwords, DB credentials, API keys, or secret keys | Prompt-driven config disclosure through RAG chat | `backend/app/api/routes/chat.py` |
| **Evidence Provenance Gate** | `EvidenceValidator` verifies `chunk_id` belongs strictly to `target_paper_id`, matches `page_number`, and verifies quotes against stored chunks | Cross-paper citation contamination & fabricated statistics | `backend/app/rag/evidence_validator.py` |

---

## 2. Reliability & Data Integrity Patterns

1. **Background Session Isolation:** FastAPI `BackgroundTasks` close or detach request-scoped `get_db()` sessions after returning HTTP `200`. Both `pdf_ingestion_service.process_and_index_paper_background` and `extraction_service.run_extraction_background` allocate an independent `SessionLocal()` session inside a `try/finally: db.close()` wrapper.
2. **Database Connection Pooling (`backend/app/db/session.py`):** Enables `pool_pre_ping=True` and `pool_recycle=300` for PostgreSQL (important for Neon Serverless Postgres idle socket drops), normalizing `postgres://` and `postgresql://` DSNs cleanly.
3. **Non-Destructive Extraction Versioning (`extraction_service.py`):** When re-extracting a paper, the new `PaperAnalysis` starts as `is_active=False, status="PROCESSING"`. Prior completed results remain active (`is_active=True`) unless the replacement extraction passes schema and evidence validation cleanly.
4. **Concurrency & Crash Recovery:** Simultaneous `POST /papers/{paper_id}/extract` triggers return `409 Conflict` (`ExtractionConflictError`); stale orphaned `PROCESSING` rows older than 15 minutes automatically transition to `FAILED` so papers do not deadlock permanently after worker crashes.
5. **Fast-Fail Provider Auth Handling:** Non-retryable LLM errors (missing API keys, HTTP `401`/`403`, OpenAI `AuthenticationError`) mark `retryable=False` and abort immediately rather than burning retries across remaining chunk batches.
6. **Honest Error Surfacing:** `frontend/src/lib/api.ts` throws typed `ApiError` objects rather than catching errors with fake demo payloads, and `LLMService.generate_structured_json` raises `LLMProviderError` instead of inventing fallback JSON.

---

## 3. Known Security & Reliability Gaps (Audited)

- **Client-Side Token Storage:** JWT `access_token` is persisted in browser `localStorage` rather than `HttpOnly` Secure cookies (exposes tokens if XSS occurs).
- **In-Process Task Queue Only:** Background ingestion and extraction run inside FastAPI worker memory; `redis` in `docker-compose.yml` is unused. Multi-worker deployments or abrupt restarts interrupt in-flight tasks.
- **Per-User Provider State Volatility:** `_user_providers` is stored in Python memory; restarting the backend resets user provider choices to `settings.AI_PROVIDER`.
- **Chat Offline Fallback Masking:** While structured extraction reports `FAILED` cleanly on provider failures, `LLMService.generate_grounded_answer` still returns a `deterministic-offline` excerpt synthesis rather than an explicit error when an LLM call fails.
- **Neon Idle Connection During Long Embedding Load:** In `orchestrator.py`, if PostgreSQL drops an idle connection on `<=>` queries after heavy local embedding model downloads, `_retrieve_fallback` does not execute `db.rollback()` prior to ORM fallback, causing `PendingRollbackError` on that session.

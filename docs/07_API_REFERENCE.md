# 07 — FastAPI Endpoint & Schema Reference

All application endpoints are mounted in `backend/app/main.py` under `/api/v1` (except `/health`). Unless explicitly marked **Public**, every endpoint requires an authenticated `Authorization: Bearer <token>` header validated by `get_current_user` (plus `verify_project_ownership` for project-scoped resources).

---

## 1. Endpoint Inventory

| Method | Endpoint | Purpose | Auth & Ownership | Request Model / Params | Response Model / Output | Status |
|---|---|---|---|---|---|---|
| `GET` | `/health` | Service health & mode check | Public | None | `{status, service, version, environment, demo_mode}` | `IMPLEMENTED` |
| `POST` | `/api/v1/auth/register` | Create user & issue JWT | Public | `UserCreate` | `Token` | `IMPLEMENTED` |
| `POST` | `/api/v1/auth/login/json` | JSON login with lockout | Public | `LoginRequest` | `Token` | `IMPLEMENTED` |
| `POST` | `/api/v1/auth/login` | OAuth2 form login | Public | `OAuth2PasswordRequestForm` | `Token` | `IMPLEMENTED` |
| `GET` | `/api/v1/auth/check-user` | Check account existence | Public | Query `identifier` | `{exists, full_name? \| detail?}` | `IMPLEMENTED` |
| `GET` | `/api/v1/auth/me` | Return current user profile | JWT | None | `UserResponse` | `IMPLEMENTED` |
| `POST` | `/api/v1/projects` | Create research workspace | JWT | `ProjectCreate` | `ProjectResponse` | `IMPLEMENTED` |
| `GET` | `/api/v1/projects` | List user's projects | JWT (`user_id` filter) | None | `List[ProjectResponse]` | `IMPLEMENTED` |
| `GET` | `/api/v1/projects/{project_id}` | Get project details | JWT + Owner | Path `project_id` | `ProjectResponse` | `IMPLEMENTED` |
| `PATCH` | `/api/v1/projects/{project_id}` | Update project fields | JWT + Owner | `ProjectUpdate` | `ProjectResponse` | `IMPLEMENTED` |
| `DELETE` | `/api/v1/projects/{project_id}` | Cascade-delete project | JWT + Owner | Path `project_id` | `204 No Content` | `IMPLEMENTED` |
| `POST` | `/api/v1/projects/{project_id}/share` | Generate deterministic share URL | JWT + Owner | `dict` (`role?`) | `{project_id, share_token, share_url, ...}` | `PARTIALLY IMPLEMENTED` (not persisted) |
| `GET` | `/api/v1/projects/{project_id}/collaborators` | Return project collaborators | JWT + Owner | Path `project_id` | `{owner, collaborators: []}` | `PARTIALLY IMPLEMENTED` (empty list) |
| `POST` | `/api/v1/papers/search` | Search academic APIs | JWT | `PaperSearchQuery` | `{query, count, papers}` | `IMPLEMENTED` (offline synthetic fallback) |
| `POST` | `/api/v1/papers/batch-process` | Ingest discovered papers | JWT + Project Owner | `BatchIngestRequest` | `{status, count, papers}` | `IMPLEMENTED` |
| `POST` | `/api/v1/papers` | Save metadata-only paper | JWT + Project Owner | `PaperCreate` | `PaperResponse` | `IMPLEMENTED` |
| `POST` | `/api/v1/papers/upload` | Validate & upload PDF paper | JWT + Project Owner | Form `project_id`, File `file` | `PaperResponse` | `IMPLEMENTED` |
| `GET` | `/api/v1/papers/project/{project_id}` | List papers in project | JWT + Project Owner | Path `project_id` | `List[PaperResponse]` | `IMPLEMENTED` |
| `GET` | `/api/v1/papers/{paper_id}` | Get single paper metadata | JWT + Paper Owner | Path `paper_id` | `PaperResponse` | `IMPLEMENTED` |
| `POST` | `/api/v1/papers/{paper_id}/extract` | Trigger 9-field extraction | JWT + Paper Owner | `ExtractionTriggerRequest?` | `ExtractionTriggerResponse` | `IMPLEMENTED` |
| `GET` | `/api/v1/papers/{paper_id}/analysis` | Get latest active analysis | JWT + Paper Owner | Path `paper_id` | `PaperAnalysisResponse` | `IMPLEMENTED` |
| `GET` | `/api/v1/papers/{paper_id}/bibtex` | Download BibTeX entry | JWT + Paper Owner | Path `paper_id` | `text/plain` (`{paper_id}.bib`) | `IMPLEMENTED` |
| `POST` | `/api/v1/chat/assistant` | Quick grounded project query | JWT + Project Owner | `{message, project_id?, provider?}` | `{id, role, content, citations}` | `IMPLEMENTED` |
| `POST` | `/api/v1/chat` | Conversational Hybrid RAG QA | JWT + Project Owner | `ChatRequest` | `MessageResponse` | `IMPLEMENTED` |
| `GET` | `/api/v1/chat/providers` | List LLM providers & status | JWT | None | `{active_provider, providers}` | `IMPLEMENTED` |
| `POST` | `/api/v1/chat/provider/switch` | Set per-user active provider | JWT | `{provider}` | `{status, active_provider, message}` | `IMPLEMENTED` (in-memory) |
| `GET` | `/api/v1/chat/conversations/{conversation_id}` | Load saved chat history | JWT + Conv Owner | Path `conversation_id` | `ConversationResponse` | `IMPLEMENTED` |
| `POST` | `/api/v1/compare` | Compare papers (`extracted_findings`) | JWT + Project Owner | `PaperCompareRequest` | `List[PaperComparisonResult]` | `PARTIALLY IMPLEMENTED` |
| `POST` | `/api/v1/research-gaps/analyze` | Trigger gap analysis | JWT + Project Owner | `GapAnalysisRequest` | `GapAnalysisResponse` | `MOCKED` |
| `GET` | `/api/v1/research-gaps/{analysis_id}` | Get gap analysis by ID | JWT + Analysis Owner | Path `analysis_id` | `GapAnalysisResponse` | `IMPLEMENTED` (reads DB) |
| `GET` | `/api/v1/research-gaps/project/{project_id}` | List project gap analyses | JWT + Project Owner | Path `project_id` | `List[GapAnalysisResponse]` | `IMPLEMENTED` (reads DB) |
| `GET` | `/api/v1/trends/project/{project_id}` | Yearly counts & themes | JWT + Project Owner | Path `project_id` | `{project_id, total_papers, publications_by_year, top_themes}` | `PARTIALLY IMPLEMENTED` (hardcoded `top_themes`) |
| `GET` | `/api/v1/graph/project/{project_id}` | Project/paper method graph | JWT + Project Owner | Path `project_id` | `{nodes, edges}` | `MOCKED` |
| `POST` | `/api/v1/reports` | Generate Markdown report | JWT + Project Owner | `{project_id, title, report_type?}` | ORM `Report` | `PARTIALLY IMPLEMENTED` |
| `GET` | `/api/v1/reports/project/{project_id}` | List saved reports | JWT + Project Owner | Path `project_id` | List of `Report` | `IMPLEMENTED` |
| `GET` | `/api/v1/reports/{report_id}` | Fetch saved report | JWT + Report Owner | Path `report_id` | `Report` | `IMPLEMENTED` |
| `GET` | `/api/v1/reports/{report_id}/download` | Download `.md` file | JWT + Report Owner | Query `format?` | `text/markdown` attachment | `IMPLEMENTED` |
| `GET` | `/api/v1/reports/project/{project_id}/latex` | Compile LaTeX & BibTeX JSON | JWT + Project Owner | Path `project_id` | `{tex_content, bib_content, ...}` | `PARTIALLY IMPLEMENTED` |
| `GET` | `/api/v1/reports/project/{project_id}/download-latex` | Download `.tex` manuscript | JWT + Project Owner | Path `project_id` | `application/x-tex` attachment | `PARTIALLY IMPLEMENTED` |
| `GET` | `/api/v1/reports/project/{project_id}/podcast-script` | Generate 2-speaker summary | JWT + Project Owner | Path `project_id` | `{project_id, title, speakers, dialogue}` | `MOCKED` |
| `POST` | `/api/v1/novelty/check` | Score abstract overlap & review | JWT + Project Owner | `NoveltyCheckRequest` | `NoveltyCheckResponse` | `PARTIALLY IMPLEMENTED` |

---

## 2. Detailed Specifications for Primary Endpoints

### Authentication & Ownership Rules
- **JWT Verification (`backend/app/api/routes/auth.py`):** Decodes HS256 `Authorization: Bearer <token>`, loads active `User` matching `sub`, and rejects missing/expired/tampered tokens with `401 Unauthorized` unless `token is None and settings.DEMO_MODE is True`.
- **Ownership Verification:** Every project-scoped and resource-scoped handler verifies `Project.user_id == current_user.id` via `verify_project_ownership`. Non-existent or other-user IDs consistently return `404 Not Found` to avoid tenant resource enumeration.
- **Per-User Provider Isolation:** `LLMService` indexes selected providers in `_user_providers[current_user.id]` behind a `threading.Lock`, preventing concurrent users from mutating each other's active model backend.

### `POST /api/v1/papers/upload`
- **Router / Service:** `backend/app/api/routes/papers.py` -> `pdf_ingestion_service.process_and_index_paper_background`
- **Request:** `multipart/form-data` with fields `project_id` (UUID string) and `file` (`.pdf`, `<=50 MB`, `%PDF` signature).
- **Success Response (`200 OK` -> `PaperResponse`):**
```json
{
  "id": "5b7c68b2-...",
  "project_id": "1ab957e7-...",
  "title": "Sample Paper",
  "authors": [],
  "ingestion_status": "PROCESSING",
  "is_open_access": false,
  "extracted_findings": null,
  "created_at": "2026-12-13T10:00:00Z"
}
```
- **Common Errors:** `400` (non-PDF extension or invalid `%PDF` header), `401` (missing/bad JWT), `404` (project missing or owned by another user), `413` (`> MAX_UPLOAD_SIZE_MB`).

### `POST /api/v1/papers/{paper_id}/extract`
- **Router / Service:** `backend/app/api/routes/papers.py` -> `extraction_service.create_processing_record` + `run_extraction_background`
- **Request (`ExtractionTriggerRequest`, optional body):**
```json
{
  "force_reextract": false,
  "provider": "openai"
}
```
- **Success Response (`200 OK` -> `ExtractionTriggerResponse`):**
```json
{
  "analysis_id": "a9f31d10-...",
  "paper_id": "5b7c68b2-...",
  "status": "PROCESSING",
  "extraction_version": "1.0",
  "message": "Structured research extraction started in background."
}
```
- **Common Errors:** `400` (invalid provider or `0` indexed chunks), `401` (unauthorized), `404` (not owner/missing), `409` (`Paper.ingestion_status == "PROCESSING"` or active extraction already `PROCESSING`).

### `GET /api/v1/papers/{paper_id}/analysis`
- **Router / Service:** `backend/app/api/routes/papers.py` -> `extraction_service.get_latest_analysis_response`
- **Response (`200 OK` -> `PaperAnalysisResponse`):** Returns active `COMPLETED`/`PARTIAL` analysis (even if a newer re-extraction failed, surfacing an informative note in `error_message`), in-progress `PROCESSING`, latest `FAILED`, or `{ "status": "NOT_STARTED", "extraction_data": null }`.

### `POST /api/v1/chat`
- **Router / Service:** `backend/app/api/routes/chat.py` -> `rag_orchestrator.retrieve_context` -> `citation_builder` -> `llm_service.generate_grounded_answer`
- **Request (`ChatRequest`):**
```json
{
  "project_id": "1ab957e7-...",
  "message": "Which evaluation metrics and datasets were reported?",
  "conversation_id": null,
  "paper_ids": null,
  "strategy": "hybrid",
  "provider": null
}
```
- **Success Response (`200 OK` -> `MessageResponse`):** Includes assistant `content` and `citations: [{paper_id, title, year, doi, page_number, section_name, excerpt}]`.

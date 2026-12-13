# 02 — Complete Product Feature Documentation

Every module listed below was verified directly against backend routers, services, ORM models, and frontend React components. No planned or mocked module is presented as production-complete.

---

## Feature Inventory Summary

| # | Feature | Status | Backend Route / Module | Frontend Route |
|---|---|---|---|---|
| 1 | Authentication & User Management | `IMPLEMENTED` | `/api/v1/auth/*`, `auth.py`, `security.py` | `FloatingRAGBot.tsx`, `/login`, `/register` |
| 2 | Research Project Management | `IMPLEMENTED` (share/collab `PARTIAL`) | `/api/v1/projects/*` | `/dashboard`, `/workspace/[projectId]` |
| 3 | Research Paper Upload & Discovery | `IMPLEMENTED` (offline search fallback) | `/api/v1/papers/*`, `paper_discovery.py` | `/workspace/[projectId]`, `/scholar-studio`, `/papers` (save stubbed) |
| 4 | PDF Validation | `IMPLEMENTED` | `papers.py` (`upload_pdf_paper`) | `/workspace/[projectId]`, `/scholar-studio` |
| 5 | PDF Parsing | `IMPLEMENTED` | `pdf_ingestion.py` (`PyMuPDF`) | Indirect via upload |
| 6 | Section Detection | `IMPLEMENTED` | `section_detector.py` | Exposed in `/papers/[paperId]` & citations |
| 7 | Text Chunking | `IMPLEMENTED` | `pdf_ingestion.py` (`chunk_paper_pages`) | Indirect (`document_chunks`) |
| 8 | Embedding Generation | `IMPLEMENTED` | `embeddings.py` (`BAAI/bge-small-en-v1.5`) | Indirect |
| 9 | Vector Search | `IMPLEMENTED` | `orchestrator.py` (`pgvector` HNSW / NumPy fallback) | `/chat/[projectId]` (`strategy="dense"`) |
| 10 | Sparse Retrieval | `IMPLEMENTED` | `orchestrator.py` (Postgres FTS GIN + `bm25_retriever.py`) | `/chat/[projectId]` (`strategy="bm25"`) |
| 11 | Hybrid Retrieval | `IMPLEMENTED` | `orchestrator.py`, `hybrid_retriever.py` | `/chat/[projectId]` (`strategy="hybrid"`) |
| 12 | Reciprocal Rank Fusion (RRF) | `IMPLEMENTED` | `hybrid_retriever.py` (`rrf_k=60`) | Used automatically in hybrid mode |
| 13 | RAG-Based Question Answering | `IMPLEMENTED` | `chat.py`, `orchestrator.py`, `citation_builder.py`, `llm_service.py` | `/chat/[projectId]` |
| 14 | LLM Provider Management | `PARTIALLY IMPLEMENTED` | `llm_service.py`, `chat.py` (`/providers`, `/provider/switch`) | `/settings` disconnected (`chat` displays static `"gpt-4o-mini"`) |
| 15 | Structured Research Extraction | `IMPLEMENTED` | `extraction_service.py`, `papers.py` (`/{id}/extract`, `/{id}/analysis`) | `/papers/[paperId]` |
| 16 | Evidence Validation | `IMPLEMENTED` | `evidence_validator.py`, `schemas/extraction.py` | Verified evidence cards in `/papers/[paperId]` |
| 17 | Research Analysis Dashboard | `IMPLEMENTED` | `papers.py`, `extraction_service.py` | `/papers/[paperId]` |
| 18 | Paper Comparison | `PARTIALLY IMPLEMENTED` (UI `MOCKED`) | `/api/v1/compare` (`compare.py`) | `/compare` (hardcoded mock array; not wired to API) |
| 19 | Research Gap Analysis | `MOCKED` | `gaps.py`, `gap_analysis.py` (`ResearchGapEngine`) | `/research-gaps/[projectId]` (counter-evidence tab hardcoded) |
| 20 | Research Graph | `MOCKED` | `graph.py` (`GraphEntity`/`GraphRelationship` unused) | `/trends/[projectId]` (SVG graph) |
| 21 | Novelty Analysis | `PARTIALLY IMPLEMENTED` | `novelty.py` | `/novelty-checker`, `/novelty-checker/[projectId]` |
| 22 | Research Reports (Markdown, LaTeX, Podcast) | `PARTIALLY IMPLEMENTED` (Podcast `MOCKED`) | `reports.py`, `report_service.py`, `latex_exporter.py` | `/reports` |
| 23 | Background Processing | `IMPLEMENTED` | `FastAPI BackgroundTasks` + independent `SessionLocal()` | Async polling in `/papers/[paperId]` |
| 24 | User Data Isolation & Security | `IMPLEMENTED` | `auth.py`, `config.py`, `verify_project_ownership` | 401 handling across workspace pages |

---

## Detailed Feature Breakdown

### 1. Authentication and User Management
- **Status:** `IMPLEMENTED`
- **Purpose:** Registers researchers, authenticates credentials, issues signed JWT Bearer tokens, and locks out repeated brute-force login failures.
- **Problem It Solves:** Protects private paper libraries, uploaded manuscripts, and project analyses per user.
- **How User Interacts:** `/login` and `/register` redirect to `/?auth=login` or `/?auth=register`, opening the `FloatingRAGBot` drawer ("Candidate Auth Concierge"). On success, JWT `access_token` and `user` JSON are stored in `localStorage`.
- **Internal Working:** Checks identifier uniqueness, hashes passwords using `bcrypt` (12 salt rounds, 72-byte UTF-8 slice), tracks `failed_login_attempts` (locks `locked_until` for 3 minutes after 3 failed logins returning HTTP `429`), and signs HS256 JWT tokens (`ACCESS_TOKEN_EXPIRE_MINUTES`, default 7 days).
- **Backend / Frontend / DB / APIs:** `backend/app/api/routes/auth.py`, `backend/app/core/security.py`, `frontend/src/components/ui/FloatingRAGBot.tsx`, table `users`, routes `POST /api/v1/auth/register`, `POST /api/v1/auth/login/json`, `POST /api/v1/auth/login`, `GET /api/v1/auth/check-user`, `GET /api/v1/auth/me`.
- **AI/ML Components:** None (conversational UI drawer only).
- **Limitations & Future Improvements:** Tokens use `localStorage` rather than HttpOnly cookies; email verification and password reset endpoints do not exist; `Navbar.tsx` still displays hardcoded `"Dr. Alex Vance"` rather than reading `localStorage`.

### 2. Research Project Management
- **Status:** `IMPLEMENTED` (`share` / `collaborators` `PARTIALLY IMPLEMENTED`)
- **Purpose:** Groups papers, conversations, extractions, and reports into isolated workspaces.
- **Problem It Solves:** Prevents cross-contamination between unrelated literature surveys and enforces multi-tenant boundaries.
- **How User Interacts:** Users view, create, open, update, or delete projects from `/dashboard` and manage papers in `/workspace/[projectId]`.
- **Internal Working:** Queries `projects` filtered by `Project.user_id == current_user.id` and computes `paper_count`. Cascade deletes clean up child `papers`, `conversations`, `research_gap_analyses`, and `reports`.
- **Backend / Frontend / DB / APIs:** `backend/app/api/routes/projects.py`, `frontend/src/app/dashboard/page.tsx`, table `projects`, routes `POST/GET /api/v1/projects`, `GET/PATCH/DELETE /api/v1/projects/{project_id}`, `POST /api/v1/projects/{project_id}/share`, `GET /api/v1/projects/{project_id}/collaborators`.
- **AI/ML Components:** None.
- **Limitations & Future Improvements:** `/share` returns a deterministic hash URL without persisting invitation records; `/collaborators` returns hardcoded `[]`; workspace "Share with Advisor" copies a client URL without RBAC access grants.

### 3. Research Paper Upload & Academic Discovery
- **Status:** `IMPLEMENTED` (with synthetic offline fallback in discovery; `/papers` save button `NOT IMPLEMENTED`)
- **Purpose:** Brings academic literature into a project either via local PDF upload or external API discovery (`OpenAlex`, `Semantic Scholar`, `HuggingFace/PapersWithCode`, `SerpAPI`, `Scopus`).
- **Problem It Solves:** Centralizes gathering papers into a workspace without manual metadata re-entry.
- **How User Interacts:** `/workspace/[projectId]` (Discovery & Upload tabs) and `/scholar-studio` call search and upload endpoints; `/papers` runs search only.
- **Internal Working:** `AcademicDiscoveryService.search_all` queries external REST APIs concurrently/sequentially; if all fail or return zero items, `_get_fallback_academic_papers(query)` returns 2 hardcoded sample items. `/papers/batch-process` downloads open-access PDFs via `httpx` or indexes abstracts. `/papers/upload` stores PDFs via `ObjectStorageService` (Neon S3 `boto3` if configured, else `./storage/uploads`).
- **Backend / Frontend / DB / APIs:** `backend/app/api/routes/papers.py`, `backend/app/services/paper_discovery.py`, `backend/app/services/storage_service.py`, table `papers`, routes `POST /api/v1/papers/search`, `POST /api/v1/papers/batch-process`, `POST /api/v1/papers`, `POST /api/v1/papers/upload`, `GET /api/v1/papers/project/{project_id}`.
- **AI/ML Components:** Embedding generation during ingestion; external API queries.
- **Limitations & Future Improvements:** `PaperSearchQuery` fields `year_start`, `year_end`, `venue` are accepted in the schema but not passed to `discovery_service.search_all`; `/papers` page `"Save to Workspace"` button currently calls `alert()` instead of `POST /api/v1/papers`; `search_papers_with_code` queries `huggingface.co/api/papers` rather than an official PapersWithCode endpoint.

### 4. PDF Validation
- **Status:** `IMPLEMENTED`
- **Purpose:** Rejects malformed, non-PDF, spoofed-extension, or oversized uploads and deduplicates identical PDFs within a project.
- **Problem It Solves:** Prevents corrupted files, path-traversal filenames, and duplicate indexing work.
- **Internal Working:** `upload_pdf_paper` strips directory segments with `os.path.basename`, enforces `.pdf` suffix (`400`), checks byte length `<= MAX_UPLOAD_SIZE_MB * 1024 * 1024` (`413`, default 50 MB), validates `%PDF` 4-byte file signature (`400`), and checks SHA-256 `file_hash` against `papers` in the same `project_id` (returning the existing `Paper` row on match).
- **Backend / Frontend / DB / APIs:** `backend/app/api/routes/papers.py` (`upload_pdf_paper`), `papers.file_hash`.
- **Limitations:** No virus/malware scanning; relies on header `%PDF` check and PyMuPDF parsing resilience.

### 5. PDF Parsing
- **Status:** `IMPLEMENTED`
- **Purpose:** Extracts page-by-page structured text spans and geometry from uploaded PDFs.
- **Problem It Solves:** Converts binary academic PDFs into clean prose segmented by page and section without corrupting page provenance.
- **Internal Working:** Uses `PyMuPDF` (`fitz`) `page.get_text("dict")` inside `SectionDetector.parse_pdf`, skipping non-text image blocks (`type != 0`), aggregating spans into ordered lines with font size, bold/medium/heavy flags, horizontal orientation (`dir`), and bounding boxes.
- **Backend / DB / APIs:** `backend/app/services/pdf_ingestion.py`, `backend/app/rag/section_detector.py`, tables `paper_sections`, `document_chunks`.
- **Limitations & Future Improvements:** No OCR (Tesseract/PaddleOCR) for scanned image-only PDFs; no specialized table/LaTeX equation parser.

### 6. Section Detection
- **Status:** `IMPLEMENTED`
- **Purpose:** Classifies academic paper headings (`Abstract`, `Introduction`, `Methodology`, `Experimental Setup`, `Dataset`, `Results`, `Discussion`, `Limitations`, `Conclusion`, `Conclusion & Future Work`, `Future Work`, `Related Work`, `Problem Statement`, `Background`, `References`) while preserving original heading strings and defaulting ambiguous/unstructured headings to `"Unknown"`.
- **Problem It Solves:** Enables section-aware chunking, References exclusion during research extraction, and reliable provenance labels.
- **How User Interacts:** Automatic during PDF ingestion; visible in chat citations and `/papers/[paperId]` evidence badges.
- **Internal Working:** Estimates `body_font_size` via character-weighted font histogram, ignores non-horizontal margin stamps (e.g., rotated arXiv watermarks) and smaller footnotes, rejects bibliography-formatted entries inside `References` (`in_references` state lock), strips numeric/Roman prefixes (`NUMBERED_HEADING_RE`), matches `SECTION_ALIAS_PATTERNS`, and tracks `start_page` / `end_page` across pages.
- **Backend / DB:** `backend/app/rag/section_detector.py` (`SectionDetector`), `paper_sections`, `document_chunks.chunk_metadata`.
- **Limitations & Future Improvements:** Deeply nested two-column reading-order quirks depend on PyMuPDF block ordering; domain-specific non-standard headings stay `"Unknown"`.

### 7. Text Chunking
- **Status:** `IMPLEMENTED`
- **Purpose:** Splits page/section segments into retrieval-sized word windows preserving exact page and section metadata.
- **Problem It Solves:** Keeps passages inside embedding model (`BAAI/bge-small-en-v1.5`) and LLM prompt budgets while maintaining pinpoint citation traceability.
- **Internal Working:** `PDFIngestionService.chunk_paper_pages` splits each page segment (`chunk_size=500` words, `overlap=100` words, step `400` words), attaching `page_number`, `section_name` (normalized), and `chunk_metadata: {"original_section": ..., "normalized_section": ...}`.
- **Backend / DB:** `backend/app/services/pdf_ingestion.py`, table `document_chunks`.
- **Limitations & Future Improvements:** `DocumentChunk.parent_id` is always `None` (`ParentChildContextRetriever` is unused); word-count splitting can split mid-sentence.

### 8. Embedding Generation
- **Status:** `IMPLEMENTED`
- **Purpose:** Converts document chunks and search queries into 384-dimensional dense semantic vectors.
- **Internal Working:** `LocalEmbeddingService` (`backend/app/rag/embeddings.py`) loads `BAAI/bge-small-en-v1.5` via `sentence-transformers` with L2 normalization (`normalize_embeddings=True`) and prepends the BGE retrieval prefix (`"Represent this sentence for searching relevant passages: "`) to queries. If `sentence-transformers` cannot initialize (e.g., offline test mode), falls back to `_fallback_embed()` (a deterministic character-hash normalized 384-d vector). Writes both `embedding` (JSON) and `embedding_vec` (`Vector(384)`).
- **Limitations:** Character-hash fallback is purely for degraded/offline tests and does not carry true semantic meaning; first cold load of `BAAI/bge-small-en-v1.5` can take tens of seconds if HuggingFace Hub is contacted.

### 9. Vector Search
- **Status:** `IMPLEMENTED`
- **Purpose:** Retrieves conceptually similar passages across a project's papers even when exact keywords differ.
- **Internal Working:** On PostgreSQL, runs SQL `1 - (c.embedding_vec <=> CAST(:qvec AS vector))` using the HNSW cosine index (`m=16`, `ef_construction=64`), scoped by `project_id` and optional `paper_ids`, returning `top_k * 2` candidates. On SQLite or query error, falls back to NumPy cosine similarity across `DocumentChunk.embedding` in memory.
- **Backend / DB:** `backend/app/rag/orchestrator.py`, `backend/app/db/migrate_vector_fts.py`, `document_chunks`.
- **Limitations:** On PostgreSQL connection drops mid-query (observed during long idle pauses in `test_hybrid_retrieval.py`), `orchestrator.py` does not call `db.rollback()` before `_retrieve_fallback`.

### 10. Sparse Retrieval
- **Status:** `IMPLEMENTED`
- **Purpose:** Retrieves exact lexical/keyword matches (model acronyms, dataset names, benchmark numbers, domain terms).
- **Internal Working:** On PostgreSQL, ranks `document_chunks.tsv_content` (`tsvector` auto-maintained by trigger `trg_document_chunks_tsv` + GIN index) using `ts_rank_cd(c.tsv_content, websearch_to_tsquery('english', :query))` with `plainto_tsquery` fallback. If PostgreSQL FTS yields zero rows while dense results exist, applies `BM25Retriever` (`rank_bm25.BM25Okapi` or pure-Python Okapi BM25 fallback, `k1=1.5, b=0.75`) over dense candidates. In SQLite fallback mode, runs `BM25Retriever` across the project's chunks.
- **Backend / DB:** `backend/app/rag/orchestrator.py`, `backend/app/rag/bm25_retriever.py`, `document_chunks.tsv_content`.
- **Limitations:** Uses whitespace `lower().split()` tokenization in `BM25Retriever`; Postgres FTS uses `'english'` stemming dictionary.

### 11. Hybrid Retrieval
- **Status:** `IMPLEMENTED`
- **Purpose:** Executes both dense semantic retrieval and sparse lexical retrieval in a single query pipeline (`strategy="hybrid"`).
- **Internal Working:** `RAGOrchestrator.retrieve_context` gathers up to `top_k * 2` dense matches and `top_k * 2` sparse matches within the same `project_id` (and optional `paper_ids`), then merges them via Reciprocal Rank Fusion.
- **Note on Dead Modules:** `CrossEncoderReranker` (`reranker.py`), `AcademicQueryRewriter` (`query_rewriter.py`), `ParentChildContextRetriever` (`parent_child.py`), and `RAGRouter` (`routing.py`) exist in `backend/app/rag/` but have **zero callers** in the runtime retrieval pipeline.

### 12. Reciprocal Rank Fusion (RRF)
- **Status:** `IMPLEMENTED`
- **Purpose:** Combines heterogeneous dense cosine ranks and sparse FTS/BM25 ranks without fragile raw score calibration.
- **Internal Working:** `HybridRRFRetriever.reciprocal_rank_fusion(dense_results, sparse_results, rrf_k=60, top_k=10)` accumulates `1.0 / (60 + rank + 1)` across both ranked lists keyed by chunk ID, deduplicating overlapping chunks and sorting descending by fused score.

### 13. RAG-Based Question Answering
- **Status:** `IMPLEMENTED`
- **Purpose:** Answers user questions about a project's uploaded literature strictly grounded in retrieved chunks with page and section citations.
- **How User Interacts:** Via `/chat/[projectId]`, selecting retrieval strategy (`hybrid`, `dense`, `bm25`), submitting prompts, and clicking returned citations. Note: UI citation drawer button `"Open Full Document at Page X"` currently triggers an `alert()`.
- **Internal Working:** Persists user `Message`, runs `rag_orchestrator.retrieve_context` (`top_k=6`), formats `CitationItem` objects via `CitationBuilder` (deduplicated by `paper_id + page_number`, 250-char excerpt), passes top chunks to `llm_service.generate_grounded_answer`, and saves the assistant `Message` + JSON `citations`.
- **Backend / Frontend / DB / APIs:** `backend/app/api/routes/chat.py`, `frontend/src/app/chat/[projectId]/page.tsx`, tables `conversations`, `messages`, routes `POST /api/v1/chat`, `POST /api/v1/chat/assistant`, `GET /api/v1/chat/conversations/{conversation_id}`.
- **Limitations:** Uses deterministic offline excerpt synthesis when no LLM key/Ollama endpoint succeeds rather than surfacing a hard LLM error in chat; UI displays static `"gpt-4o-mini"` label instead of the active user provider.

### 14. LLM Provider Management
- **Status:** `PARTIALLY IMPLEMENTED`
- **Purpose:** Abstracts `OpenAI`, `Google Gemini`, `Groq`, and local `Ollama` with per-user provider selection and structured JSON mode.
- **Internal Working:** `LLMService` (`backend/app/services/llm_service.py`) stores `_user_providers[user_id]` protected by `threading.Lock()` (preventing global state mutation across concurrent users). Exposes `GET /api/v1/chat/providers` and `POST /api/v1/chat/provider/switch`.
- **Limitations:** Per-user provider choice is kept in process memory (resets on backend restart); `frontend/src/app/settings/page.tsx` is local React state only and does **not** call `/chat/providers` or `/chat/provider/switch`; `chat/[projectId]` does not render a provider switcher dropdown. Live execution of Gemini/Groq structured JSON is `NOT VERIFIED` (keys unconfigured); live OpenAI test hit `AuthenticationError`; live Ollama `qwen2.5:3b` returned JSON on a short prompt but timed out at 240s on CPU for full 9-key nested JSON.

### 15. Structured Research Extraction
- **Status:** `IMPLEMENTED` (verified via mocked tests and real PDF parsing; live cloud 9-field run blocked by key/CPU limits)
- **Purpose:** Automatically extracts 9 structured research dimensions (`objective`, `problem_statement`, `methodology`, `models_algorithms`, `datasets`, `evaluation_metrics`, `results`, `limitations`, `future_work`) from every indexed paper.
- **How User Interacts:** Auto-runs after PDF upload when `llm_service.has_configured_provider()` is `True`, or manually via `/workspace/[projectId]` (`"Inspect Analysis"`) -> `/papers/[paperId]` (`"Run Structured Extraction"` / `"Re-Extract 9 Fields"`).
- **Internal Working:** `ResearchExtractionService` prioritizes non-References chunks (or uses paper-scoped Hybrid RAG probes when headings are `"Unknown"`), batches chunks (`<= 6` chunks, `<= 12,000` chars), retries transient `LLMProviderError` up to 2 times (failing fast on non-retryable auth/401/403/config errors), enforces 9-key top-level JSON structure, consolidates multi-batch extractions, validates via `EvidenceValidator`, and stores immutable versions in `paper_analyses`.
- **Backend / Frontend / DB / APIs:** `extraction_service.py`, `schemas/extraction.py`, `papers.py` (`GET /papers/{id}`, `POST /papers/{id}/extract`, `GET /papers/{id}/analysis`), `paper_analyses`, `frontend/src/app/papers/[paperId]/page.tsx`.

### 16. Evidence Validation
- **Status:** `IMPLEMENTED`
- **Purpose:** Prevents LLM hallucinations by verifying every extracted claim against real persisted `DocumentChunk` rows before storage.
- **Internal Working:** Rejects fabricated quotes, mismatched page numbers, cross-paper chunk IDs, and malformed entries; normalizes whitespace, quotes, dashes, ligatures (`ﬁ->fi`, `ﬂ->fl`, etc.), and hyphenation splits; deduplicates `(chunk_id, quote)` pairs; checks numerical token subsets (with thousands-comma normalization) on `results` & `evaluation_metrics`; computes deterministic evidence-quality confidence `[0.25–0.95]`.

### 17. Research Analysis Dashboard (Paper Detail Page)
- **Status:** `IMPLEMENTED`
- **Purpose:** Gives researchers a visual, verifiable view of all 9 extracted fields and their verbatim chunk provenance.
- **How User Interacts:** Clicking `"Inspect Analysis"` in `/workspace/[projectId]` navigates to `/papers/[paperId]`. Users see run badges (`NOT_STARTED`, `PROCESSING`, `COMPLETED`, `PARTIAL`, `FAILED`), telemetry (`provider_used`, `model_used`, `extraction_version`), and 9 field cards showing status, summary, item chips, confidence, and evidence boxes (`quote`, `page_number`, `normalized_section`, `original_section`, `chunk_id`). Auto-polls every 2.5 seconds during ingestion or extraction.

### 18. Paper Comparison
- **Status:** `PARTIALLY IMPLEMENTED` (Frontend `/compare` is `MOCKED`)
- **Purpose:** Displays side-by-side comparison of objective, methodology, dataset, evaluation metrics, results, limitations, and future work across selected papers.
- **Actual Code Reality:** Backend `POST /api/v1/compare` queries real `Paper` rows scoped by `project_id` and returns `Paper.extracted_findings` (which receives synced Phase 1 summaries or ingestion fallback snippets). However, `frontend/src/app/compare/page.tsx` does **not** call `/api/v1/compare` and renders 2 hardcoded synthetic papers.

### 19. Research Gap Analysis
- **Status:** `MOCKED`
- **Purpose:** Intended to detect cross-paper gaps, research questions, experiments, and contradicting evidence.
- **Actual Code Reality:** `POST /api/v1/research-gaps/analyze` persists real DB records in `research_gap_analyses`, `candidate_gaps`, and `gap_evidence`, **but** `ResearchGapEngine._generate_candidate_gaps` in `backend/app/services/gap_analysis.py` never calls `llm_service` or reads chunks—it emits 3 hardcoded gap templates injecting the topic and first 2 paper titles with fabricated page numbers (`"7"`, `"12"`, etc.). Additionally, `frontend/src/app/research-gaps/[projectId]/page.tsx` renders a hardcoded green validation banner inside the Counter-Evidence tab instead of mapping `counterEv`.

### 20. Research Graph
- **Status:** `MOCKED`
- **Purpose:** Intended to extract entities (models, datasets, metrics, papers) and relationships into a queryable knowledge graph.
- **Actual Code Reality:** `GraphEntity` and `GraphRelationship` ORM models exist in `models/graph.py` with **zero callers**. `GET /api/v1/graph/project/{project_id}` constructs `Project` and `Paper` nodes from DB and attaches a synthetic `"Hybrid RAG / Vector Search"` (`Method`) node to every paper. Frontend `/trends/[projectId]` renders this graph via SVG.

### 21. Novelty Analysis
- **Status:** `PARTIALLY IMPLEMENTED`
- **Purpose:** Evaluates similarity of a user's proposed research title/abstract/methodology against existing chunks in the project.
- **Actual Code Reality:** `POST /api/v1/novelty/check` computes real cosine similarity via `embedding_service.embed_query` against `DocumentChunk.embedding` (`sim > 0.30`) and calls `llm_service.generate_grounded_answer` for `synthesized_review`. **However**, if zero chunks exceed `0.30` (or embeddings are absent), it injects a hardcoded paper `"Attention-Driven Multimodal Architectures"`, and `confidence` (`0.92`), `key_differentiators`, and `suggested_refinements` are always static templates. Frontend `/novelty-checker/[projectId]` is wired to this endpoint and pre-fills sample thesis inputs.

### 22. Research Reports (Markdown, IEEEtran LaTeX, Podcast Script)
- **Status:** `PARTIALLY IMPLEMENTED` (Podcast `MOCKED`)
- **Purpose:** Exports project papers and gap records into Markdown reports, IEEEtran LaTeX `.tex`/`.bib` manuscripts (including Overleaf form launch), and audio script summaries.
- **Actual Code Reality:** Markdown (`report_service.py`) and LaTeX (`latex_exporter.py`) deterministically format real DB `Project`, `Paper`, and `CandidateGap` records into `.md` and `.tex`/`.bib` templates (no LLM prose synthesis; `?format=` parameter on `/download` is ignored). `GET /reports/project/{id}/podcast-script` is **mocked** (static 6-turn `"Dr. Alex"` / `"Dr. Taylor"` dialogue played via browser `window.speechSynthesis`).

### 23. Background Processing
- **Status:** `IMPLEMENTED`
- **Purpose:** Executes slow PDF parsing/embedding and LLM structured extraction asynchronously outside HTTP request lifetimes.
- **Internal Working:** Uses FastAPI `BackgroundTasks` invoking `pdf_ingestion_service.process_and_index_paper_background` and `extraction_service.run_extraction_background`, each instantiating and closing an isolated `SessionLocal()` DB session inside `try/finally`. Concurrency/crash safety includes duplicate `PROCESSING` `409 Conflict` rejection and 15-minute stale-run recovery.
- **Limitations:** Runs in-process inside the FastAPI worker (`redis` in `docker-compose.yml` is unused, no Celery/ARQ durable queue); container restarts during an in-flight job require waiting for the 15-minute stale threshold or manual status update.

### 24. User Data Isolation and Security
- **Status:** `IMPLEMENTED`
- **Purpose:** Prevents cross-tenant reads/writes (IDOR), unauthorized extraction triggers, weak production defaults, and secret leakage.
- **Internal Working:** Phase 0/1 controls enforce JWT verification (`DEMO_MODE=False` default), `verify_project_ownership` across projects, papers, extractions, chats, gaps, compare, reports, graph, trends, and novelty; production validator enforcing `>=32`-char `SECRET_KEY`, non-wildcard CORS, and `DEMO_MODE=False`; regex prompt guardrail in `/chat/assistant`; and non-destructive `PaperAnalysis` versioning.

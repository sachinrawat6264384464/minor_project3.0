# COMPLETE PROJECT REPORT

## ResearchLens.ai: Evidence-Grounded AI Research Paper Analysis, Hybrid RAG & Structured Extraction Platform

---

### [COVER PAGE TEMPLATE — FILL DETAILS BEFORE PRINTING]

- **Project Title:** ResearchLens.ai — AI Research Paper Analysis, Hybrid RAG & Structured Research Extraction Platform
- **Submitted By:** *[Student Name 1 — Roll No.]*, *[Student Name 2 — Roll No.]*, *[Student Name 3 — Roll No.]*
- **Under the Guidance of:** *[Guide / Professor Name, Designation]*
- **Department:** *[Department of Computer Science & Engineering / AI & ML]*
- **Institution:** *[College / University Name]*
- **Academic Year:** 2025–2026

---

### [DECLARATION & CERTIFICATE TEMPLATE]

> **Declaration:** We hereby declare that the project work entitled *"ResearchLens.ai — Evidence-Grounded AI Research Paper Analysis, Hybrid RAG & Structured Extraction Platform"* submitted for project exhibition and academic evaluation is an authentic record of engineering work carried out on the repository codebase. All verified implementation statuses, test outputs, and architectural limitations are reported transparently.

---

## Abstract

Reviewing dense academic literature across dozens of multi-page PDF documents is time-consuming and error-prone. Generic AI chatbots frequently lose track of PDF page numbers, confuse exact domain terminology (such as model names, dataset titles, and evaluation metrics), lack multi-tenant project isolation, and hallucinate unsupported empirical claims.

**ResearchLens.ai** addresses these challenges through an authenticated, multi-tenant **Retrieval-Augmented Generation (RAG)** and **Evidence-Grounded Structured Research Extraction** web platform. Built on **Next.js 15 (React 19, TypeScript)** and **FastAPI (Python, SQLAlchemy, Pydantic v2)** with **Neon Serverless PostgreSQL (`pgvector` + Full-Text Search GIN + JSONB)**, the system ingests uploaded PDF manuscripts using **PyMuPDF** typography and layout heuristics (`SectionDetector`) to segment text into canonical academic sections while preserving original headings and page provenance. Documents are split into overlapping 500-word chunks (`overlap=100`) and embedded into 384-dimensional vectors via `BAAI/bge-small-en-v1.5`.

For literature question answering, ResearchLens.ai executes a **dual-path Hybrid Retrieval pipeline** combining `pgvector` HNSW cosine search (`m=16, ef_construction=64`) with PostgreSQL `tsvector` GIN full-text / `BM25Okapi` lexical scoring merged through **Reciprocal Rank Fusion (`k=60`)**. For structured paper analysis, a Phase 1 extraction engine queries configured LLM providers (`OpenAI`, `Google Gemini`, `Groq`, or local `Ollama`) in strict JSON mode to populate **9 research dimensions** (*Objective, Problem Statement, Methodology, Models/Algorithms, Datasets, Evaluation Metrics, Results, Limitations, Future Work*). Every extracted claim is verified post-generation by a deterministic **anti-hallucination `EvidenceValidator`** against stored `DocumentChunk` records (verifying paper ownership, page numbers, verbatim quotes, and numeric consistency) before immutable, versioned storage in `paper_analyses`.

Automated verification confirms 14/14 passing security and Phase 1 extraction tests (with deterministic mocked LLM payloads), 5/5 passing live Neon PostgreSQL Hybrid RAG tests, verified layout segmentation across real 10-page and 18-page academic PDFs, and a clean Next.js 15 production build, while transparently identifying prototype Phase 2+ modules (`ResearchGapEngine`, Knowledge Graph, and `/compare` UI) and live cloud-key constraints for future completion.

---

## Table of Contents

1. [Chapter 1 — Introduction](#chapter-1--introduction)
2. [Chapter 2 — Literature Survey & Competitive Analysis](#chapter-2--literature-survey--competitive-analysis)
3. [Chapter 3 — System Requirements & Development Methodology](#chapter-3--system-requirements--development-methodology)
4. [Chapter 4 — System Architecture & Database Design](#chapter-4--system-architecture--database-design)
5. [Chapter 5 — Core AI, Hybrid RAG & Structured Extraction Implementation](#chapter-5--core-ai-hybrid-rag--structured-extraction-implementation)
6. [Chapter 6 — API Specification & User Interface](#chapter-6--api-specification--user-interface)
7. [Chapter 7 — Testing, Verification & Exhibition Results](#chapter-7--testing-verification--exhibition-results)
8. [Chapter 8 — Conclusion, Limitations & Future Roadmap](#chapter-8--conclusion-limitations--future-roadmap)
9. [References](#references)
10. [Appendix A — Exhibition Viva Q&A Preparation](#appendix-a--exhibition-viva-qa-preparation)

---

## Chapter 1 — Introduction

### 1.1 Background
Scientific and engineering research relies heavily on systematic literature review. Before designing a new experiment, students, PhD scholars, and R&D engineers must search multiple academic databases, read lengthy double-column PDFs, record which datasets and metrics were used, track reported performance benchmarks, and identify explicit author limitations and open research questions. While Large Language Models (LLMs) simplify reading comprehension, naive prompting suffers from context-window limits, unverified paraphrases, dropped page citations, and vendor lock-in.

### 1.2 Problem Statement
Researchers face five recurring engineering and workflow bottlenecks:
1. **Manual Extraction Overhead:** Extracting objectives, methodologies, datasets, evaluation metrics, results, limitations, and future work manually across 10–50 PDFs takes days.
2. **Semantic vs. Keyword Blind Spots:** Pure vector search misses exact technical tokens (e.g., `"BM25Okapi"`, `"PubMedQA"`, `"MRR@10"`), while pure keyword search misses conceptual synonyms.
3. **Citation Hallucination:** Standard LLM responses often fabricate page numbers, blend claims across different papers, or invent quantitative metrics not present in the source passage.
4. **Lack of Structured Provenance:** Copy-pasting chat summaries loses the link between an extracted claim and its original PDF section, heading, chunk, and page.
5. **Multi-Tenant Security & Data Sovereignty:** Uploading unpublished drafts or research corpora requires strict per-user/per-project ownership checks and optional local LLM execution (`Ollama`).

### 1.3 Objectives of the Project
The implemented objectives achieved in **ResearchLens.ai** are:
- Build a **JWT-authenticated, multi-tenant project workspace** where each user's papers, vector chunks, chats, and analyses remain strictly isolated.
- Integrate **multi-source academic paper discovery** (`OpenAlex`, `Semantic Scholar`, `HuggingFace/PapersWithCode`, `SerpAPI`, `Scopus`) alongside validated **PDF upload and SHA-256 deduplication**.
- Implement **layout-aware PDF section detection** (`PyMuPDF` typography/span inspection) and **section-aware chunking** preserving PDF page numbers and section headings.
- Implement **SQL-native Hybrid Retrieval (`pgvector` HNSW cosine + PostgreSQL GIN FTS / `BM25Okapi` + RRF `k=60`)** for grounded literature Q&A.
- Implement **Phase 1 Structured Research Extraction** across **9 standardized research fields** backed by an automated **anti-hallucination `EvidenceValidator`** and versioned PostgreSQL `JSONB` persistence.
- Provide **Markdown, BibTeX, and IEEEtran LaTeX exports** ready for academic authoring workflows.

### 1.4 Scope of the System
This report covers the complete **Phase 0 (Security & Reliability)** and **Phase 1 (Layout-Aware Ingestion, Hybrid RAG, 9-Field Structured Extraction, & Evidence Validation)** engineering stack verified in the repository. Downstream cross-paper synthesis modules—specifically automated cross-paper gap discovery (`ResearchGapEngine`), knowledge graph entity linking (`GraphEntity`), and the multi-paper `/compare` UI matrix—exist currently as early templated prototypes/scaffolding targeted for Phases 2–4.

---

## Chapter 2 — Literature Survey & Competitive Analysis

### 2.1 Existing Ecosystem Review
Modern AI research tools generally specialize in one of three workflows: **(a) PDF Q&A tools** (ChatPDF, NotebookLM), **(b) literature-review extraction matrices** (Elicit, SciSpace), or **(c) academic search and citation graphs** (Consensus, Semantic Scholar, ResearchRabbit, Connected Papers).

### 2.2 Comparative Matrix Against Established Platforms

| Capability | ResearchLens.ai *(Verified Codebase)* | Elicit | SciSpace | Consensus | ResearchRabbit | ChatPDF | NotebookLM |
|---|---|---|---|---|---|---|---|
| **Academic Discovery Index** | `IMPLEMENTED` (`OpenAlex`, `Semantic Scholar`, `HF`, `SerpAPI`, `Scopus`) | Yes (138M+ papers) | Yes | Yes (400M+ papers) | Yes (Seed chaining) | Upload-first | Web/URL/Drive |
| **PDF Upload & Full-Text Parse** | `IMPLEMENTED` (`PyMuPDF` dict; no OCR) | Yes (incl. tables) | Yes | Yes | Seed onboarding only | Yes (incl. OCR) | Yes (multi-format) |
| **Dense Semantic Retrieval** | `IMPLEMENTED` (`BGE-small-384` + `pgvector` HNSW) | Yes | Yes | Yes | Co-citation graph | Yes | Yes |
| **Sparse / Keyword Search** | `IMPLEMENTED` (Postgres FTS GIN + `BM25Okapi`) | Semantic + filters *(Not verified)* | Semantic + keyword *(Not verified)* | Yes (Hybrid + BM25) | Metadata search | Not verified | Not verified |
| **Hybrid RRF Fusion** | `IMPLEMENTED` (`k=60`) | Not verified | Not verified | Yes | N/A | Not verified | Not verified |
| **9-Field Structured Extraction** | `IMPLEMENTED` (Fixed 9-field schema) | Yes (custom columns) | Yes (matrix tables) | Study Snapshots | No | Summary only | Study guides |
| **Deterministic Quote / Page Validator** | `IMPLEMENTED` (`EvidenceValidator`) | Sentence citations shown | Inline citations shown | Excerpt citations shown | N/A | Page jump links | Clickable passage links |
| **Multi-Paper Comparison Matrix** | `PARTIALLY IMPLEMENTED` (Backend real; UI mocked) | Yes | Yes | Collection chat | Timeline/list view | Folder chat | Cross-doc chat |
| **Automated Research Gap Analysis** | `MOCKED` (Phase 2 target) | Multi-paper reports | Thematic synthesis | Consensus Meter + synthesis | Visual citation gaps | Prompt-based | Prompt-based |
| **Knowledge / Citation Graph** | `MOCKED` (`GraphEntity` unused) | No primary focus | Not verified | No primary focus | Interactive network | No | Studio mind tools |
| **Multi-Provider LLM Choice (Cloud + Local)** | `PARTIALLY IMPLEMENTED` (`OpenAI`, `Gemini`, `Groq`, `Ollama`) | Proprietary managed | Proprietary managed | Proprietary managed | N/A | OpenAI SaaS | Google Gemini SaaS |
| **Self-Hostable SQL + Vector DB** | `IMPLEMENTED` (FastAPI + own Postgres) | Cloud SaaS | Cloud SaaS | Cloud SaaS | Cloud SaaS | Cloud SaaS | Google SaaS |

### 2.3 Verified Architectural Differentiation & Gaps
- **Key Differentiators Verified in Code:**
  1. **Post-LLM Anti-Hallucination Gate (`EvidenceValidator`):** Deterministically rejects cross-paper chunk IDs, mismatched page numbers, ungrounded quotes, and unsupported numeric claims before persisting extractions.
  2. **Unified Relational + Vector Storage:** Stores users, projects, chunks, HNSW cosine vectors, GIN full-text vectors, and versioned JSONB extractions inside a single PostgreSQL database (`pgvector`).
  3. **Vendor-Neutral LLM Support:** Supports switching per user across OpenAI, Gemini, Groq, and local Ollama without forcing data lock-in.
- **Where Competitors Are Ahead Today:** Competitors like ChatPDF, Elicit, and ResearchRabbit currently offer mature scanned-PDF OCR, complex financial/numeric table parsing, live interactive citation networks, and cross-paper synthesis tables—forming the exact roadmap priorities for Phases 2–5 of ResearchLens.ai.

---

## Chapter 3 — System Requirements & Development Methodology

### 3.1 Iterative Empirical Engineering Methodology
The project follows an **iterative, milestone-driven architecture** where ingestion, security, retrieval, and extraction layers are decoupled and validated independently:
- **Iteration 0 — Security & Multi-Tenant Hardening:** Removed unauthenticated defaults (`DEMO_MODE=false` by default), enforced HS256 JWT + `verify_project_ownership` IDOR checks across all routes, isolated background SQLAlchemy sessions (`SessionLocal()`), isolated per-user LLM provider state (`threading.Lock`), and validated PDF signatures/sizes.
- **Iteration 1 — Layout-Aware Ingestion & Hybrid RAG (`pgvector` + GIN FTS):** Migrated chunk embeddings from raw JSON arrays to PostgreSQL `Vector(384)` HNSW cosine indexes alongside automated `tsvector` GIN triggers fused via RRF (`k=60`).
- **Iteration 2 (Phase 1) — Structured 9-Field Research Extraction & Provenance:** Added `SectionDetector`, strict Pydantic v2 extraction schemas, bounded batch extraction with Hybrid RAG fallback, deterministic `EvidenceValidator`, versioned `paper_analyses` storage, and `/papers/[paperId]` UI.
- **Upcoming Iterations (Phases 2–5):** Real cross-paper gap synthesis, cross-encoder reranking integration, live entity knowledge graph population, OCR/table parsing, and Redis worker queuing.

### 3.2 Software & Hardware Requirements

| Category | Verified Specification |
|---|---|
| **Frontend Runtime** | Node.js 18+ / 20+, Next.js `^15.0.0`, React `^19.0.0`, TypeScript `^5.4.3`, Tailwind CSS `^3.4.1` |
| **Backend Runtime** | Python 3.11+ (verified on 3.14), FastAPI `>=0.110.0`, Uvicorn `>=0.28.0`, SQLAlchemy `>=2.0.0`, Pydantic `>=2.6.0` |
| **Database** | Neon Serverless PostgreSQL (PostgreSQL 16 + `pgvector` + FTS GIN) or SQLite 3 (dev/test fallback) |
| **AI & PDF Libraries** | `PyMuPDF>=1.23.0`, `sentence-transformers>=2.5.0` (`BAAI/bge-small-en-v1.5`), `numpy`, `rank-bm25`, `openai`, `httpx` |
| **Security & Storage** | `python-jose[cryptography]`, `bcrypt==4.0.1` / `5.0.0` (12-round salt), `boto3` (optional Neon S3) or local `./storage/uploads` |
| **Recommended Hardware** | Minimum 8 GB RAM (for embedding inference & Next.js build); GPU recommended if running local `Ollama` structured extraction |

---

## Chapter 4 — System Architecture & Database Design

### 4.1 High-Level Three-Tier Architecture

```mermaid
flowchart TB
    Browser["Researcher Web Browser"] --> NextUI["Next.js 15 Frontend (Port 3005)"]
    NextUI -->|"REST JSON + Bearer JWT + Multipart PDF"| FastAPI["FastAPI Backend (/api/v1, Port 8000)"]

    subgraph Routers["FastAPI Router Layer (10 Routers)"]
        R1["auth, projects"]
        R2["papers & /{id}/extract, /{id}/analysis"]
        R3["chat, compare, gaps, trends, graph, reports, novelty"]
    end

    FastAPI --> Routers

    subgraph CoreServices["Ingestion, Retrieval & Extraction Services"]
        Ing["PDFIngestionService + SectionDetector (PyMuPDF)"]
        Emb["LocalEmbeddingService (BGE-small-en-v1.5, 384-d)"]
        Rag["RAGOrchestrator (Dense + Sparse + RRF k=60)"]
        Ext["ResearchExtractionService + EvidenceValidator"]
        LLM["LLMService (OpenAI / Gemini / Groq / Ollama)"]
    end

    R2 --> Ing
    R2 --> Ext
    R3 --> Rag
    Ing --> Emb
    Rag --> Emb
    Ext --> Rag
    Ext --> LLM
    R3 --> LLM

    subgraph Persistence["Storage & External APIs"]
        Neon["Neon PostgreSQL (pgvector HNSW + GIN FTS + JSONB)"]
        Obj["Neon S3 Object Storage (boto3) or ./storage/uploads"]
        ExtAPI["OpenAlex / Semantic Scholar / HF Papers / SerpAPI / Scopus"]
    end

    Routers --> Neon
    Ing --> Neon
    Ing --> Obj
    Ext --> Neon
    R2 --> ExtAPI
```

### 4.2 Frontend Architecture (`frontend/`)
- **Routing (`App Router`):** 17 routes spanning showcase pages (`/`, `/architecture`, `/working-architecture`), auth concierge redirects (`/login`, `/register`), and workspace views (`/dashboard`, `/workspace/[projectId]`, `/papers`, `/papers/[paperId]`, `/chat/[projectId]`, `/scholar-studio`, `/research-gaps/[projectId]`, `/novelty-checker`, `/novelty-checker/[projectId]`, `/trends/[projectId]`, `/reports`, `/compare`, `/settings`).
- **Centralized API Client (`frontend/src/lib/api.ts`):** `apiRequest<T>` and `apiUpload<T>` target `NEXT_PUBLIC_API_URL` (`http://localhost:8000/api/v1` default), attach `Authorization: Bearer <token>` from `localStorage`, and raise typed `ApiError` objects cleanly on HTTP failures (`401`, `404`, `409`, `500`) without fabricating offline fake UI responses.

### 4.3 Database Design & Normalization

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
    PAPERS ||--o{ GAP_EVIDENCE : cited_by

    CONVERSATIONS ||--o{ MESSAGES : stores
    RESEARCH_GAP_ANALYSES ||--o{ CANDIDATE_GAPS : produces
    CANDIDATE_GAPS ||--o{ GAP_EVIDENCE : backed_by

    GRAPH_ENTITIES ||--o{ GRAPH_RELATIONSHIPS : source
    GRAPH_ENTITIES ||--o{ GRAPH_RELATIONSHIPS : target
```

#### Key Tables & Production Indexes (14 Tables Total)

| Table | Purpose | Key Columns & Types | Indexes & Constraints |
|---|---|---|---|
| `users` | Accounts & security lockouts | `id` (PK), `email`, `username`, `hashed_password`, `role`, `failed_login_attempts`, `locked_until` | Unique & indexed `email`, `username` |
| `projects` | Multi-tenant workspaces | `id` (PK), `user_id` (FK `users.id`), `title`, `research_topic`, `primary_question` | Cascade delete-orphan to children |
| `papers` | Uploaded/discovered literature | `id` (PK), `project_id` (FK), `doi`, `title`, `authors` (JSON), `year`, `file_hash`, `ingestion_status`, `extracted_findings` (JSON) | Indexed `doi`, `title`, `year`, `file_hash` |
| `paper_sections` | Parsed academic headings | `id` (PK), `paper_id` (FK), `section_name`, `start_page`, `end_page`, `content` | Linked to `papers.id` |
| `document_chunks` | Retrieval chunks, vectors & FTS | `id` (PK), `paper_id` (FK), `project_id` (FK), `chunk_index`, `content`, `section_name`, `page_number`, `embedding` (JSON), `embedding_vec` (`vector(384)`), `tsv_content` (`tsvector`), `chunk_metadata` (JSON) | HNSW cosine (`m=16, ef_construction=64`), GIN (`tsv_content`), trigger `trg_document_chunks_tsv` |
| `paper_analyses` | Versioned Phase 1 extractions | `id` (PK), `paper_id` (FK CASCADE), `project_id` (FK CASCADE), `status`, `extraction_version`, `version_number`, `is_active`, `provider_used`, `model_used`, `extraction_data` (`JSONB`/`JSON`), `error_message` | B-tree `(paper_id)`, `(project_id)`, `(status)`, `(paper_id, is_active)` + Postgres GIN on `extraction_data` |
| `conversations` / `messages` | Grounded RAG chat history | `id` (PK), `project_id` / `conversation_id` (FK), `role`, `content`, `citations` (JSON) | Cascade delete on project/conversation |
| `research_gap_analyses` / `candidate_gaps` / `gap_evidence` | Gap analysis storage | `status`, `topic`, `title`, `category`, `confidence_score`, `excerpt`, `page_number` | Cascade delete (`gap_analysis` currently mocked) |
| `reports` | Markdown literature reports | `id` (PK), `project_id` (FK), `title`, `report_type`, `content_markdown` | Linked to `projects.id` |
| `graph_entities` / `graph_relationships` | Unused KG table scaffolds | `name`, `entity_type`, `relation_type`, `source_id`, `target_id` | Unused at runtime |

---

## Chapter 5 — Core AI, Hybrid RAG & Structured Extraction Implementation

### 5.1 PDF Validation & Background Ingestion
On `POST /api/v1/papers/upload`, the backend sanitizes filenames (`os.path.basename`), enforces `.pdf` extension (`400`), size limit `<= MAX_UPLOAD_SIZE_MB` (default `50 MB`, `413`), `%PDF` magic bytes (`400`), and per-project SHA-256 `file_hash` deduplication before persisting files via `ObjectStorageService` and launching `process_and_index_paper_background` on an isolated `SessionLocal()` session.

### 5.2 Layout-Aware Section Detection (`SectionDetector`)
Instead of fragile regex matching over raw flat text, `SectionDetector` (`backend/app/rag/section_detector.py`) parses PyMuPDF `page.get_text("dict")`:
1. Computes a character-weighted `body_font_size` histogram across all horizontal text lines (`abs(dir_x) >= 0.8`).
2. Filters out image blocks (`type != 0`), rotated margin stamps (e.g., vertical `arXiv:...` watermarks), small footnotes (`font_size < body_font_size - 0.5`), and top/bottom running headers.
3. Strips numerical/Roman prefixes (`NUMBERED_HEADING_RE`, e.g., `"1. INTRODUCTION"`, `"2.1 Proposed Method"`, `"III. EXPERIMENTAL RESULTS"`) and matches `SECTION_ALIAS_PATTERNS` into 15 canonical sections while keeping `original_section` untouched.
4. Prevents author-year bibliography lines inside `References` (`48. Schmidhuber, J., ...`) or hyphenated prose (`self-reference`) from hijacking `Methodology` or `Results`.
5. Assigns unrecognized headings or headerless prose cleanly to `"Unknown"` instead of guessing weakly.

### 5.3 Section-Aware Chunking & 384-d Embeddings
`PDFIngestionService.chunk_paper_pages` splits each `(page_number, segment)` into **500-word chunks with 100-word overlap** (`step = 400`), never crossing page or section boundaries. `LocalEmbeddingService` encodes chunks using **`BAAI/bge-small-en-v1.5`** (L2-normalized **384-dimensional** vectors) and embeds search queries with the BGE retrieval prefix (`"Represent this sentence for searching relevant passages: "`).

### 5.4 Dual-Path Hybrid Retrieval & Reciprocal Rank Fusion (`k=60`)

```mermaid
flowchart TD
    Query["User Query + project_id"] --> DensePath["Dense Vector Path: pgvector 1 - (embedding_vec <=> qvec)"]
    Query --> SparsePath["Sparse Lexical Path: Postgres ts_rank_cd(tsv_content, websearch_to_tsquery)"]
    DensePath -->|"Sparse Returns 0 Hits"| BM25["BM25Okapi Re-Ranking Over Dense Candidates"]
    DensePath --> RRF["Reciprocal Rank Fusion: sum(1 / (60 + rank + 1))"]
    SparsePath --> RRF
    BM25 --> RRF
    RRF --> Out["Top-K Grounded Chunks -> CitationBuilder -> LLMService"]
```

- **Why Hybrid RRF?** Dense cosine search recovers paraphrased concepts, while PostgreSQL FTS / `BM25Okapi` catches exact model names (`BERT`, `CLIP`), datasets (`PubMedQA`, `WikiArt`), and numeric benchmarks (`MRR@10`). Using `k=60` in `HybridRRFRetriever` merges both rank orders smoothly without requiring uncalibrated score scaling. When running under SQLite, `RAGOrchestrator` automatically falls back to NumPy cosine similarity + Python `BM25Okapi`.

### 5.5 Phase 1 Structured Extraction & Anti-Hallucination `EvidenceValidator`
Implemented in `extraction_service.py`, `schemas/extraction.py`, and `evidence_validator.py`:
- **Nine Standardized Fields:** `objective`, `problem_statement`, `methodology`, `models_algorithms`, `datasets`, `evaluation_metrics`, `results`, `limitations`, and `future_work`.
- **Execution Pipeline:** Excludes pure `References` chunks, orders known sections by `PRIORITY_SECTION_ORDER` (or fires 4 paper-scoped Hybrid RAG probes if headings are absent), partitions into bounded batches (`<= 6` chunks, `<= 12,000` chars), requests strict JSON output (`LLMService.generate_structured_json`), enforces top-level 9-key JSON structure (`retryable=True` on malformed output), fails fast on `AuthenticationError`/`401`/`403` (`retryable=False`), and consolidates batches cleanly.
- **Anti-Hallucination Verification (`EvidenceValidator`):**
  1. Verifies every `chunk_id` belongs strictly to `target_paper_id` and matches persisted `page_number`.
  2. Verifies every verbatim `quote` exists in the chunk after normalizing whitespace, smart quotes, dashes, ligatures (`ﬁ` -> `fi`), and line-break hyphen splits.
  3. Verifies numerical tokens on `results` and `evaluation_metrics` (normalizing `1,000` -> `1000`); unsupported summary numbers downgrade `"found"` to `"uncertain"`.
  4. Drops fields with zero surviving evidence to `"not_found"` and computes deterministic evidence-quality confidence (`0.55–0.95` for `found`; `0.25–0.70` for `uncertain`).
  5. **Non-Destructive Versioning:** Keeps prior active `COMPLETED` analyses untouched (`is_active=True`) if a re-extraction fails.

---

## Chapter 6 — API Specification & User Interface

### 6.1 FastAPI Endpoint Summary (10 Routers under `/api/v1`)
- **Authentication (`/auth`):** `POST /register`, `POST /login/json`, `POST /login`, `GET /check-user`, `GET /me`.
- **Projects (`/projects`):** `POST /`, `GET /`, `GET /{project_id}`, `PATCH /{project_id}`, `DELETE /{project_id}`, `POST /{project_id}/share` *(derived hash)*, `GET /{project_id}/collaborators` *(empty stub)*.
- **Papers & Phase 1 Extraction (`/papers`):** `POST /search`, `POST /batch-process`, `POST /`, `POST /upload`, `GET /project/{project_id}`, `GET /{paper_id}`, `POST /{paper_id}/extract`, `GET /{paper_id}/analysis`, `GET /{paper_id}/bibtex`.
- **Hybrid RAG Chat (`/chat`):** `POST /assistant`, `POST /`, `GET /providers`, `POST /provider/switch`, `GET /conversations/{conversation_id}`.
- **Insights & Exports (`/compare`, `/research-gaps`, `/trends`, `/graph`, `/reports`, `/novelty`):** `POST /compare`, `POST /research-gaps/analyze` *(mocked)*, `GET /research-gaps/{id}`, `GET /research-gaps/project/{id}`, `GET /trends/project/{id}`, `GET /graph/project/{id}` *(mocked)*, `POST /reports`, `GET /reports/project/{id}`, `GET /reports/{id}/download`, `GET /reports/project/{id}/latex`, `GET /reports/project/{id}/download-latex`, `GET /reports/project/{id}/podcast-script` *(mocked)*, `POST /novelty/check`.

### 6.2 Sequence Flow: Upload -> Indexing -> Phase 1 Extraction -> UI

```mermaid
sequenceDiagram
    participant U as "User (Next.js)"
    participant API as "FastAPI /papers"
    participant BG as "BackgroundTasks (SessionLocal)"
    participant Ext as "ExtractionService + EvidenceValidator"
    participant DB as "Neon PostgreSQL"

    U->>API: "POST /papers/upload (PDF + Bearer JWT)"
    API->>DB: "Save Paper (PROCESSING)"
    API-->>U: "200 OK (Paper Metadata)"
    API->>BG: "Dispatch process_and_index_paper_background"
    BG->>DB: "Save PaperSections + DocumentChunks (384-d + tsvector) -> INDEXED"
    BG->>Ext: "Run execute_extraction (if default provider configured)"
    Ext->>DB: "Persist Validated PaperAnalysis (COMPLETED / PARTIAL / FAILED)"
    U->>API: "Poll GET /papers/{id}/analysis (every 2.5s)"
    API-->>U: "Render 9 Fields + Verbatim Page/Chunk Evidence"
```

---

## Chapter 7 — Testing, Verification & Exhibition Results

### 7.1 Automated & Empirical Test Summary

| Verification Check | Scope & Mode | Observed Result |
|---|---|---|
| `pytest tests/test_phase1_extraction.py` (**8 tests**) | Section detection (headers, multi-page, `"Unknown"`, bibliography/watermark guard), Pydantic invariants, `EvidenceValidator` (quotes, pages, cross-paper rejection, ligatures, comma numbers), retries, auth fail-fast, stale `PROCESSING` recovery, 4-provider contracts, IDOR (`404`/`401`) | **PASSED (8/8)** *(deterministic mock LLM payloads, SQLite)* |
| `pytest tests/test_phase0_security.py` (**6 tests**) | Production config guardrails, `401` enforcement, explicit `DEMO_MODE`, cross-tenant IDOR prevention, per-user concurrent LLM provider isolation, background PDF upload validation & Hybrid RAG chat | **PASSED (6/6)** *(combined run `14 passed in 16.04s`)* |
| `pytest tests/test_hybrid_retrieval.py` (**5 tests**) | Live Neon PostgreSQL connection, Dense `pgvector` search, Sparse Postgres FTS search, Hybrid RRF (`k=60`) citations, cross-project isolation (`0` leaks) | **PASSED (5/5 in 57.69s)** *(offline HF cache; cold hub download earlier hit idle SSL timeout)* |
| Genuine Multi-Page PDF Parse | Direct verification on `a3616d67...pdf` (**18 pages, 35 chunks**) and `8a0a86f9...pdf` (**10 pages, 30 chunks**) | **PASSED** — clean section boundaries, zero reference/watermark leaks |
| Live LLM Providers | OpenAI (`gpt-4o-mini`), Ollama (`qwen2.5:3b`), Gemini, Groq | OpenAI failed `AuthenticationError` (`401`); Gemini/Groq unconfigured; Ollama returned JSON on short prompt (`12.79s` warm / `119s` pre-fix Abstract) and hit `240s` CPU `ReadTimeout` on full 9-key nested JSON |
| Neon DDL Migration | `migrate_paper_analysis.py` against live Neon PostgreSQL | **PASSED** — `paper_analyses` table, FKs, and 5 indexes (incl. `JSONB` GIN) verified |
| Frontend Build & Type Check | `npx tsc --noEmit` + `npm run build` (Next.js 15) | **PASSED (`exit 0`, `33.6s`, `15/15` static routes)**; `npm run lint` unconfigured (`NOT VERIFIED`) |

### 7.2 Transparent Feature Implementation Status
- **Production-Verified Core (`IMPLEMENTED`):** Auth/JWT, Project Isolation, Validated PDF Upload, Layout Section Detection, Chunking & 384-d Embeddings, Hybrid RAG Chat (`pgvector` + GIN FTS + RRF `k=60`), Phase 1 9-Field Extraction + `EvidenceValidator`, `/papers/[paperId]` UI, BibTeX/Markdown/LaTeX exports.
- **Prototype / Partial Modules (`PARTIALLY IMPLEMENTED` / `MOCKED`):** `ResearchGapEngine` (`gap_analysis.py`), Knowledge Graph (`/graph`), `/compare` frontend UI, `/podcast-script`, `/trends` `top_themes`, `/settings` local-only preferences, and unused RAG optimization files (`reranker.py`, `query_rewriter.py`, `parent_child.py`, `routing.py`).

---

## Chapter 8 — Conclusion, Limitations & Future Roadmap

### 8.1 Conclusion
**ResearchLens.ai** establishes a secure, modular, evidence-grounded foundation for academic literature intelligence. By unifying layout-aware PDF parsing (`PyMuPDF`), PostgreSQL-native Hybrid Retrieval (`pgvector` HNSW + FTS GIN + RRF `k=60`), multi-provider structured extraction, and deterministic chunk-level verification (`EvidenceValidator`), the platform eliminates unverified citation guessing across its core Q&A and 9-field analysis workflows.

### 8.2 Current Limitations
1. Scanned image-only PDFs lack OCR (`type != 0` blocks skipped); complex equations/tables are linearized as plain text.
2. Full 9-key nested JSON generation requires hosted cloud LLM credentials or GPU acceleration (CPU-only 3B local models time out at `240s`).
3. Downstream synthesis routes (`ResearchGapEngine`, `Graph`, `/compare` UI) remain templated/mocked pending Phase 2–4 upgrades.
4. Background tasks execute in-process (`redis` in `docker-compose.yml` unused); per-user LLM selections are stored in memory; JWT resides in `localStorage`.

### 8.3 Future Roadmap
- **Phase 2:** Connect `ResearchGapEngine` and `/compare` UI directly to persisted Phase 1 `PaperAnalysis` JSONB records for real, evidence-backed cross-paper comparison and gap detection.
- **Phase 3:** Wire existing `CrossEncoderReranker` (`BAAI/bge-reranker-base`), `AcademicQueryRewriter`, and `ParentChildContextRetriever` with Recall@5/10 and MRR@10 evaluation benchmarks.
- **Phase 4:** Populate real `GraphEntity` and `GraphRelationship` tables from extracted models, datasets, and metrics.
- **Phase 5:** Add scanned-PDF OCR, structured table extraction, embedded PDF page-jump viewer, Redis worker queue scaling, and ESLint/Docker CI setups.

---

## References

1. **Sentence-Transformers / BGE Embeddings:** Xiao, S., et al., *C-Pack: Packaged Resources To Advance General Chinese Embedding (BAAI/bge-small-en-v1.5)*, HuggingFace / BAAI.
2. **Reciprocal Rank Fusion:** Cormack, G. V., Clarke, C. L. A., & Buettcher, S. (2009). *Reciprocal rank fusion outperforms condorcet and individual rank learning methods*. SIGIR 2009 (`k=60`).
3. **FastAPI & Pydantic v2 Documentation:** [https://fastapi.tiangolo.com](https://fastapi.tiangolo.com) & [https://docs.pydantic.dev](https://docs.pydantic.dev).
4. **pgvector (PostgreSQL Vector Similarity & HNSW):** [https://github.com/pgvector/pgvector](https://github.com/pgvector/pgvector).
5. **PyMuPDF (`fitz`):** [https://pymupdf.readthedocs.io](https://pymupdf.readthedocs.io).
6. **Official Competitor References:** Elicit ([https://elicit.com](https://elicit.com)), SciSpace ([https://scispace.com](https://scispace.com)), Consensus ([https://consensus.app](https://consensus.app)), ResearchRabbit ([https://www.researchrabbit.ai](https://www.researchrabbit.ai)), Semantic Scholar ([https://www.semanticscholar.org](https://www.semanticscholar.org)), Connected Papers ([https://www.connectedpapers.com](https://www.connectedpapers.com)), ChatPDF ([https://www.chatpdf.com](https://www.chatpdf.com)), Google NotebookLM ([https://notebooklm.google](https://notebooklm.google)).

---

## Appendix A — Exhibition Viva Q&A Preparation

Use these crisp, repository-verified answers during the live project exhibition:

1. **Q: How is ResearchLens.ai different from just uploading a PDF to ChatGPT?**
   - **A:** ChatGPT handles ad-hoc chats without multi-paper SQL project workspaces, hybrid `pgvector` + FTS GIN indexing, or a deterministic post-LLM verification gate. In ResearchLens.ai, every claim in our 9-field structured extraction must pass `EvidenceValidator` checking actual database `chunk_id`, `page_number`, verbatim normalized quote match, and numerical consistency—or it is automatically downgraded/rejected.
2. **Q: Why did you choose Hybrid Retrieval (Dense + Sparse) with RRF `k=60`?**
   - **A:** Academic queries contain both conceptual ideas (e.g., *"domain generalization"* -> caught by 384-d `BGE-small` cosine search) and exact tokens (e.g., *"PubMedQA"*, *"BM25Okapi"*, *"F1"* -> caught by PostgreSQL `tsvector` GIN FTS). Raw cosine scores and BM25/ts_rank scores live on incompatible numeric scales, so Reciprocal Rank Fusion (`sum(1 / (60 + rank + 1))`) merges ranks stably without score calibration drift.
3. **Q: What do `chunk_size=500` words and `overlap=100` words do?**
   - **A:** Each PDF page segment is split into 500-word windows stepping forward by 400 words so consecutive chunks share 100 overlapping boundary words. That prevents sentences or definitions near a chunk edge from being cut in half while keeping each chunk cleanly under the 512-token `BGE-small` embedding limit.
4. **Q: What does the HNSW index `(m=16, ef_construction=64)` mean?**
   - **A:** HNSW (Hierarchical Navigable Small World) builds a multi-layer proximity graph inside PostgreSQL `pgvector` for fast Approximate Nearest Neighbor search. `m=16` controls up to 16 bi-directional graph links per node (balancing speed and memory), and `ef_construction=64` sets the candidate search width while building the graph for high recall.
5. **Q: How do you prevent LLM hallucination when a paper does not mention Limitations or Datasets?**
   - **A:** Both the system prompt and Pydantic validator (`ExtractedField`) enforce that `not_found` fields must contain zero text, items, or evidence. If an LLM invents a quote, cites another paper's chunk, or gets a page number wrong, `EvidenceValidator` strips it and marks the field `not_found` (or downgrades unsupported numeric claims to `uncertain`).
6. **Q: Which parts of the project are fully implemented today vs. planned next?**
   - **A:** User auth, project isolation, PDF validation/upload, layout `SectionDetector`, `pgvector` + FTS Hybrid RAG chat, 9-field Phase 1 Extraction + `EvidenceValidator`, and Markdown/LaTeX/BibTeX exports are implemented and tested. Automated cross-paper `ResearchGapEngine`, real Knowledge Graph extraction, cross-encoder reranking, and scanned OCR are prototype/roadmap phases documented clearly in our project report.

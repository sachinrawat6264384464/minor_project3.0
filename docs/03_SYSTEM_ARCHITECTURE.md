# 03 — Complete System Architecture

## 1. Architectural Overview

ResearchLens.ai follows a decoupled two-tier web architecture (**Next.js 15 App Router** frontend + **FastAPI** asynchronous Python backend) backed by **Neon Serverless PostgreSQL (`pgvector` + FTS GIN)** in production or **SQLite** in isolated local/test runs, plus multi-provider LLM connectors (`OpenAI`, `Gemini`, `Groq`, `Ollama`).

```mermaid
flowchart TB
    User["Researcher Browser"] --> Next["Next.js 15 Frontend (React 19, TypeScript, Tailwind CSS)"]
    Next -->|"REST JSON + Bearer JWT + Multipart PDF"| FastAPI["FastAPI Backend (/api/v1)"]

    subgraph BackendCore["FastAPI Application Layer (10 Routers)"]
        Auth["auth & projects"]
        Papers["papers & extraction endpoints"]
        Chat["chat (RAG QA + provider switch)"]
        Insights["compare, gaps, graph, trends, reports, novelty"]
    end

    FastAPI --> BackendCore

    subgraph Processing["Ingestion, RAG & Extraction Services"]
        Ingest["PDFIngestionService (PyMuPDF + SectionDetector)"]
        Embed["LocalEmbeddingService (BAAI/bge-small-en-v1.5, 384-d)"]
        HybridRAG["RAGOrchestrator (Dense + Sparse + RRF k=60)"]
        Extract["ResearchExtractionService + EvidenceValidator"]
        LLM["LLMService (OpenAI / Gemini / Groq / Ollama)"]
    end

    Papers --> Ingest
    Papers --> Extract
    Chat --> HybridRAG
    HybridRAG --> Embed
    Ingest --> Embed
    Extract --> HybridRAG
    Extract --> LLM
    Chat --> LLM

    subgraph Storage["Persistence & External Services"]
        PG["PostgreSQL (pgvector HNSW + GIN FTS + JSONB)"]
        S3["Neon Object Storage (boto3 S3) or ./storage/uploads"]
        ExtAPI["OpenAlex / Semantic Scholar / HF Papers / SerpAPI / Scopus"]
    end

    BackendCore --> PG
    Ingest --> PG
    Ingest --> S3
    Extract --> PG
    Papers --> ExtAPI
```

*Explanation:* Users interact exclusively with the Next.js frontend, which forwards JWT-authenticated JSON and multipart PDF requests to FastAPI. Slow PDF parsing, embedding, and 9-field LLM extraction run via FastAPI `BackgroundTasks` using independent SQLAlchemy sessions, persisting vector chunks and JSONB analyses cleanly into PostgreSQL.

---

## 2. Layer-by-Layer Architecture

### Frontend Layer (`frontend/`)
- **Framework & Language:** Next.js `^15.0.0` (App Router, `reactStrictMode: false` in `frontend/next.config.mjs`), React `^19.0.0`, TypeScript `^5.4.3`, Tailwind CSS `^3.4.1`.
- **Routing & Pages (17 routes):**
  - Public showcase & auth redirects: `/`, `/login`, `/register`, `/architecture`, `/working-architecture`.
  - Authenticated research workflow routes: `/dashboard`, `/workspace/[projectId]`, `/papers/[paperId]`, `/chat/[projectId]`, `/scholar-studio`, `/papers`, `/research-gaps/[projectId]`, `/novelty-checker`, `/novelty-checker/[projectId]`, `/trends/[projectId]`, `/reports`, `/compare`, `/settings`.
- **Components & State Management:** Uses standard React hooks (`useState`, `useEffect`, `useCallback`, `useRef`) plus `localStorage` (`"token"`, `"user"`, `"candidate_auth_lockout_until"`) and browser `CustomEvent("open-auth-concierge")` via `FloatingRAGBot.tsx`. *(Note: `zustand`, `@tanstack/react-query`, `react-hook-form`, `zod`, and `react-markdown` exist in `package.json` but currently have zero imports in `src/`.)*
- **API Integration (`frontend/src/lib/api.ts`):** Centralized `apiRequest<T>` and `apiUpload<T>` helpers prefixing `NEXT_PUBLIC_API_URL` (default `http://localhost:8000/api/v1`), attaching `Authorization: Bearer <token>`, and throwing typed `ApiError(message, status)` without mocking backend failures.
- **Loading & Error Handling:** Workspace pages surface explicit `401` sign-in prompts, API error banners, and polling timers (`/papers/[paperId]` polls every 2.5s while ingesting/extracting). Minor inconsistencies exist on `/dashboard`, `/workspace`, and `/scholar-studio` where form actions still use `window.alert()`.

### Backend Layer (`backend/`)
- **Framework:** FastAPI (`>=0.110.0,<1.0.0`) served by Uvicorn (`>=0.28.0,<1.0.0`), Pydantic v2 (`>=2.6.0,<3.0.0`), SQLAlchemy `>=2.0.0,<3.0.0`.
- **Application Setup (`backend/app/main.py`):** Configures explicit CORS origins (`BACKEND_CORS_ORIGINS`), initializes database & migrations on startup (`init_db`), exposes unauthenticated `GET /health`, and mounts 10 modular routers under `/api/v1`.
- **Services & RAG Separation:** Routers delegate domain workflows to services (`pdf_ingestion.py`, `extraction_service.py`, `llm_service.py`, `paper_discovery.py`, `storage_service.py`, `report_service.py`, `latex_exporter.py`, `gap_analysis.py`) and RAG modules (`section_detector.py`, `embeddings.py`, `orchestrator.py`, `hybrid_retriever.py`, `bm25_retriever.py`, `citation_builder.py`, `evidence_validator.py`).
- **Session Lifecycle (`backend/app/db/session.py`):** Request-scoped DB access injects `Depends(get_db)`. Background jobs (`process_and_index_paper_background`, `run_extraction_background`) explicitly instantiate and close independent `SessionLocal()` sessions so closed request sessions never cause detached/concurrent transaction failures.
- **Authentication & Isolation (`backend/app/api/routes/auth.py`):** Shared `get_current_user` (JWT Bearer verification, strict `DEMO_MODE=False` default) and `verify_project_ownership(db, project_id, current_user)` protect tenant data.

### Database Layer (`backend/app/models/`, `backend/app/db/`)
- **Primary Database:** PostgreSQL (hosted on **Neon Serverless PostgreSQL** via `psycopg2-binary` with `pool_pre_ping=True, pool_recycle=300`) with `pgvector` extension (`Vector(384)`) + PostgreSQL English Full-Text Search (`tsvector` + trigger + GIN index).
- **Local/Test Fallback:** SQLite (`sqlite:///./research_platform.db` or in-memory `StaticPool` in tests), automatically falling back to NumPy cosine similarity and Python BM25Okapi when `pgvector`/`tsvector` SQL is unavailable.
- **Tables (13):** `users`, `projects`, `papers`, `paper_sections`, `paper_analyses` (JSONB + GIN), `document_chunks` (`embedding_vec vector(384)` HNSW cosine index + `tsv_content` GIN index), `conversations`, `messages`, `research_gap_analyses`, `candidate_gaps`, `gap_evidence`, `graph_entities` *(unused)*, `graph_relationships` *(unused)*, and `reports` (total 14 tables including both graph tables). Full schema details are in [06_DATABASE_AND_DATA_MODELS.md](./06_DATABASE_AND_DATA_MODELS.md).

### AI/ML Layer (`backend/app/rag/`, `backend/app/services/`)
- **Embeddings:** `BAAI/bge-small-en-v1.5` (384-d normalized vectors via `sentence-transformers`), with deterministic hash fallback if model weights are disabled.
- **Retrieval:** Dual-path Dense (`pgvector` HNSW cosine `<=>`) + Sparse (PostgreSQL `ts_rank_cd` / `BM25Okapi`) combined with Reciprocal Rank Fusion (`k=60`).
- **LLM Abstraction (`LLMService`):** Unified async layer supporting `OpenAI` (`AsyncOpenAI`, default `gpt-4o-mini`), `Google Gemini` (REST v1beta, default `gemini-1.5-flash`), `Groq` (REST OpenAI-compatible, default `llama-3.3-70b-versatile`), and `Ollama` (local REST, default `llama3:latest`), isolated per `user_id` under `threading.Lock`.
- **Grounding & Validation:** `EvidenceValidator` verifies chunk ownership, page numbers, normalized verbatim quotes, and numeric consistency against `DocumentChunk` rows before marking extraction fields `found` or `uncertain`.

### Infrastructure & External Integrations
- **Environment Configuration (`backend/app/core/config.py`):** Pydantic `BaseSettings` reading `.env` with startup security guardrails when `ENVIRONMENT="production"`.
- **File Storage (`backend/app/services/storage_service.py`):** Optional Neon S3-compatible object storage via `boto3`, defaulting cleanly to local filesystem (`./storage/uploads`).
- **Container & Deployment Note:** `docker-compose.yml` defines `postgres` (`pgvector/pgvector:pg16`), `redis` (`redis:7-alpine`), `backend`, and `frontend`, **however** Redis is unused in Python code and `backend/Dockerfile` / `frontend/Dockerfile` are not present in the repository yet.

---

## 3. Verified Technology Stack Matrix

| Category | Technology / Package | Status | Responsibility in Project | Where Used |
|---|---|---|---|---|
| **Frontend Framework** | Next.js `^15.0.0`, React `^19.0.0`, TypeScript `^5.4.3` | Active | App Router pages, SSR/CSR React UI, strict type checking | `frontend/src/**` |
| **Frontend Styling & UI** | Tailwind CSS `^3.4.1`, `lucide-react`, `recharts`, `framer-motion` | Active | Design system, icons, trend AreaChart (`/trends/[projectId]`), landing visuals | `frontend/src/app/**`, `components/landing/**` |
| **Frontend Declared (Unused)** | `zustand`, `@tanstack/react-query`, `react-hook-form`, `zod`, `react-markdown` | Unused | Installed in `package.json` with zero source imports | `frontend/package.json` |
| **Backend API** | FastAPI `>=0.110.0`, Uvicorn, Pydantic v2, `pydantic-settings` | Active | Async REST API, request/response validation, OpenAPI schema, `BackgroundTasks` | `backend/app/main.py`, `routes/*`, `schemas/*` |
| **ORM & Migrations** | SQLAlchemy `>=2.0.0`, custom SQL migrations | Active | Relational models, JSON/JSONB polymorphism, Neon `vector`/`GIN` migrations | `backend/app/models/*`, `backend/app/db/*` |
| **Database** | Neon PostgreSQL (`psycopg2-binary`, `pgvector`), SQLite | Active | Persistent relational store, HNSW vector search, FTS GIN index, local test DB | `backend/app/db/session.py`, `rag/orchestrator.py` |
| **PDF Intelligence** | PyMuPDF (`PyMuPDF>=1.23.0`) | Active | Font/span dict parsing, layout heading detection, page extraction | `backend/app/rag/section_detector.py`, `services/pdf_ingestion.py` |
| **Embeddings & Search** | `sentence-transformers` (`BAAI/bge-small-en-v1.5`), `numpy`, `rank-bm25` | Active | 384-d embeddings, fallback cosine similarity, BM25Okapi lexical scoring | `backend/app/rag/embeddings.py`, `bm25_retriever.py`, `novelty.py` |
| **LLM Clients** | `openai` (`AsyncOpenAI`), `httpx` | Active | Structured JSON extraction and grounded QA across OpenAI, Gemini, Groq, Ollama | `backend/app/services/llm_service.py` |
| **Security & Auth** | `python-jose[cryptography]`, `bcrypt` (`4.0.1` constraint) | Active | HS256 JWT signing/decoding, 12-round salted password hashing | `backend/app/core/security.py`, `routes/auth.py` |
| **Object Storage** | `boto3`, local FS fallback | Active | S3-compatible PDF persistence or `./storage/uploads` | `backend/app/services/storage_service.py` |
| **Backend Declared / Unused** | `alembic`, `passlib`, `scikit-learn`, `networkx`, `jinja2`, `psycopg`, `redis` (`docker-compose`) | Unused at runtime | Declared in `requirements.txt` / `docker-compose.yml`; not imported by active runtime flows | `backend/requirements.txt`, `docker-compose.yml` |
| **Testing** | `pytest`, `pytest-asyncio`, FastAPI `TestClient` | Active | Phase 0 security, Phase 1 extraction/validation, Hybrid RAG Neon integration tests | `backend/tests/*` |

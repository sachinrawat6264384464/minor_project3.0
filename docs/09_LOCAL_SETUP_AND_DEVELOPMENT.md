# 09 — Local Setup & Development Guide

This guide uses the exact dependencies, scripts, ports, and environment variables verified in the repository.

---

## 1. Prerequisites

- **Python:** 3.11+ (verified in environment on Python 3.14)
- **Node.js & npm:** Node.js 18+ / 20+ (`frontend` targets React 19 + Next.js 15)
- **PostgreSQL + `pgvector` (Recommended for Hybrid Vector + FTS):** Neon Serverless PostgreSQL or local PostgreSQL 16 with `vector` extension (SQLite works out-of-the-box for basic local dev/tests)
- **LLM Access (At Least One):** OpenAI API key, Google Gemini API key, Groq API key, or local Ollama instance (`http://localhost:11434`)
- **Git**

---

## 2. Repository Structure Overview

```text
minor3.0/
├── backend/
│   ├── app/
│   │   ├── api/routes/       # FastAPI routers (auth, projects, papers, chat, compare, gaps, trends, graph, reports, novelty)
│   │   ├── core/             # config.py (Settings), security.py (JWT/bcrypt)
│   │   ├── db/               # session.py, init_db.py, migrate_vector_fts.py, migrate_paper_analysis.py
│   │   ├── models/           # SQLAlchemy ORM models
│   │   ├── rag/              # section_detector, embeddings, bm25_retriever, hybrid_retriever, orchestrator, citation_builder, evidence_validator
│   │   ├── schemas/          # Pydantic request/response schemas
│   │   ├── services/         # pdf_ingestion, extraction_service, llm_service, paper_discovery, report_service, latex_exporter, storage_service, gap_analysis
│   │   └── main.py           # FastAPI entrypoint
│   ├── tests/                # pytest suites (test_phase0_security.py, test_phase1_extraction.py, test_hybrid_retrieval.py)
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── app/              # Next.js 15 App Router pages
│   │   ├── components/       # UI components, layout, landing 3D/canvas scenes
│   │   ├── lib/api.ts        # API_BASE_URL + Bearer fetch helpers
│   │   └── types/index.ts    # TypeScript interfaces
│   ├── package.json
│   └── next.config.mjs
├── docs/                     # Documentation package
└── docker-compose.yml        # Multi-container draft (note: Dockerfiles are not yet created)
```

---

## 3. Backend Setup (`backend/`)

### Step 1: Create Virtual Environment & Install Dependencies
```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Step 2: Configure Environment Variables (`backend/.env`)
Copy `backend/.env.example` to `backend/.env` and replace all placeholders with your own non-secret values or private keys:

```env
PROJECT_NAME="ResearchLens.ai (AI Research Intelligence Platform)"
VERSION="1.0.0"
API_V1_STR="/api/v1"
ENVIRONMENT="development"
DEMO_MODE=false

# Use >= 32 random chars in staging/production
SECRET_KEY=replace_with_a_strong_random_secret_key

ACCESS_TOKEN_EXPIRE_MINUTES=10080

# Database: PostgreSQL (Neon / pgvector) OR SQLite fallback
DATABASE_URL=your_database_connection_string

# Academic Search APIs (Optional — OpenAlex & HF Papers work without keys)
SERPAPI_API_KEY=your_optional_serpapi_key
SEMANTIC_SCHOLAR_API_KEY=your_optional_semantic_scholar_key
SCOPUS_API_KEY=your_optional_scopus_key

# Primary LLM Configuration ("openai" | "gemini" | "groq" | "ollama")
AI_PROVIDER="openai"
OPENAI_API_KEY=your_openai_api_key
LLM_MODEL="gpt-4o-mini"
GEMINI_API_KEY=your_optional_gemini_key
GEMINI_MODEL="gemini-1.5-flash"
GROQ_API_KEY=your_optional_groq_key
GROQ_MODEL="llama-3.3-70b-versatile"
OLLAMA_BASE_URL="http://localhost:11434"
OLLAMA_MODEL="llama3:latest"

# Embeddings & Storage
EMBEDDING_MODEL_NAME="BAAI/bge-small-en-v1.5"
USE_LOCAL_EMBEDDINGS=true
UPLOAD_DIR="./storage/uploads"
MAX_UPLOAD_SIZE_MB=50

# Optional Neon S3 Object Storage
NEON_OBJECT_STORAGE_ENDPOINT=your_optional_s3_endpoint
NEON_OBJECT_STORAGE_BUCKET=your_optional_bucket
NEON_OBJECT_STORAGE_ACCESS_KEY=your_optional_access_key
NEON_OBJECT_STORAGE_SECRET_KEY=your_optional_secret_key
```

> [!WARNING]
> Never commit `.env` or `.env.local` files to Git, and never set `DEMO_MODE=true` or placeholder `SECRET_KEY` values when `ENVIRONMENT="production"`.

### Step 3: Run Database Migrations & Start FastAPI
Startup (`app/main.py`) runs `init_db()` automatically, or you can invoke migrations explicitly:
```powershell
# From backend/
python -m app.db.migrate_vector_fts
python -m app.db.migrate_paper_analysis

# Start development server on http://localhost:8000
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```
API docs will be available at `http://localhost:8000/docs` and `GET http://localhost:8000/health`.

---

## 4. Frontend Setup (`frontend/`)

### Step 1: Install Packages
```powershell
cd frontend
npm install
```

### Step 2: Configure `frontend/.env.local`
```env
NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1
```

### Step 3: Start Development Server
Verified script in `frontend/package.json` runs Next.js on **port `3005`** (`--max-old-space-size=4096`):
```powershell
npm run dev
```
Open `http://localhost:3005`.

### Production Build & Type Check
```powershell
npx tsc --noEmit
npm run build
npm run start
```

---

## 5. Running Backend Tests

```powershell
cd backend
pytest tests/test_phase0_security.py tests/test_phase1_extraction.py -v

# Optional Neon PostgreSQL Hybrid RAG test (requires configured Postgres DATABASE_URL)
pytest tests/test_hybrid_retrieval.py -v
```

---

## 6. Troubleshooting

| Issue | Likely Cause | Fix |
|---|---|---|
| `ValueError: Production configuration error` on startup | `ENVIRONMENT="production"` with weak `SECRET_KEY`, `DEMO_MODE=true`, or `*` CORS | Provide a 32+ character `SECRET_KEY`, set `DEMO_MODE=false`, and use explicit origins in `BACKEND_CORS_ORIGINS` |
| `OPENAI_API_KEY` fails structured extraction (`AuthenticationError`) | Missing, placeholder, or expired OpenAI key in `.env` | Replace `OPENAI_API_KEY` or switch `AI_PROVIDER` / pass a configured provider (`gemini`, `groq`, `ollama`) |
| Local Ollama extraction hits `ReadTimeout` | Small local models on CPU need >90s for full 9-field nested JSON batches | Run Ollama with GPU acceleration or use cloud API (`OpenAI` / `Groq` / `Gemini`) |
| `401 Unauthorized` on frontend API calls | `DEMO_MODE=false` and missing/expired JWT in `localStorage` | Click Sign In (`/?auth=login`) to authenticate via `FloatingRAGBot` |
| `test_hybrid_retrieval.py` hangs or hits `OperationalError` | First download of `BAAI/bge-small-en-v1.5` from HuggingFace Hub took long, dropping Neon idle SSL | Wait for cache warmup or set `$env:HF_HUB_OFFLINE="1"` after initial model cache |
| `npm run lint` asks interactive configuration question | ESLint is not configured in `frontend/` yet | Use `npx tsc --noEmit` & `npm run build` until ESLint is initialized |
| `docker compose up` fails on build | `docker-compose.yml` references `./backend/Dockerfile` and `./frontend/Dockerfile` which do not exist yet | Run backend (`uvicorn`) and frontend (`npm run dev`) natively as shown above |

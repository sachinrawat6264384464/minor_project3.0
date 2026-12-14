# ResearchLens.ai — Presentation & Stakeholder Slide Deck Content

Use this presentation-ready outline for project defenses, mentor reviews, and architecture walkthroughs. Every statement distinguishes verified current capabilities from planned Phase 2+ milestones.

---

## Slide 1 — Title & Vision
- **Title:** ResearchLens.ai — Evidence-Grounded Academic Research & Hybrid RAG Platform
- **Tagline:** From Unstructured Research PDFs to Verifiable Structured Evidence
- **Core Stack:** Next.js 15 • React 19 • FastAPI • Neon PostgreSQL (`pgvector` + GIN FTS) • `BAAI/bge-small-en-v1.5` • PyMuPDF

## Slide 2 — The Problem in Academic Literature Review
- Researchers spend weeks manually reading dense multi-page PDFs to locate objectives, datasets, baselines, and limitations.
- Generic AI chatbots lack project-scoped memory, blur exact terminology (`BM25`/acronyms), drop page numbers, and frequently hallucinate citations or numbers.
- No standardized verification gate checks whether an LLM's cited quote actually exists in the paper.

## Slide 3 — Our Solution & User Workflow
1. **Sign In & Isolate Workspaces:** JWT + 12-round `bcrypt` authentication with per-user project boundaries (`/dashboard`).
2. **Discover or Upload Papers:** Academic search (`OpenAlex`, `Semantic Scholar`, `HF Papers`, `SerpAPI`, `Scopus`) + validated PDF upload (`<= 50 MB`, `%PDF` signature, SHA-256 deduplication).
3. **Layout-Aware Ingestion:** PyMuPDF `SectionDetector` + 500-word sliding chunks (`overlap=100`) + 384-d embeddings.
4. **Hybrid RAG Chat (`/chat/[projectId]`):** Semantic + lexical search with clickable page and section citations.
5. **9-Field Structured Analysis (`/papers/[paperId]`):** Verifiable extraction across Objective, Problem, Methodology, Models, Datasets, Metrics, Results, Limitations, and Future Work.

## Slide 4 — System Architecture
- **Frontend:** Next.js 15 App Router + TypeScript + Tailwind CSS (`localhost:3005`).
- **Backend:** Modular FastAPI service (10 API routers, Pydantic v2 validation, `BackgroundTasks` with isolated `SessionLocal()` DB sessions) (`localhost:8000`).
- **Database:** Neon Serverless PostgreSQL (`pgvector` HNSW cosine index + `tsvector` GIN full-text index + `JSONB` GIN index on `paper_analyses`).
- **Storage & LLMs:** Neon S3 (`boto3`) / local `./storage/uploads`; per-user isolated `LLMService` (`OpenAI`, `Gemini`, `Groq`, local `Ollama`).

## Slide 5 — Deep Dive: Hybrid RAG Pipeline
- **Layout Section Detection (`SectionDetector`):** Font-size histograms, boldness/orientation checks, numbered/Roman stripping, bibliography isolation inside `References`, and `"Unknown"` fallback.
- **Dual-Path Retrieval:**
  - *Dense Path:* `BAAI/bge-small-en-v1.5` (384-d) cosine distance via `pgvector` HNSW (`m=16, ef_construction=64`).
  - *Sparse Path:* PostgreSQL English FTS (`ts_rank_cd` on trigger-maintained `tsv_content` + GIN) with `BM25Okapi` fallback.
- **Fusion:** Reciprocal Rank Fusion (`k=60`) merges semantic recall with exact technical keyword matching.

## Slide 6 — Deep Dive: Phase 1 Structured Extraction & Anti-Hallucination
- **Strict 9-Field Schema (`PaperExtractionData`):** Separates `"found"`, `"uncertain"`, `"not_found"`, and `"FAILED"` provider errors cleanly.
- **Bounded Execution:** Section-prioritized batches (`<= 6` chunks, `<= 12,000` chars) with Hybrid RAG probe fallback on unstructured papers.
- **`EvidenceValidator` Anti-Hallucination Gate:**
  - Rejects cross-paper chunk IDs and mismatched `page_number` values.
  - Verifies normalized verbatim quotes (handling ligatures & hyphenation splits).
  - Cross-checks quantitative numbers in `results`/`evaluation_metrics` against source chunks.
  - Non-destructive versioning preserves prior `COMPLETED` analyses if re-extraction fails.

## Slide 7 — Security & Reliability Engineering
- Zero unauthenticated access by default (`DEMO_MODE=false`, strict HS256 JWT checks).
- Multi-tenant IDOR protection (`verify_project_ownership` returning `404` on cross-user access).
- 3-attempt brute-force login lockout (`HTTP 429`).
- Production startup validator blocks weak `<32`-char `SECRET_KEY`, `DEMO_MODE=true`, or wildcard CORS.
- Concurrency protection (`409 Conflict` on active extraction + 15-minute stale run recovery).

## Slide 8 — How We Compare Against Existing Platforms
- **Compared Against:** Elicit, SciSpace, Consensus, ResearchRabbit, Connected Papers, ChatPDF, Google NotebookLM.
- **Verified Architectural Differentiators:**
  - Open-stack SQL-native Hybrid RRF (`pgvector` + GIN FTS) inside a self-hostable database.
  - Deterministic post-generation `EvidenceValidator` checking chunk IDs, pages, quotes, and numbers before persistence.
  - Multi-provider LLM choice (`OpenAI`, `Gemini`, `Groq`, local `Ollama`).
- **Transparent Maturity Gaps:** Competitors currently offer stronger OCR/table parsing, mature multi-paper synthesis, and live citation graphs.

## Slide 9 — Honest Implementation Status & Verification
- **Passing Verified Checks:**
  - `test_phase1_extraction.py` + `test_phase0_security.py`: **14/14 passed** (`16.04s`, deterministic mock LLM).
  - `test_hybrid_retrieval.py` against live Neon PostgreSQL: **5/5 passed** (`57.69s`, warm embedding cache).
  - Genuine multi-page PDF parsing verified on 18-page and 10-page real papers.
  - Frontend TypeScript & Next.js production build: **Exited 0 (`15/15` routes)**.
- **Transparent Current Caveats:** Live OpenAI key failed `401`, Gemini/Groq keys unconfigured, local CPU Ollama timed out on full 9-field nested JSON, ESLint unconfigured; `ResearchGapEngine`, `Graph`, `/compare` UI, and `/podcast-script` remain mocked/partial for Phase 2+.

## Slide 10 — Phased Roadmap Ahead
- **Phase 2 (Next):** Wire real LLM cross-paper Gap Synthesis & `/compare` Matrix UI over persisted `PaperAnalysis` JSONB data.
- **Phase 3:** Integrate existing `reranker.py` (`bge-reranker-base`), `query_rewriter.py`, and `parent_child.py` with retrieval Recall@K / MRR benchmarks.
- **Phase 4:** Populate real `GraphEntity` / `GraphRelationship` knowledge graphs from extracted models, datasets, and limitations.
- **Phase 5:** Scanned PDF OCR, structured table extraction, PDF page viewer jump links, and Redis worker queue scaling.

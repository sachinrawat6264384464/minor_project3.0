# 01 — Project Overview

## 1. What Is ResearchLens.ai?

### Simple Explanation
**ResearchLens.ai** is an AI-assisted workspace built for students, researchers, and academic teams to collect research papers, upload PDFs, ask questions across their own paper collection, and automatically pull out structured study details (such as objectives, methods, datasets, results, and author-reported limitations) alongside exact page and quote references.

### Professional Technical Definition
ResearchLens.ai is a multi-tenant, project-scoped **Retrieval-Augmented Generation (RAG)** and **Evidence-Grounded Research Extraction Platform** built with **FastAPI**, **SQLAlchemy**, **PostgreSQL (`pgvector` + PostgreSQL Full-Text Search)**, **PyMuPDF**, **Sentence-Transformers (`BAAI/bge-small-en-v1.5`)**, and **Next.js 15 / React 19**. It combines multi-source academic metadata discovery, layout-aware PDF section segmentation, Hybrid Dense + Sparse Retrieval fused via Reciprocal Rank Fusion (`k=60`), multi-provider LLM abstraction (`OpenAI`, `Gemini`, `Groq`, `Ollama`), and deterministic post-generation citation/evidence validation (`EvidenceValidator`) scoped strictly to authenticated user projects.

---

## 2. Problem Statement

Researchers, graduate students, and R&D teams spend a disproportionate share of literature-review time on manual, repetitive PDF triage rather than experimental design:

1. **Manual reading overload:** Screening and extracting key facts from dozens of multi-page PDFs takes days.
2. **Literature discovery fragmentation:** Researchers switch manually across Google Scholar, OpenAlex, Semantic Scholar, and Papers With Code.
3. **Opaque methodology & dataset tracking:** Identifying exact datasets, baselines, architectures, and metrics buried across Methods/Experiments sections is error-prone.
4. **Slow cross-paper comparison:** Building structured matrices comparing assumptions, metrics, and outcomes across papers is tedious.
5. **Hidden limitations & open problems:** Finding explicit limitations and future work directions requires reading Discussion and Conclusion sections carefully.
6. **Weak citation traceability in generic AI tools:** Standard chatbots often paraphrase inaccurately, lose PDF page numbers, or hallucinate unverified statistics.
7. **Poor research organization:** Papers, notes, BibTeX entries, and reading threads are scattered across folders without project-level isolation.

### Which Problems Are Solved Today vs. Future Goals

| Research Problem | Current Status in Repository | Verified Reality |
|---|---|---|
| Organizing papers into isolated projects | `IMPLEMENTED` | Full user auth + project CRUD + strict ownership enforcement (`users`, `projects`, `papers`) |
| Multi-provider academic metadata search | `IMPLEMENTED` | Unified search over OpenAlex, Semantic Scholar, HuggingFace/PapersWithCode, SerpAPI, Scopus (with synthetic fallback if offline) |
| Layout-aware PDF text & section parsing | `IMPLEMENTED` | PyMuPDF `get_text("dict")` font/heading heuristics into normalized academic sections + `"Unknown"` fallback |
| Grounded Q&A across uploaded papers | `IMPLEMENTED` | Hybrid `pgvector` cosine + PostgreSQL FTS/BM25 + RRF (`k=60`) chat with page/section citations |
| Structured 9-field paper extraction | `IMPLEMENTED` | Phase 1 extracts Objective, Problem Statement, Methodology, Models, Datasets, Metrics, Results, Limitations, Future Work verified by `EvidenceValidator` |
| BibTeX & LaTeX manuscript export | `IMPLEMENTED` / `PARTIALLY IMPLEMENTED` | BibTeX and IEEEtran `.tex` templates compile DB papers and gaps deterministically |
| True cross-paper gap discovery & validation | `MOCKED` | `ResearchGapEngine` currently outputs 3 hardcoded template gaps; genuine LLM/evidence cross-paper synthesis is a Phase 2+ goal |
| Knowledge graph entity extraction | `MOCKED` | `GraphEntity` / `GraphRelationship` ORM tables are unused; route emits static method links |
| Live multi-paper comparison matrix UI | `PARTIALLY IMPLEMENTED` | Backend `/api/v1/compare` reads `Paper.extracted_findings`; `/compare` frontend page still displays static mock cards |

---

## 3. Our Solution & Verified User Journey

Every step below reflects the actual execution flow verified in source code:

1. **Account Creation / Sign-In (`IMPLEMENTED`):** User authenticates via `FloatingRAGBot` (`/` or `/login`, `/register`) calling `/api/v1/auth/register` or `/api/v1/auth/login/json`. Passwords use 12-round `bcrypt`; JWT tokens are stored in `localStorage`.
2. **Project Workspace Creation (`IMPLEMENTED`):** User creates a workspace in `/dashboard` (`POST /api/v1/projects`), isolating all subsequent papers, chunks, chats, and analyses under `user_id` + `project_id`.
3. **Academic Search or PDF Upload (`IMPLEMENTED`):** In `/workspace/[projectId]` or `/scholar-studio`, user either searches external repositories (`POST /api/v1/papers/search`) and ingests metadata/open-access PDFs (`POST /api/v1/papers/batch-process`), or uploads local PDFs directly (`POST /api/v1/papers/upload`).
4. **File Validation & Deduplication (`IMPLEMENTED`):** Upload endpoint checks `.pdf` extension, file size (`<= MAX_UPLOAD_SIZE_MB`, default 50 MB), `%PDF` magic bytes, and per-project SHA-256 `file_hash` deduplication before saving to Neon Object Storage (`boto3`) or `./storage/uploads`.
5. **Layout-Aware Parsing & Section Detection (`IMPLEMENTED`):** Background job creates an independent `SessionLocal()` session and runs `SectionDetector.parse_pdf` (`PyMuPDF` span sizes, bold/medium flags, horizontal direction, numbering regex, alias rules) to split pages into normalized sections (`Abstract`, `Introduction`, `Methodology`, `Results`, `Limitations`, `References`, etc., or `"Unknown"`).
6. **Section-Aware Chunking & 384-d Embeddings (`IMPLEMENTED`):** Text segments are chunked into 500-word sliding windows (`overlap=100` words) preserving `page_number`, `original_section`, and `normalized_section`. `LocalEmbeddingService` encodes chunks with `BAAI/bge-small-en-v1.5` (384-d normalized vectors) and writes both `embedding` JSON and `embedding_vec` `Vector(384)` into `document_chunks`. PostgreSQL triggers automatically update `tsv_content` (`tsvector`) indexed by GIN.
7. **Hybrid Search & Grounded Chat (`IMPLEMENTED`):** In `/chat/[projectId]`, `RAGOrchestrator` executes dense `pgvector` HNSW search + PostgreSQL `ts_rank_cd` / BM25Okapi sparse search, fuses candidates via RRF (`k=60`), attaches page/section `CitationItem` provenance, and calls `LLMService.generate_grounded_answer` (or deterministic excerpt fallback if no LLM key is available).
8. **Structured 9-Field Extraction & Validation (`IMPLEMENTED`):** Automatically post-upload (if default LLM provider is configured) or manually via `"Inspect Analysis"` -> `/papers/[paperId]` (`POST /api/v1/papers/{paper_id}/extract`), `ResearchExtractionService` batches non-reference chunks (using Hybrid RAG probes if headings are absent) and asks the configured LLM for strict 9-field JSON.
9. **Anti-Hallucination Evidence Gate (`IMPLEMENTED`):** `EvidenceValidator` verifies that every cited `chunk_id` belongs to the target `paper_id`, matches `page_number`, matches chunk text (accounting for whitespace, quotes, dashes, ligatures, and hyphenation), and has consistent numbers for quantitative fields—downgrading or rejecting unverified claims rather than fabricating citations.
10. **Downstream Synthesis & Exports (`PARTIALLY IMPLEMENTED` / `MOCKED`):** Users can view Markdown/IEEEtran LaTeX reports (`/reports`), check cosine similarity novelty (`/novelty-checker/[projectId]`), inspect trend years (`/trends/[projectId]`), or inspect prototype gap/graph screens (see [02_PRODUCT_FEATURES.md](./02_PRODUCT_FEATURES.md) for exact caveats).

---

## 4. Target Users & Practical Use Cases

- **B.Tech / M.Tech Students:** Rapidly organize base papers for minor/major thesis projects, inspect exact methodologies/datasets per paper without missing page numbers, and export clean BibTeX/LaTeX starters.
- **PhD Scholars:** Maintain project-scoped corpora of PDFs, query across dozens of uploaded studies using combined semantic + exact terminology search (acronyms, benchmark names, loss functions), and trace author-stated limitations systematically.
- **Academic Researchers & Professors:** Track paper collections per research grant or topic, audit structured extractions with verbatim source quotes before citing claims, and draft literature review Markdown/LaTeX scaffolds.
- **R&D Teams & Independent Researchers:** Self-host or switch across multiple LLM backends (`OpenAI`, `Gemini`, `Groq`, local `Ollama`) without locking proprietary internal research PDFs to a single vendor.

---

## 5. Main Practical Benefits

- **Reduced Manual Triage Effort:** Section detection and 9-field extraction surface key study properties (methods, models, datasets, metrics, results, limitations, future work) in a consistent layout.
- **Strict Source & Page Traceability:** Grounded chat citations and structured extraction evidence tie every claim back to a PDF `page_number`, heading, and `DocumentChunk` ID.
- **Exact Terminology + Semantic Recall:** Hybrid RRF combines `BAAI/bge-small-en-v1.5` conceptual matching with PostgreSQL FTS / BM25 exact term matching (important for algorithm names, dataset codes, and metrics).
- **Safer Missing-Data Semantics:** Unlike generic summarizers that guess when information is absent, Phase 1 explicitly distinguishes `found`, `uncertain`, `not_found`, and `FAILED` provider errors.
- **Organized, Tenant-Isolated Workflows:** Every uploaded PDF, chunk, extraction version, and chat thread is strictly isolated by `user_id` and `project_id`.

> [!NOTE]
> ResearchLens.ai is a literature-analysis and evidence-organization assistant. It **does not** guarantee automated discovery of publishable research gaps, true scientific novelty, or peer-review acceptance, and several Phase 2+ synthesis endpoints (Gap Discovery, Knowledge Graph, Podcast Script) currently contain templated/mocked generators documented transparently in [02_PRODUCT_FEATURES.md](./02_PRODUCT_FEATURES.md).

---

## Source Code References
- Backend entry & routers: [`backend/app/main.py`](../backend/app/main.py)
- PDF ingestion & chunking: [`backend/app/services/pdf_ingestion.py`](../backend/app/services/pdf_ingestion.py) (`PDFIngestionService`)
- Section detector: [`backend/app/rag/section_detector.py`](../backend/app/rag/section_detector.py) (`SectionDetector`)
- Hybrid RAG orchestrator: [`backend/app/rag/orchestrator.py`](../backend/app/rag/orchestrator.py) (`RAGOrchestrator`)
- Structured extraction & validation: [`backend/app/services/extraction_service.py`](../backend/app/services/extraction_service.py), [`backend/app/rag/evidence_validator.py`](../backend/app/rag/evidence_validator.py)
- Frontend workspace & paper analysis UI: [`frontend/src/app/workspace/[projectId]/page.tsx`](../frontend/src/app/workspace/%5BprojectId%5D/page.tsx), [`frontend/src/app/papers/[paperId]/page.tsx`](../frontend/src/app/papers/%5BpaperId%5D/page.tsx)

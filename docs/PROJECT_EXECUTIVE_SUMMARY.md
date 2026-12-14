# ResearchLens.ai — Executive Summary

## 1. Product Purpose

**ResearchLens.ai** (`ResearchLens.ai (AI Research Intelligence Platform)`) is a multi-tenant web platform designed to help students, scholars, and R&D teams organize academic literature into isolated project workspaces, search external scholarly repositories, ask grounded questions over uploaded PDFs, and automatically extract verified, page-cited research metadata across 9 core dimensions.

---

## 2. What Is Already Working (`IMPLEMENTED`)

- **Authenticated Multi-Tenant Workspaces:** HS256 JWT login/registration, 12-round `bcrypt` password hashing, 3-attempt brute-force lockouts, strict project/paper ownership isolation (`401`/`404`), and per-user LLM provider isolation.
- **Academic Discovery & Validated PDF Ingestion:** Multi-source paper search (`OpenAlex`, `Semantic Scholar`, `HuggingFace/PapersWithCode`, `SerpAPI`, `Scopus`) plus `.pdf` extension, 50 MB size, `%PDF` magic-byte, and SHA-256 deduplicated PDF uploads stored on Neon Object Storage (`boto3`) or local disk.
- **Layout-Aware PDF Section Detection & Chunking:** Deterministic PyMuPDF `get_text("dict")` parser preserving original headings, normalized academic sections (`Abstract`, `Methodology`, `Dataset`, `Results`, `Limitations`, `Conclusion`, `References`, `"Unknown"`), and page boundaries across 500-word overlapping chunks (`overlap=100`).
- **Dual-Path Hybrid RAG Pipeline:** `BAAI/bge-small-en-v1.5` (384-d) dense search on PostgreSQL `pgvector` HNSW indexes combined with PostgreSQL GIN Full-Text Search / `BM25Okapi` sparse retrieval fused via Reciprocal Rank Fusion (`k=60`), delivering grounded Q&A with page/section citations.
- **Phase 1 Structured Research Extraction & Anti-Hallucination Validation:** Automated extraction of **9 research fields** (*Objective, Problem Statement, Methodology, Models/Algorithms, Datasets, Evaluation Metrics, Results, Limitations, Future Work*) backed by `PaperAnalysis` versioning in PostgreSQL `JSONB`, deterministic `EvidenceValidator` quote/page/chunk/numeric verification, and a dedicated interactive Paper Analysis UI (`/papers/[paperId]`).
- **Report & Manuscript Exports:** Markdown report compilation, BibTeX generation, and deterministic `IEEEtran` LaTeX manuscript export (with Overleaf launch).

---

## 3. Current Prototype / Partial Modules (Transparent Status)

While the ingestion, Hybrid RAG, security, and 9-field structured extraction core is genuinely implemented and verified, several higher-level synthesis routes are **partially implemented or mocked** and scheduled for Phases 2–4:
- **Research Gap Analysis (`MOCKED`):** Persistence works, but `ResearchGapEngine` currently generates templated placeholder gaps rather than analyzing `PaperAnalysis` records with an LLM.
- **Knowledge Graph (`MOCKED`):** `GraphEntity`/`GraphRelationship` tables are unused; `/graph` attaches a static method node per paper.
- **Paper Comparison UI (`PARTIALLY IMPLEMENTED`):** Backend `/compare` queries `Paper.extracted_findings`, while `/compare` frontend displays static mock cards.
- **Novelty Checker & Trends (`PARTIALLY IMPLEMENTED`):** Vector cosine similarity is live, with hardcoded fallback matches/themes; Podcast script route is templated.
- **Live Cloud LLM Verification:** External `OpenAI` key in local `.env` failed authentication during testing (`401`), `Gemini`/`Groq` keys are unset, and local CPU `Ollama` timed out on full 9-key nested JSON; Phase 1 orchestration and evidence gating are verified via deterministic mock tests, real multi-page PDF parsing, and Neon PostgreSQL integration tests.

---

## 4. Technical Differentiation & Next Priorities

Unlike generic PDF chat tools, ResearchLens.ai enforces **section-aware chunk provenance**, **SQL-native Hybrid RRF (`pgvector` + GIN FTS)**, **deterministic evidence validation against persisted chunks**, and **multi-provider LLM sovereignty (`OpenAI`, `Gemini`, `Groq`, `Ollama`)** inside a strict user-owned database. The highest-leverage next step (Phase 2) is wiring `ResearchGapEngine` and `/compare` directly to persisted Phase 1 `PaperAnalysis` outputs to replace all remaining mock generators with real evidence-grounded cross-paper synthesis.

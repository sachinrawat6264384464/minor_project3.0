# PRODUCT & BUSINESS DOCUMENTATION

## ResearchLens.ai — Evidence-Grounded AI Research Paper Analysis, Hybrid RAG & Structured Extraction Platform

---

### Document Control

- **Product Name:** ResearchLens.ai
- **Document Type:** Product & Business Documentation (Product Overview, Problem Statement, Target Users, Benefits, Business Model, Competitor Analysis & USP)
- **Target Audience:** Academic Evaluators, Exhibition Judges, Investors, Product Stakeholders, University Partners & Engineering Teams
- **Technical Baseline:** Verified against the ResearchLens.ai repository codebase (Next.js 15 + FastAPI + Neon PostgreSQL `pgvector` + Phase 1 Extraction & `EvidenceValidator`)

---

## Executive Summary

**ResearchLens.ai** is an authenticated, multi-tenant **AI Research Intelligence Platform** built to solve the trust, provenance, and workflow fragmentation problems in academic literature review. Unlike generic PDF chatbots that hallucinate claims or lose page references, ResearchLens.ai combines **layout-aware PDF parsing (`PyMuPDF`)**, **SQL-native Hybrid Retrieval (`pgvector` HNSW + PostgreSQL Full-Text Search GIN + Reciprocal Rank Fusion `k=60`)**, and a **9-field Structured Extraction Engine** verified by a deterministic **anti-hallucination `EvidenceValidator`** before data is persisted.

For **students, PhD scholars, and R&D teams**, ResearchLens.ai cuts manual paper-screening time dramatically while maintaining strict citation integrity and data sovereignty (supporting OpenAI, Google Gemini, Groq, and local Ollama models, alongside self-hostable PostgreSQL storage). For **institutional and commercial scaling**, the platform is structured around a **Freemium-to-Enterprise SaaS & Private Self-Hosted Licensing model** powered by low-cost local embeddings (`BAAI/bge-small-en-v1.5`) and flexible LLM routing.

---

## 1. Product Overview

### 1.1 What is ResearchLens.ai?
ResearchLens.ai is a unified web workspace where researchers organize literature into isolated multi-tenant projects, discover papers across external scholarly APIs, upload PDFs with SHA-256 deduplication, chat with papers using Hybrid RAG, extract standardized 9-dimension structured insights with page/quote proof, and export academic-ready reports (`Markdown`, `BibTeX`, and `IEEEtran` LaTeX).

### 1.2 Core Platform Capabilities (Verified Implementation Status)

| Module / Capability | Description | Repository Status |
|---|---|---|
| **Multi-Tenant Project Workspaces** | JWT-authenticated (`HS256`, `bcrypt`) user accounts with strict per-user/per-project ownership checks (`401`/`404`) and brute-force lockout protection. | `IMPLEMENTED` |
| **Multi-Source Academic Discovery** | Unified search across `OpenAlex`, `Semantic Scholar`, `HuggingFace/PapersWithCode`, `SerpAPI`, and `Scopus` with fallback handling. | `IMPLEMENTED` |
| **Validated PDF Ingestion & Section Detection** | Enforces `.pdf` extension, 50 MB size limit, `%PDF` magic bytes, and SHA-256 deduplication; `SectionDetector` parses `PyMuPDF` font/layout metadata into 15 canonical sections while guarding bibliography & watermark boundaries. | `IMPLEMENTED` |
| **Dual-Path Hybrid RAG Q&A** | 384-d `BAAI/bge-small-en-v1.5` vector search (`pgvector` HNSW `m=16, ef_construction=64`) fused with PostgreSQL `tsvector` GIN / `BM25Okapi` lexical search via Reciprocal Rank Fusion (`k=60`). | `IMPLEMENTED` |
| **9-Field Structured Extraction & `EvidenceValidator`** | Extracts *Objective, Problem Statement, Methodology, Models/Algorithms, Datasets, Evaluation Metrics, Results, Limitations, Future Work* into versioned `JSONB` (`paper_analyses`), deterministically validating `chunk_id`, `page_number`, normalized verbatim quote, and numeric consistency. | `IMPLEMENTED` |
| **Academic Authoring Exports** | Generates downloadable Markdown literature reports, BibTeX citations, and deterministic `IEEEtran` LaTeX manuscripts (with Overleaf launch). | `IMPLEMENTED` |
| **Multi-Provider LLM Choice** | Per-user runtime switching across `OpenAI`, `Google Gemini`, `Groq`, and private local `Ollama`. | `PARTIALLY IMPLEMENTED` *(Cloud keys & CPU timeouts noted in testing)* |
| **Cross-Paper Comparison Matrix (`/compare`)** | Backend reads extracted findings; frontend matrix currently displays prototype mock cards pending Phase 2 wiring. | `PARTIALLY IMPLEMENTED` |
| **Automated Research Gap Analysis & Knowledge Graph** | Database schemas exist (`research_gap_analyses`, `candidate_gaps`, `graph_entities`), while automated cross-paper synthesis and entity graph extraction are scheduled for Phases 2–4. | `MOCKED (Roadmap)` |

### 1.3 End-to-End Product Workflow
1. **Create Workspace & Collect Literature:** Researcher creates a scoped project, searches scholarly databases, or uploads local PDFs.
2. **Layout-Aware Indexing:** `SectionDetector` segments each page into canonical academic sections (`Abstract`, `Methodology`, `Results`, etc.), splits text into 500-word chunks (`overlap=100`), and generates 384-d embeddings + PostgreSQL `tsvector` indexes.
3. **Ask Grounded Questions (Hybrid RAG):** Queries run simultaneously on dense vectors and sparse keywords, merged via RRF (`k=60`) so exact model/dataset names and conceptual questions both surface accurate, page-cited passages.
4. **Extract & Verify Structured Findings:** Phase 1 LLM extraction produces 9 standardized fields; `EvidenceValidator` verifies every quote, page, and numeric claim against database chunks before saving versioned `paper_analyses`.
5. **Export & Publish:** Researcher exports verified findings into `Markdown`, `BibTeX`, or `IEEEtran` LaTeX for thesis, paper, or technical report writing.

---

## 2. Problem Statement

Academic students, PhD scholars, and industrial R&D engineers lose massive time and accuracy during systematic literature review due to **five structural problems** in existing workflows and generic AI tools:

1. **High Manual Extraction Burden:** Reading 15–50 dense double-column PDFs and manually tabulating each paper's objective, methodology, models, datasets, metrics, results, and limitations into spreadsheets takes days of repetitive effort.
2. **LLM Hallucinations & Unverified Citations:** Standard chatbots fabricate page numbers, merge claims across unrelated papers, invent benchmark numbers, or paraphrase conclusions without verifiable quotes—creating serious academic integrity risks.
3. **Semantic vs. Keyword Retrieval Blind Spots:** Pure vector-only RAG tools miss exact technical identifiers (such as `"BM25Okapi"`, `"PubMedQA"`, `"MRR@10"`, or `"BGE-small"`), while pure keyword search misses conceptual phrasing and synonyms.
4. **Loss of Document Structure & Provenance:** Naive text splitters mix running headers, margin watermarks (`arXiv:...`), and bibliography entries (`References`) into body chunks, corrupting downstream analysis and losing exact section/page provenance.
5. **Vendor Lock-In & IP/Data Privacy Risk:** Researchers handling unpublished manuscripts, patent drafts, or proprietary clinical/enterprise R&D documents often cannot send sensitive files to single-vendor cloud SaaS tools with opaque storage and model policies.

---

## 3. Target Users & Customer Personas

ResearchLens.ai is designed around **four core user segments** across academia and industry:

| Segment | Who They Are | Core Job-to-Be-Done (JTBD) | Primary Friction Solved |
|---|---|---|---|
| **1. Undergraduate & Master's Capstone Students** | Engineering, CS, AI/ML, and STEM students writing minor/major project reports and theses. | Rapidly understand 10–25 papers, build comparative literature tables, and generate BibTeX/LaTeX references. | Replaces hours of manual PDF skimming and citation formatting before submission deadlines. |
| **2. PhD Scholars & Academic Researchers** | Doctoral candidates, postdocs, and faculty conducting systematic literature reviews and grant proposals. | Extract consistent methodology/dataset/limitation evidence across corpora without misquoting sources. | `EvidenceValidator` ensures every extracted claim maps to an exact chunk, quote, and PDF page number. |
| **3. Applied AI & Corporate R&D Engineers** | ML engineers, biotech analysts, and R&D teams evaluating state-of-the-art architectures and benchmarks. | Find exact model/metric/dataset numbers across technical papers while keeping proprietary internal PDFs secure. | Hybrid RRF catches exact model/metric tokens; local `Ollama` + self-hosted Postgres protects IP. |
| **4. University Labs, Libraries & EdTech Institutions** | Academic departments, research labs, and incubators managing cohorts of student/faculty researchers. | Provide a governed, multi-tenant, cost-predictable research workspace across entire cohorts. | Isolated user/project workspaces (`JWT` + `PostgreSQL`) and predictable BYOK or local inference costs. |

---

## 4. Key Benefits & Value Proposition

### 4.1 Verified Workflow & Engineering Benefits
- **Evidence-First Trust (Anti-Hallucination Guarantee):** Claims are never blindly saved. `EvidenceValidator` checks paper ownership, page numbers, normalized verbatim quotes (handling ligatures, dashes, and line-break hyphens), and numeric consistency in `results` and `evaluation_metrics`. Unsupported numbers automatically downgrade status to `"uncertain"`, and zero-evidence claims drop to `"not_found"`.
- **Higher Recall on Technical Terminology:** Dual-path Hybrid Retrieval (`pgvector` HNSW + PostgreSQL GIN FTS / `BM25Okapi` with RRF `k=60`) retrieves both conceptual passages and exact algorithm/dataset/metric names.
- **Clean Section Provenance:** `SectionDetector` prevents bibliography lines and rotated margin watermarks from polluting extraction batches, keeping extracted methodologies and results clean.
- **Faster Manuscript Preparation:** Built-in `BibTeX`, `Markdown`, and `IEEEtran` LaTeX exports (with Overleaf launch) directly bridge literature review and academic writing.
- **Sovereign & Cost-Efficient AI Stack:** Embeddings (`BAAI/bge-small-en-v1.5`) run locally without per-token embedding API bills, and users can switch between cloud providers (`OpenAI`, `Gemini`, `Groq`) or private `Ollama` models.

### 4.2 Value Summary by Stakeholder
- **For Students:** Turns a multi-day literature survey into a structured, verifiable workflow with ready-to-cite outputs.
- **For Researchers:** Eliminates "where did the paper actually say that?" by binding every insight to page + verbatim quote.
- **For Institutions & Enterprises:** Enables full deployment inside private infrastructure (FastAPI + PostgreSQL + S3/local storage) with zero mandatory SaaS lock-in.

---

## 5. Business Model & Monetization Strategy *(Proposed Commercial Framework)*

ResearchLens.ai's modular architecture enables a **hybrid Freemium SaaS + Institutional/Self-Hosted Licensing** business model. Because vector indexing (`BGE-small-en-v1.5`) and PostgreSQL Hybrid Search run natively on the platform's own stack without external vector-DB SaaS fees (no Pinecone/Weaviate markup), unit costs per active workspace remain low.

### 5.1 Proposed Pricing & Packaging Tiers

| Tier | Target Segment | Pricing Model *(Proposed)* | Included Capabilities & Limits |
|---|---|---|---|
| **Free / Student Starter** | Individual students & trial users | **\$0 / month** | Up to 2 active projects, 15 PDF uploads/month, Hybrid RAG Q&A, Phase 1 9-field extraction (BYOK or limited free quota), Markdown & BibTeX export. |
| **Researcher Pro** | PhD scholars, thesis writers & power users | **\$12–\$19 / month** *(or discounted annual academic pass)* | Unlimited projects, higher PDF/page quotas, managed cloud LLM extraction credits (`Gemini`/`OpenAI`/`Groq`), `IEEEtran` LaTeX export, versioned extraction history, and upcoming Phase 2 Gap Analysis & Comparison Matrix. |
| **Lab / R&D Team** | Research groups & corporate R&D teams | **\$29–\$49 / seat / month** | Shared project workspaces, role-based access control, team-wide citation libraries, pooled LLM/BYOK routing, priority background worker queues, and shared report templates. |
| **Enterprise / University Private Cloud** | Universities, biotech/defense/enterprise R&D | **Annual Site License** *(Custom contract)* | Full self-hosted deployment (`Docker` / private VPC + dedicated PostgreSQL `pgvector` + private S3 + air-gapped `Ollama`/vLLM inference), SSO/SAML integration, audit logs, and SLA support. |

### 5.2 Revenue Streams & Unit Economics Advantages
1. **Recurring SaaS Subscriptions (`Pro` & `Team`):** Predictable MRR/ARR from academic cohorts and independent researchers.
2. **Institutional & Enterprise Self-Hosted Licensing:** High-margin annual contracts for universities and IP-sensitive R&D labs requiring on-premise data residency.
3. **Bring-Your-Own-Key (BYOK) Efficiency:** Allowing advanced users and labs to supply their own OpenAI/Gemini/Groq keys or local Ollama reduces platform COGS while preserving subscription margin for workspace, ingestion, Hybrid RAG, and verification tooling.

---

## 6. Competitor Analysis

### 6.1 Competitive Landscape Matrix

| Capability | ResearchLens.ai *(Verified Codebase)* | Elicit | SciSpace | Consensus | ResearchRabbit | ChatPDF | NotebookLM |
|---|---|---|---|---|---|---|---|
| **Academic Discovery Index** | `IMPLEMENTED` (`OpenAlex`, `Semantic Scholar`, `HF`, `SerpAPI`, `Scopus`) | Yes (138M+ papers) | Yes | Yes (400M+ papers) | Yes (Seed chaining) | Upload-first | Web/URL/Drive |
| **PDF Upload & Full-Text Parse** | `IMPLEMENTED` (`PyMuPDF` layout; no OCR yet) | Yes (incl. tables) | Yes | Yes | Seed onboarding only | Yes (incl. OCR) | Yes (multi-format) |
| **Dense + Sparse Hybrid RRF** | `IMPLEMENTED` (`BGE-small` + Postgres GIN + RRF `k=60`) | Semantic + filters | Semantic + keyword | Yes (Hybrid + BM25) | Metadata/citation graph | Semantic Q&A | Gemini grounded |
| **Structured Extraction** | `IMPLEMENTED` (Fixed 9-field schema) | Yes (custom columns) | Yes (matrix tables) | Study Snapshots | No | Summary only | Study guides |
| **Deterministic Quote / Page Validator** | `IMPLEMENTED` (`EvidenceValidator`) | Sentence citations | Inline citations | Excerpt citations | N/A | Page jump links | Clickable passages |
| **Multi-Paper Comparison** | `PARTIAL` (Backend real; UI mocked) | Yes | Yes | Collection chat | List/timeline | Folder chat | Cross-doc chat |
| **Research Gap & Citation Graph** | `MOCKED` (Phase 2–4 target) | Synthesis reports | Thematic synthesis | Consensus Meter | Interactive network | Prompt-based | Mind/study tools |
| **Multi-Provider + Local Ollama** | `PARTIAL` (`OpenAI`, `Gemini`, `Groq`, `Ollama`) | Proprietary SaaS | Proprietary SaaS | Proprietary SaaS | N/A | OpenAI SaaS | Google SaaS |
| **Self-Hostable SQL + Vector DB** | `IMPLEMENTED` (FastAPI + own Postgres) | Cloud SaaS only | Cloud SaaS only | Cloud SaaS only | Cloud SaaS only | Cloud SaaS only | Google SaaS only |

### 6.2 Strategic Gaps to Close (Honest Assessment)
- **Where Competitors Lead Today:** Elicit and SciSpace excel at multi-paper tabular synthesis and complex table parsing; ChatPDF supports scanned-PDF OCR; ResearchRabbit and Connected Papers lead in massive interactive citation networks.
- **How ResearchLens.ai Closes the Gap (Phases 2–5):** Wiring `ResearchGapEngine` and `/compare` directly to verified Phase 1 `PaperAnalysis` `JSONB` records, integrating the already-scaffolded `CrossEncoderReranker` (`BAAI/bge-reranker-base`), populating `GraphEntity` knowledge graphs, and adding scanned-PDF OCR + Redis async workers.

---

## 7. USP (Unique Selling Proposition) & Strategic Moat

ResearchLens.ai does **not** compete by being "another PDF wrapper." Its defensible differentiation rests on **five verified architectural pillars**:

1. **Deterministic Anti-Hallucination Gate (`EvidenceValidator`):** Unlike tools that merely display links or rely on prompt obedience, ResearchLens.ai programmatically audits every extracted claim against persisted PostgreSQL chunks—verifying `chunk_id` ownership, `page_number`, normalized verbatim quote match, and numerical token fidelity before data becomes active.
2. **Layout-Aware Section Provenance (`SectionDetector`):** Uses typography and spatial geometry (`PyMuPDF` span inspection) rather than naive character slicing—preventing bibliography references and vertical arXiv margin stamps from leaking into methodology or results extraction.
3. **Open-Stack, SQL-Native Hybrid Retrieval (`pgvector` + GIN + RRF `k=60`):** Delivers enterprise-grade dense + lexical retrieval inside a single ACID-compliant PostgreSQL database, ensuring zero cross-tenant leaks and exact recall on model/dataset/metric tokens.
4. **Standardized 9-Dimension Study Anatomy + Immutable Versioning:** Structures every paper around the universal 9 academic pillars with strict `found | uncertain | not_found` epistemic states and non-destructive version history (`paper_analyses`).
5. **Model & Storage Sovereignty (Cloud + Local):** Supports multi-provider routing (`OpenAI`, `Gemini`, `Groq`, `Ollama`) and complete self-hosting (`FastAPI` + `PostgreSQL` + `S3/local`), making it uniquely attractive to privacy-sensitive universities and corporate R&D teams locked out of closed cloud-only SaaS tools.

---

## 8. Go-to-Market & Product Roadmap Alignment

- **Phase 1 (Completed & Verified):** Multi-tenant Auth/Security, Layout-Aware PDF Ingestion, `pgvector` + GIN Hybrid RAG Chat, 9-Field Extraction + `EvidenceValidator`, `/papers/[paperId]` UI, and `Markdown`/`BibTeX`/`IEEEtran` LaTeX exports.
- **Phase 2 (Immediate Commercial Unlock):** Connect `ResearchGapEngine` and `/compare` UI to real `PaperAnalysis` `JSONB` records for automated cross-paper comparison matrices and evidence-backed gap discovery.
- **Phase 3 (Retrieval Quality & Evaluation):** Wire `CrossEncoderReranker`, `AcademicQueryRewriter`, and `ParentChildContextRetriever` with automated Recall@5/10 and MRR@10 benchmarks.
- **Phase 4–5 (Scale & Enterprise Readiness):** Live `GraphEntity` knowledge graph population, scanned-PDF OCR & table parsing, Redis/Celery worker queues, Zotero sync, and one-click institutional Docker/cloud deployment.

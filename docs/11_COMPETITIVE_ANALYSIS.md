# 11 — Competitive Analysis & Differentiation

This analysis compares **ResearchLens.ai** as verified in the actual repository against established academic AI platforms using their documented official capabilities. Every distinction separates **currently implemented** capabilities from **mocked/planned** ones.

---

## 1. Platform Comparison Matrix

| Capability | ResearchLens.ai *(Verified Repo Status)* | Elicit | SciSpace | Consensus | ResearchRabbit | ChatPDF | NotebookLM |
|---|---|---|---|---|---|---|---|
| **Academic Paper Search / Discovery** | `IMPLEMENTED` (OpenAlex, Semantic Scholar, HF Papers, SerpAPI, Scopus + fallback) | Yes (138M+ papers & ClinicalTrials) | Yes (natural-language index) | Yes (400M+ papers + Consensus Meter) | Yes (Seed-paper citation chaining) | No (upload-first) | Web/URL/Drive source import |
| **PDF Upload & Full-Text Parsing** | `IMPLEMENTED` (`PyMuPDF` dict layout parser; no OCR) | Yes (BYOData + tables/figures) | Yes | Yes (upload & library chat) | Seed onboarding only (bulk via `.bib`/`.ris`) | Yes (incl. OCR) | Yes (PDF, Docs, web, YouTube, audio) |
| **Dense Semantic Retrieval** | `IMPLEMENTED` (`BAAI/bge-small-en-v1.5`, `pgvector` HNSW) | Yes | Yes | Yes | Co-citation / similarity network | Yes | Yes (Gemini grounded index) |
| **Sparse Keyword Search** | `IMPLEMENTED` (Postgres FTS GIN + `BM25Okapi`) | Semantic + structured filter *(exact BM25 Not verified)* | Keyword + semantic *(exact FTS Not verified)* | Yes (Hybrid Semantic + BM25) | Metadata / author search | Semantic Q&A *(Not verified)* | Not verified |
| **Hybrid Retrieval (RRF Fusion)** | `IMPLEMENTED` (RRF `k=60`) | Not verified | Not verified | Yes | N/A | Not verified | Not verified |
| **PDF Question Answering + Provenance** | `IMPLEMENTED` (Grounded QA + page/section/excerpt citations) | Yes (sentence-level links) | Yes (paragraph citations) | Yes (cited paper excerpts) | No PDF full-text Q&A | Yes (page-level jump links) | Yes (clickable in-line passage links) |
| **Structured Extraction (Objective, Method, Dataset, Metrics, Results, Limitations, Future Work)** | `IMPLEMENTED` (Fixed 9-field schema + `EvidenceValidator`) | Yes (custom/template columns & tables) | Yes (custom extraction matrix columns) | Yes (Study Snapshots metadata) | No | Summary only | Study guides / FAQs / timelines |
| **Strict Evidence / Quote Verification Gate** | `IMPLEMENTED` (Verifies chunk ID, page, quote & numbers in DB) | Sentence-level citations shown | Inline citations shown | Cited excerpts shown | N/A | Page links shown | In-line source grounding |
| **Multi-Paper Structured Comparison** | `PARTIALLY IMPLEMENTED` (Backend reads legacy findings; UI `/compare` is `MOCKED`) | Yes (up to hundreds of papers) | Yes (multi-paper tables) | Yes (Multi-paper Collection chat) | List/timeline comparison | Multi-PDF folder chat | Cross-document synthesis |
| **Research Gap Discovery** | `MOCKED` (`ResearchGapEngine` emits template placeholders) | Synthesis reports across 200 sources | Thematic synthesis & review | Consensus Meter & synthesis prompts | Visual gap spotting via network | Prompt-based only | Prompt-based synthesis |
| **Visual Citation / Research Graph** | `MOCKED` (Static method node; `GraphEntity` unused) | No primary focus | Not verified | No primary focus | Yes (interactive backward/forward graph) | No | Mind/study tools |
| **Custom / Switchable LLM Backends (Cloud + Local)** | `PARTIALLY IMPLEMENTED` (`OpenAI`, `Gemini`, `Groq`, local `Ollama` per-user) | Proprietary platform-managed models | Proprietary platform-managed models | Proprietary platform-managed models | N/A | OpenAI-backed SaaS | Google Gemini-backed |
| **Self-Hostable & User-Owned SQL/Vector DB** | `IMPLEMENTED` (FastAPI + own Postgres `pgvector` + S3/FS) | Managed cloud SaaS | Managed cloud SaaS | Managed cloud SaaS | Managed cloud SaaS | Managed cloud SaaS | Google-hosted SaaS |

*(Connected Papers shares the Semantic Scholar Academic Graph to render co-citation/bibliographic-coupling similarity graphs + Prior/Derivative work views; Semantic Scholar provides the underlying open S2AG corpus, SPECTER embeddings, and Academic Graph / Recommendations APIs.)*

---

## 2. Verified Official Competitor Sources

- **Elicit:** [https://elicit.com](https://elicit.com) — Natural-language discovery over 138M+ papers, PRISMA screening, full-text/table structured extraction, sentence-level citations, CSV/RIS/BibTeX exports.
- **SciSpace:** [https://scispace.com](https://scispace.com) — Interactive PDF copilot, multilingual explanation (75+ languages), custom literature extraction tables, Zotero & BibTeX/RIS/CSV export.
- **Consensus:** [https://consensus.app](https://consensus.app) — Search-first hybrid retrieval (semantic + BM25) over 400M+ papers, Consensus Meter, Study Snapshots, Deep Search, and multi-paper PDF Collection chat.
- **ResearchRabbit:** [https://www.researchrabbit.ai](https://www.researchrabbit.ai) — Seed-paper forward/backward citation network discovery, interactive timeline/graph visualization, collaborative collections, Zotero sync (no general PDF Q&A).
- **Semantic Scholar & Connected Papers:** [https://www.semanticscholar.org](https://www.semanticscholar.org) and [https://www.connectedpapers.com](https://www.connectedpapers.com) — S2 Academic Graph APIs, SPECTER vectors, and co-citation/bibliographic-coupling visual paper graphs.
- **ChatPDF:** [https://www.chatpdf.com](https://www.chatpdf.com) — Multi-PDF folder Q&A, scanned-PDF OCR, page-referenced citations, OpenAI-backed RAG.
- **Google NotebookLM:** [https://notebooklm.google](https://notebooklm.google) — Source-grounded multi-format notebooks powered by Gemini, clickable inline passage citations, study guides, and AI Audio Overviews.

---

## 3. Our Verified Architectural Differentiation

Where ResearchLens.ai genuinely differs based on verified repository code:

1. **Deterministic Anti-Hallucination Evidence Gate (`EvidenceValidator`):** Instead of trusting LLM output or relying purely on prompt instructions, Phase 1 runs deterministic checks verifying every extracted claim's `chunk_id` ownership, PDF `page_number`, normalized verbatim quote match, and numerical consistency against persisted `DocumentChunk` rows before storage.
2. **Standardized 9-Dimension Research Schema (`PaperExtractionData`):** Specifically models academic study anatomy (`objective`, `problem_statement`, `methodology`, `models_algorithms`, `datasets`, `evaluation_metrics`, `results`, `limitations`, `future_work`) with strict `found | uncertain | not_found` status guarantees and non-destructive analysis versioning.
3. **True Open-Stack Hybrid Retrieval (`pgvector` HNSW + GIN FTS + RRF `k=60`):** Combines `BAAI/bge-small-en-v1.5` semantic search with PostgreSQL full-text / BM25 lexical search inside standard relational SQL—making exact model/dataset/metric terms searchable alongside conceptual queries.
4. **Layout-Aware Section Segmentation (`SectionDetector`):** Uses PyMuPDF typography metadata to map headings across multi-page spans, lock bibliography transitions inside `References`, and bind every chunk to both its original heading and normalized canonical section.
5. **Multi-Provider & Self-Hostable Sovereignty:** Research teams are not locked to one SaaS vendor's model or storage—backend logic supports `OpenAI`, `Gemini`, `Groq`, and private local `Ollama`, storing raw PDFs, vectors, and structured JSONB extractions in the team's own Neon PostgreSQL and S3/local storage.

---

## 4. Where Competitors Are Currently More Mature & What We Must Build

Competitors like **Elicit**, **SciSpace**, **Consensus**, and **NotebookLM** are significantly ahead in:
- **Table, Figure, and OCR Extraction:** ChatPDF supports OCR for scanned PDFs; Elicit & SciSpace parse complex numerical tables. ResearchLens.ai currently ignores image blocks and lacks OCR.
- **True Multi-Paper Synthesis & Gap Analysis:** Elicit and Consensus genuinely synthesize across dozens/hundreds of retrieved studies; ResearchLens.ai's `ResearchGapEngine` and `/compare` UI are currently mocked/partial.
- **Real Citation & Co-Citation Graphing:** ResearchRabbit and Connected Papers provide interactive bibliographic graphs over hundreds of millions of edges; ResearchLens.ai's graph is currently a synthetic placeholder.
- **Reference Manager Sync & UI Polish:** Zotero two-way sync, live document-page PDF jump viewers, and polished cross-paper comparison matrices are essential next milestones.

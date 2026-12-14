# ResearchLens.ai — Technical & Product Documentation

Welcome to the official documentation package for **ResearchLens.ai** (`ResearchLens.ai (AI Research Intelligence Platform)`). Every technical claim, API route, database table, and feature status in this directory was verified directly against the repository source code.

---

## Documentation Index

| Document | Description | Audience |
|---|---|---|
| [01_PROJECT_OVERVIEW.md](./01_PROJECT_OVERVIEW.md) | Product introduction, academic problem statement, user journey, target personas, and verified benefits | All Team & Stakeholders |
| [02_PRODUCT_FEATURES.md](./02_PRODUCT_FEATURES.md) | Detailed feature-by-feature breakdown of all 24 modules with exact implementation status labels | Product & Engineering |
| [03_SYSTEM_ARCHITECTURE.md](./03_SYSTEM_ARCHITECTURE.md) | Frontend, backend, database, AI/ML, and infrastructure architecture + verified technology stack | Architects & Engineers |
| [04_RAG_AND_AI_PIPELINE.md](./04_RAG_AND_AI_PIPELINE.md) | Deep dive into PDF ingestion, layout-aware section detection, chunking, `BGE-small-en-v1.5`, Hybrid RRF (`k=60`), and grounded RAG QA | AI/ML & Search Engineers |
| [05_STRUCTURED_RESEARCH_EXTRACTION.md](./05_STRUCTURED_RESEARCH_EXTRACTION.md) | Phase 1 9-field structured research extraction schemas, LLM JSON mode, anti-hallucination `EvidenceValidator`, and versioning | AI/ML & Backend Engineers |
| [06_DATABASE_AND_DATA_MODELS.md](./06_DATABASE_AND_DATA_MODELS.md) | All 13 SQLAlchemy/PostgreSQL tables, foreign keys, `pgvector` HNSW & GIN indexes, migrations, and ER diagram | Backend & Data Engineers |
| [07_API_REFERENCE.md](./07_API_REFERENCE.md) | Complete FastAPI endpoint inventory across all 10 routers, auth rules, schemas, and request/response examples | Frontend & Backend Devs |
| [08_SECURITY_AND_RELIABILITY.md](./08_SECURITY_AND_RELIABILITY.md) | JWT auth, bcrypt hashing, IDOR prevention, provider isolation, upload signature checks, and background session safety | Security & DevOps |
| [09_LOCAL_SETUP_AND_DEVELOPMENT.md](./09_LOCAL_SETUP_AND_DEVELOPMENT.md) | Practical local setup for FastAPI, Neon PostgreSQL / SQLite, Next.js 15, environment variables, migrations, and troubleshooting | All Developers |
| [10_TESTING_AND_VERIFICATION.md](./10_TESTING_AND_VERIFICATION.md) | Executed pytest suites, real-PDF checks, live LLM behavior, TypeScript/Next.js build status, and unverified areas | QA & Engineering |
| [11_COMPETITIVE_ANALYSIS.md](./11_COMPETITIVE_ANALYSIS.md) | Source-backed comparison against Elicit, SciSpace, Consensus, Semantic Scholar, ResearchRabbit, Connected Papers, ChatPDF, and NotebookLM | Product & Strategy |
| [12_LIMITATIONS_AND_ROADMAP.md](./12_LIMITATIONS_AND_ROADMAP.md) | Current architectural bottlenecks, mocked/partial modules, technical risks, and phased implementation roadmap | Leadership & Engineering |
| [13_TEAM_ONBOARDING.md](./13_TEAM_ONBOARDING.md) | First-day checklist, first-week deep dive, strict engineering rules, and "Where Should I Make Changes?" code map | New Team Members |
| [14_GLOSSARY.md](./14_GLOSSARY.md) | Beginner-friendly explanations of RAG, Hybrid Search, RRF, `pgvector`, JSONB, ORM, JWT, and evidence provenance | Students & New Devs |
| [15_END_TO_END_WORKFLOWS.md](./15_END_TO_END_WORKFLOWS.md) | All core end-to-end user and internal execution flows illustrated with Mermaid diagrams | Architects & Onboarding |
| [PROJECT_EXECUTIVE_SUMMARY.md](./PROJECT_EXECUTIVE_SUMMARY.md) | Concise executive summary for mentors, professors, stakeholders, and project reviews | Mentors & Stakeholders |
| [PROJECT_PRESENTATION_CONTENT.md](./PROJECT_PRESENTATION_CONTENT.md) | Structured slide-ready outline covering problem, solution, RAG pipeline, extraction, differentiation, and roadmap | Presenters & Team |

---

## Status Label Legend

All documentation pages use standardized verification labels grounded in source inspection:

- **`IMPLEMENTED`**: Complete end-to-end logic backed by real code, persistence, and execution paths.
- **`PARTIALLY IMPLEMENTED`**: Real code and storage exist for part of the flow, while other parts rely on fallbacks, heuristics, templates, or disconnected UI.
- **`MOCKED`**: Endpoint or UI returns hardcoded/templated synthetic responses rather than real AI/database computation.
- **`PLANNED`**: Intended capability described in roadmaps or unused schema scaffolding (`GraphEntity`, etc.) without an active runtime implementation.
- **`NOT IMPLEMENTED`**: Referenced by UI controls or dependencies with no backing backend implementation.
- **`NOT VERIFIED`**: Not exercised successfully end-to-end during repository verification checks (e.g., Gemini/Groq live endpoints, ESLint).

---

## Quick Snapshot of Verified Capabilities

- **Working Core (`IMPLEMENTED`)**: JWT user accounts & lockout protection, isolated research projects, academic discovery (`OpenAlex`, `Semantic Scholar`, `PapersWithCode`, `SerpAPI`, `Scopus` with fallback), validated PDF upload (SHA-256 deduplication, magic-byte & size checks), PyMuPDF layout-aware `SectionDetector`, section-aware 500-word chunking (`overlap=100`), `BAAI/bge-small-en-v1.5` (384-d) embeddings, Neon PostgreSQL `pgvector` HNSW + GIN FTS + RRF (`k=60`) Hybrid Retrieval, grounded Literature Chat with citations, Phase 1 9-field Structured Research Extraction with anti-hallucination `EvidenceValidator`, Markdown & IEEEtran LaTeX/BibTeX report generation, and dedicated Next.js 15 paper analysis UI (`/papers/[paperId]`).
- **Partial / Mocked Modules (`PARTIALLY IMPLEMENTED` / `MOCKED`)**: Research Gap Detection (`ResearchGapEngine` currently returns templated gaps rather than LLM-synthesized gap analysis), Knowledge Graph (synthesizes static method nodes instead of extracting real entities), Paper Comparison (UI `/compare` uses hardcoded mock cards while backend reads legacy summaries), Novelty Checker (vector cosine overlap is real with static fallback items/differentiators), Trends `top_themes` & Podcast Dialogue (templated), and `Settings` / `Library Save` frontend actions.

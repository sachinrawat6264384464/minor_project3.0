# 14 — Technical Glossary

Simple, beginner-friendly definitions of key terms and exactly how they apply to **ResearchLens.ai**.

- **API (Application Programming Interface):** A structured contract allowing the Next.js frontend to talk to the FastAPI backend over HTTP (`/api/v1/*`) using JSON or file uploads.
- **Background Task:** Work queued via FastAPI `BackgroundTasks` so slow operations (parsing a 20-page PDF, generating 384-d embeddings, running multi-batch LLM extraction) happen asynchronously after returning an immediate HTTP `200` response.
- **BM25 (Best Matching 25):** A classic probabilistic keyword-ranking algorithm that scores documents based on term frequency and inverse document frequency. Used in `bm25_retriever.py` (SQLite/fallback lexical search) via `BM25Okapi`.
- **Chunking:** Splitting long documents into small overlapping text windows (`500` words per chunk, `100` words overlap in `pdf_ingestion.py`) so embeddings stay focused and prompts fit within LLM token limits.
- **Context Window:** The maximum number of tokens (words/subwords) an LLM can read and output in one request. `ResearchExtractionService` bounds each extraction batch to `<= 6` chunks / `<= 12,000` characters so papers do not overflow provider limits.
- **Dense Retrieval:** Searching by meaning rather than exact words using neural embedding vectors (`BAAI/bge-small-en-v1.5`) compared with cosine distance (`<=>` in `pgvector`).
- **Embeddings:** Dense lists of numbers (384 floats in ResearchLens.ai) representing the semantic meaning of a passage or question so similar ideas sit close together in vector space.
- **Evidence Provenance:** Tracing every extracted research fact back to its exact origin—`paper_id`, `chunk_id`, PDF `page_number`, `original_section`, `normalized_section`, and verbatim `quote`—verified by `EvidenceValidator`.
- **Full-Text Search (FTS):** Built-in PostgreSQL text indexing (`tsvector` + GIN index + `ts_rank_cd`) supporting stemmed keyword and phrase search directly in SQL.
- **Hybrid Search:** Running both Dense Retrieval (semantic similarity) and Sparse Retrieval (keyword/FTS/BM25 matching) for the same query and combining their results.
- **JSONB:** PostgreSQL's binary JSON storage format used in `paper_analyses.extraction_data` with a GIN index, supporting fast nested queries while keeping SQLite `JSON` compatibility in dev.
- **JWT (JSON Web Token):** A signed digital access token returned on login/registration (`HS256`) and sent in `Authorization: Bearer <token>` headers to prove user identity cleanly on stateless API calls.
- **LLM (Large Language Model):** AI models (`GPT-4o-mini`, `Gemini 1.5 Flash`, `LLaMA 3.3`, `Ollama` local models) used here for grounded literature Q&A and structured JSON extraction.
- **ORM (Object-Relational Mapping):** SQLAlchemy classes (`User`, `Project`, `Paper`, `DocumentChunk`, `PaperAnalysis`, etc.) mapping Python objects directly to database rows and relationships.
- **pgvector:** A PostgreSQL extension adding native vector column types (`Vector(384)`) and fast Approximate Nearest Neighbor (HNSW) cosine similarity indexes inside Postgres.
- **Prompt Engineering:** Designing structured instructions (`EXTRACTION_SYSTEM_PROMPT`) requiring valid JSON schemas, strict verbatim quoting, and explicit `"not_found"` rules instead of guessing.
- **Pydantic:** A Python data-validation library (`schemas/extraction.py`, `schemas/paper.py`, etc.) enforcing strict field types, `[0.0, 1.0]` confidence bounds, and anti-hallucination validators at runtime.
- **RAG (Retrieval-Augmented Generation):** Retrieving relevant passages from a user's actual uploaded papers first, then passing only those retrieved passages to the LLM so answers stay grounded in real literature.
- **Research Gap / Citation Network / Novelty:** Academic synthesis goals—identifying under-explored problems across papers (*Research Gap*), graphing how papers/methods/datasets connect (*Citation/Knowledge Graph*), and checking overlap against prior studies (*Novelty*). Currently only partially implemented/mocked in downstream prototype endpoints while Phase 1 builds the grounded extraction foundation.
- **RRF (Reciprocal Rank Fusion):** A rank-merging algorithm (`1 / (k + rank + 1)` with `k=60`) combining Dense vector ranks and Sparse keyword ranks cleanly without needing incompatible score normalization.
- **Section Detection:** Identifying document structure (`Abstract`, `Methodology`, `Dataset`, `Results`, `Limitations`, `Conclusion`, `References`) using PDF font sizes, bold flags, numbering patterns, and layout coordinates (`section_detector.py`).
- **Semantic Similarity:** Measuring how close two pieces of text are in meaning via the cosine angle between their normalized 384-d embeddings.
- **Sparse Retrieval:** Keyword/token-based retrieval (`tsv_content` GIN FTS or `BM25Okapi`) ideal for exact names, metrics, acronyms, and formulas.
- **Structured Output:** Constraining an LLM (`response_format={"type": "json_object"}` / `responseMimeType: "application/json"`) to emit machine-readable JSON matching a predefined schema rather than free-form paragraphs.
- **Vector Database:** Any datastore supporting indexed vector similarity search—here PostgreSQL itself acts as both the relational database and vector database via `pgvector` HNSW indexes.

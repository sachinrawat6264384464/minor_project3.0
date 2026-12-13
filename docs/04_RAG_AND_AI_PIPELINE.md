# 04 — Deep Technical Explanation of the RAG & AI Pipeline

This document traces the actual end-to-end **Ingestion, Retrieval, and Generation** pipeline verified in `backend/app/services/pdf_ingestion.py` and `backend/app/rag/`.

---

## End-to-End RAG Overview

```mermaid
flowchart LR
    PDF["PDF Upload (/papers/upload)"] --> Val["Validate Ext, Size (<=50MB), %PDF, SHA-256"]
    Val --> Parse["SectionDetector (PyMuPDF get_text dict)"]
    Parse --> Seg["Page Segments + Original & Normalized Headings"]
    Seg --> Chunk["chunk_paper_pages (500 words, 100 overlap)"]
    Chunk --> Emb["BAAI/bge-small-en-v1.5 (384-d Vector)"]
    Emb --> DB["Neon Postgres (vector(384) HNSW + tsvector GIN)"]

    Query["User Question (/chat)"] --> Dense["Dense: 1 - (embedding_vec <=> qvec)"]
    Query --> Sparse["Sparse: ts_rank_cd(tsv_content) / BM25Okapi"]
    DB --> Dense
    DB --> Sparse
    Dense --> RRF["Reciprocal Rank Fusion (k=60)"]
    Sparse --> RRF
    RRF --> Cite["CitationBuilder (Paper, Page, Section, Excerpt)"]
    Cite --> LLM["LLMService (OpenAI / Gemini / Groq / Ollama)"]
```

*Explanation:* Uploaded PDFs are structurally parsed with PyMuPDF before chunking so every stored passage remembers its PDF page and academic heading. At query time, dense cosine vector similarity and sparse lexical search execute independently inside PostgreSQL and merge via Reciprocal Rank Fusion (`k=60`) before grounded answer generation.

---

## A. PDF Ingestion

1. **Upload Entrypoint:** `POST /api/v1/papers/upload` in `backend/app/api/routes/papers.py` authenticates the user (`get_current_user`) and confirms `Project` ownership (`verify_project_ownership`).
2. **Pre-Processing Validation:**
   - Sanitizes filename via `os.path.basename`.
   - Enforces `.pdf` suffix (`HTTP 400`).
   - Enforces size limit `len(content) <= settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024` (default **50 MB**, `HTTP 413`).
   - Verifies raw magic bytes `content[:4] == b"%PDF"` (`HTTP 400`).
   - Computes SHA-256 `file_hash`; if a matching hash already exists in the same `project_id`, returns the existing `Paper` row immediately without re-indexing.
3. **File & Metadata Persistence:** Stores PDF bytes via `ObjectStorageService` (Neon S3 via `boto3` if configured, else `./storage/uploads`), creates a `Paper` row (`ingestion_status="PROCESSING"`), and schedules `pdf_ingestion_service.process_and_index_paper_background(paper_id, pdf_bytes)` in FastAPI `BackgroundTasks` (using a standalone `SessionLocal()` DB session).
4. **URL / Metadata Discovery Ingestion (`POST /api/v1/papers/batch-process`):** If `pdf_url` is provided, `download_and_index_pdf` attempts HTTP download (`timeout=15.0`, checks `%PDF` signature) and routes into `process_and_index_paper`; otherwise `index_paper_abstract_and_metadata` indexes title/authors/year/venue/abstract into 1 chunk labeled `"Abstract"`.

---

## B. Section Detection

Implemented in `backend/app/rag/section_detector.py` (`SectionDetector`, singleton `section_detector`):

```mermaid
flowchart TD
    Open["Open PDF Bytes via fitz.open"] --> Dict["Extract page.get_text('dict') Blocks & Spans"]
    Dict --> Stats["Estimate body_font_size Weighted by Character Count"]
    Stats --> Filter["Skip Image Blocks, Vertical Dir Stamps & Small Footnotes (< body_size - 0.5)"]
    Filter --> Check["Check Typography (Bold/Medium/Caps/Larger Font), Numbering & Alias Patterns"]
    Check -->|"In References & Body Size Citation"| Stay["Keep 'References' State (Prevent Hijack)"]
    Check -->|"Matched Canonical Pattern"| Norm["Emit Normalized Heading + Keep Original Heading"]
    Check -->|"Prominent Heading, No Alias Match"| UnkHead["Preserve Original Heading as 'Unknown'"]
    Check -->|"Regular Body Prose"| Prose["Append Line to Active Section Segment"]
```

*Explanation:* Instead of brittle regex-only matching over flat text, `SectionDetector` inspects real PDF typography (`font_size`, bold/medium/heavy flags, `dir` text vector, `bbox` y-position margins) so rotated arXiv stamps, tiny footnotes, and numbered bibliography entries inside `References` do not corrupt section boundaries.

Key rules in `SectionDetector`:
- **Canonical Categories (`SECTION_ALIAS_PATTERNS`):** Maps aliases into `Abstract`, `Introduction`, `Background`, `Related Work`, `Problem Statement`, `Methodology`, `Experimental Setup`, `Dataset`, `Results`, `Discussion`, `Limitations`, `Conclusion`, `Conclusion & Future Work`, `Future Work`, and `References`.
- **Numbering Stripping (`NUMBERED_HEADING_RE`):** Handles `"1. INTRODUCTION"`, `"2.1 Proposed Method"`, `"III. EXPERIMENTAL RESULTS"`, `"A. Setup"` while saving the untouched `original_heading`.
- **Uncertainty Preservation:** Unrecognized headings (e.g., `"2. Taxonomy of Types of Self-Improvement"`, `"Appendix Z"`) and headerless notes default cleanly to `"Unknown"` instead of forcing a weak guess.
- **Bibliography Lock:** Once `References` is entered, author-year numbered entries (`48. Author, J., ...`, `et al.`) at body font size cannot flip `current_normalized_section` back to `Methodology` or `Results`; hyphenated prose like `"self-reference"` is excluded via negative lookbehind `(?<!-)\breferences?\b`.
- **Multi-Page Continuity:** Section state carries across page breaks; `section_bounds` persists `start_page` and `end_page` into `paper_sections`.

---

## C. Chunking

Implemented in `PDFIngestionService.chunk_paper_pages` (`backend/app/services/pdf_ingestion.py`):

- **Why Chunking Is Necessary:** Dense embedding models (`BAAI/bge-small-en-v1.5`, 512-token limit) and LLM extraction batch prompts require bounded, semantically coherent passages tied to exact page numbers.
- **Verified Exact Parameters:**
  - `chunk_size = 500` **words**
  - `overlap = 100` **words** (sliding step = `400` words)
- **Provenance Preservation:** Chunking operates inside each `(page_number, segment)` boundary so chunks never bleed across pages or sections. Every `DocumentChunk` stores:
  - `paper_id`, `project_id`, `chunk_index`
  - `page_number` (exact 1-based PDF page)
  - `section_name` (normalized section name, or `"Unknown"`)
  - `chunk_metadata`: `{"original_section": <str|None>, "normalized_section": <str>}`
- **Unstructured / Headerless Fallback:** If `segments` is empty/absent for a page, all page text becomes a single segment with `original_section=None` and `normalized_section="Unknown"`.
- **Re-Indexing Hygiene:** Before inserting chunks, `process_and_index_paper` deletes prior `PaperSection` and `DocumentChunk` rows for that `paper.id`. *(Note: `DocumentChunk.parent_id` exists on the ORM model as nullable and is always `None`; `ParentChildContextRetriever` is unused dead code.)*

---

## D. Embeddings

Implemented in `LocalEmbeddingService` (`backend/app/rag/embeddings.py`):

- **Model:** `BAAI/bge-small-en-v1.5` (configurable via `settings.EMBEDDING_MODEL_NAME`).
- **Dimensions:** `384` floating-point dimensions, L2-normalized (`normalize_embeddings=True`).
- **Why 384-d Dense Vectors:** Encodes semantic meaning so conceptually related text (e.g., *"overfitting on small clinical cohorts"* and *"poor generalization under limited sample sizes"*) exhibits high cosine similarity even without exact word overlap.
- **Asymmetric Query Prefix:** `embed_query(text)` prepends `"Represent this sentence for searching relevant passages: "` as recommended for BGE retrieval models; `embed_documents(texts)` encodes raw chunk text.
- **Storage:** Persisted doubly on `document_chunks` as JSON `embedding` (for SQLite & in-memory fallback) and PostgreSQL `pgvector` column `embedding_vec Vector(384)`.
- **Offline Test Fallback:** If `sentence_transformers` fails to load or `_model = False` in tests, `_fallback_embed()` generates a deterministic character-hash normalized 384-d vector so tests run offline without external downloads.

---

## E. Hybrid Retrieval & Reciprocal Rank Fusion

Orchestrated by `RAGOrchestrator.retrieve_context` (`backend/app/rag/orchestrator.py`):

1. **Dense Retrieval Path (`pgvector` Cosine Distance):**
   - Queries PostgreSQL using SQL `1 - (c.embedding_vec <=> CAST(:qvec AS vector)) AS dense_score`, backed by the HNSW index (`vector_cosine_ops`, `m=16`, `ef_construction=64` in `migrate_vector_fts.py`), filtered strictly by `c.project_id` and optional `c.paper_id = ANY(:paper_ids)`.
   - Fetches `dense_limit = top_k * 2`.
2. **Sparse Retrieval Path (PostgreSQL FTS + GIN / BM25Okapi):**
   - Queries PostgreSQL `c.tsv_content` (maintained automatically by trigger `trg_document_chunks_tsv` on insert/update, indexed via `idx_document_chunks_tsv` GIN index) using `ts_rank_cd(c.tsv_content, websearch_to_tsquery('english', :query))` with `plainto_tsquery` retry if syntax errors occur.
   - If PostgreSQL FTS returns `0` matches while dense returned results, falls back cleanly to `bm25_retriever.rank_chunks` over those dense results.
   - In SQLite or non-pgvector fallback mode (`_retrieve_fallback`), runs `BM25Retriever` (`rank_bm25.BM25Okapi`, or pure-Python `k1=1.5, b=0.75` fallback with `lower().split()` tokenization and `score > 0.001` filter) across the project's chunks, alongside NumPy cosine dot-product similarity.
3. **Reciprocal Rank Fusion (`k=60`):**
   - Implemented in `HybridRRFRetriever.reciprocal_rank_fusion(dense_results, sparse_results, rrf_k=60, top_k=10)` (`backend/app/rag/hybrid_retriever.py`):
     $$\text{RRF}(d) = \sum_{r \in \{\text{dense}, \text{sparse}\}} \frac{1}{60 + \text{rank}_r(d) + 1}$$
   - Deduplicates chunk IDs appearing in both lists, boosts chunks ranked highly by both semantic vectors and exact keyword matches, and returns top candidates sorted by fused RRF score.
   - **Why Combining Both Works:** Dense vectors recover paraphrased methodology/findings, while sparse FTS/BM25 catches exact model names (`BERT`, `GPT-4`), dataset acronyms (`PubMedQA`, `CIFAR-10`), and metrics (`F1`, `MRR@10`) that dense embeddings can blur.

> [!NOTE]
> **Audited Unused Files in `backend/app/rag/`:** `CrossEncoderReranker` (`reranker.py`), `AcademicQueryRewriter` (`query_rewriter.py`), `ParentChildContextRetriever` (`parent_child.py`), and `RAGRouter` (`routing.py`) are present in the repository but currently have **zero callers** in `orchestrator.py` or any service.

---

## F. RAG Question Answering Flow

Executed by `POST /api/v1/chat` and `POST /api/v1/chat/assistant` (`backend/app/api/routes/chat.py`):

1. **Ownership & Guardrails:** Authenticates user, verifies `project_id` ownership (`verify_project_ownership`) and conversation ownership; `/chat/assistant` also checks a security regex blocking queries asking for passwords/secret keys.
2. **Retrieval:** Calls `rag_orchestrator.retrieve_context(db, project_id, query, paper_ids=req.paper_ids, strategy=req.strategy or "hybrid", top_k=6)`.
3. **Citation Construction:** `CitationBuilder.build_citations` deduplicates chunks by `(paper_id, page_number)` and extracts `{paper_id, title, year, doi, page_number, section_name, excerpt (<=250 chars)}`.
4. **Prompt Construction & Generation:** `LLMService.generate_grounded_answer` formats retrieved chunks as `[Source i | Paper: <title> | Page <n> | Section: <sec>]` and instructs the per-user provider (`OpenAI` / `Gemini` / `Groq` / `Ollama`, `temperature=0.2`) to cite `[Source X]` strictly without hallucinating.
5. **Fallback & Persistence:** If no external LLM key or local Ollama endpoint succeeds, `generate_grounded_answer` returns a `provider: "deterministic-offline"` synthesis listing the top 3 retrieved excerpts verbatim. Both user and assistant `Message` rows (with JSON `citations`) are stored in PostgreSQL/SQLite.

### Illustrative Example (Fictional / Not Production Output)

> *Note: The example below illustrates internal control flow using synthetic data and does not represent an actual logged production response.*

- **User Question:** `"What limitations have researchers identified in existing machine learning approaches for this problem?"`
- **Retrieval (`strategy="hybrid"`, `top_k=6`):**
  - Dense vector query embeds *"Represent this sentence for searching relevant passages: What limitations have researchers identified..."* and retrieves chunks discussing *"small sample generalization"* and *"domain shift"* via HNSW `<=>`.
  - Sparse FTS matches `websearch_to_tsquery('english', ...)` for `"limitations"`, `"machine"`, `"learning"`, matching chunks in `Limitations` and `Discussion` sections.
  - RRF (`k=60`) merges both lists; a chunk appearing at Rank #1 (Dense) and Rank #2 (Sparse) receives $\frac{1}{62} + \frac{1}{63} \approx 0.0320$.
- **Context Passed to LLM:**
  - `[Source 1 | Paper: Clinical RAG Study (Synthetic) | Page 7 | Section: Limitations] "Our evaluation is limited to English-language clinical notes and lacks scanned-PDF OCR support..."`
- **Grounded Response:** Synthesizes those exact constraints referencing `[Source 1]` and returns structured `citations` with `page_number: 7` and `section_name: "Limitations"`.

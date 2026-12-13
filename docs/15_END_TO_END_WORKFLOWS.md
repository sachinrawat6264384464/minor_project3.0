# 15 — End-to-End Workflows & Visual Data Flow Diagrams

Every Mermaid diagram in this document reflects the actual implemented code paths verified in `frontend/src/` and `backend/app/`.

---

## 1. Frontend-to-Backend API Communication Flow

```mermaid
sequenceDiagram
    participant UI as "Next.js 15 Page Component"
    participant API as "frontend/src/lib/api.ts"
    participant Auth as "auth.py (get_current_user)"
    participant Route as "FastAPI Router"
    participant DB as "PostgreSQL / SQLite Session"

    UI->>API: "apiRequest(endpoint, options) or apiUpload(endpoint, formData)"
    API->>API: "Read localStorage.getItem('token') -> Authorization: Bearer ..."
    API->>Route: "HTTP Request to NEXT_PUBLIC_API_URL (/api/v1/...)"
    Route->>Auth: "Depends(get_current_user)"
    Auth->>DB: "Query User by JWT sub"
    alt "Invalid or Missing Token (DEMO_MODE=false)"
        Auth-->>API: "401 Unauthorized"
        API-->>UI: "Throw ApiError(detail, 401) -> Render Sign-In Banner"
    else "Valid User"
        Route->>DB: "verify_project_ownership(db, project_id, current_user)"
        alt "Cross-Tenant or Missing ID"
            Route-->>UI: "404 Not Found"
        else "Authorized"
            Route->>DB: "Execute Service / ORM Query"
            DB-->>Route: "Persisted Rows"
            Route-->>UI: "200 OK JSON Response"
        end
    end
```

*Explanation:* Every protected frontend action injects the user's JWT Bearer token via `api.ts`, validates identity and project ownership on the server, and surfaces real HTTP `401` / `404` / `409` / `500` errors via `ApiError`.

---

## 2. User Authentication Flow

```mermaid
flowchart TD
    Start["User Opens / or /login or /register"] --> Drawer["FloatingRAGBot Auth Concierge Opens"]
    Drawer --> Check["GET /api/v1/auth/check-user?identifier=..."]
    Check -->|"Exists"| Pass["Prompt Password -> POST /api/v1/auth/login/json"]
    Check -->|"New User"| Reg["Prompt Full Name & Password -> POST /api/v1/auth/register"]
    Pass --> Lock{"failed_login_attempts >= 3?"}
    Lock -->|"Yes (< 3 mins)"| Reject429["HTTP 429 Lockout Enforced"]
    Lock -->|"No"| Verify["Verify 12-Round Bcrypt Hash"]
    Verify -->|"Invalid"| IncFail["Increment failed_login_attempts -> HTTP 401"]
    Verify -->|"Valid"| Issue["Reset Counter & Issue HS256 JWT"]
    Reg --> Hash["Bcrypt Hash + Insert User Row"] --> Issue
    Issue --> Store["Save token & user in localStorage -> Redirect /dashboard"]
```

*Explanation:* Users authenticate through the conversational drawer or `/login` redirect. Three consecutive failed logins trigger a 3-minute lockout enforced in both `users.locked_until` on the backend and `localStorage` on the client.

---

## 3. Research Project Creation Flow

```mermaid
flowchart LR
    Dash["/dashboard Page Loads"] --> List["GET /api/v1/projects (Filtered by current_user.id)"]
    List --> Modal["User Clicks New Project"]
    Modal --> Form["Submit title, research_topic, description, primary_question"]
    Form --> Post["POST /api/v1/projects"]
    Post --> Create["Insert Project Row Linked to user_id"]
    Create --> Refresh["Append Project Card -> Navigate /workspace/{projectId}"]
```

*Explanation:* Each project acts as a hard multi-tenant boundary inside PostgreSQL (`Project.user_id`), isolating papers, vector chunks, chat conversations, analyses, and reports.

---

## 4. PDF Upload & Background Ingestion Flow

```mermaid
flowchart TD
    Up["POST /api/v1/papers/upload (project_id + file)"] --> Own["verify_project_ownership"]
    Own --> Ext{"Ends with .pdf?"}
    Ext -->|"No"| E400["HTTP 400 Only PDF Supported"]
    Ext -->|"Yes"| Size{"len <= MAX_UPLOAD_SIZE_MB (50 MB)?"}
    Size -->|"No"| E413["HTTP 413 Payload Too Large"]
    Size -->|"Yes"| Magic{"Starts with %PDF?"}
    Magic -->|"No"| E400b["HTTP 400 Invalid PDF Content"]
    Magic -->|"Yes"| Hash["Compute SHA-256 file_hash"]
    Hash --> Dup{"Duplicate in project?"}
    Dup -->|"Yes"| RetDup["Return Existing Paper Row"]
    Dup -->|"No"| SaveFS["Save PDF via ObjectStorageService (Neon S3 or ./storage/uploads)"]
    SaveFS --> Insert["Insert Paper (ingestion_status='PROCESSING')"]
    Insert --> BG["Enqueue BackgroundTasks -> process_and_index_paper_background"]
    BG --> NewSess["Open Independent SessionLocal()"]
    NewSess --> Parse["SectionDetector -> Chunking -> BGE Embeddings -> Commit INDEXED"]
    Parse --> AutoExt{"has_configured_provider()?"}
    AutoExt -->|"Yes"| RunExt["Trigger Phase 1 Structured Extraction (force_reextract=True)"]
    AutoExt -->|"No"| Done["Close SessionLocal()"]
    RunExt --> Done
```

*Explanation:* Upload validation rejects spoofed/oversized files synchronously, deduplicates by SHA-256 hash per project, persists the file, and hands off parsing, embedding, and optional Phase 1 auto-extraction to an isolated background database session.

---

## 5. PDF Parsing & Section Detection Flow

```mermaid
flowchart TD
    Bytes["Raw PDF Bytes"] --> Fit["fitz.open(stream=pdf_bytes, filetype='pdf')"]
    Fit --> Loops["Iterate Pages -> Blocks (type==0 Text) -> Lines -> Spans"]
    Loops --> Stats["Estimate body_font_size via Weighted Character Histogram"]
    Stats --> LineLoop["Evaluate Each Horizontal Line"]
    LineLoop --> Guard{"Small Footnote, Vertical Margin, or Bibliography Entry?"}
    Guard -->|"Yes"| KeepBody["Treat as Prose in Active Section"]
    Guard -->|"No"| Match{"Match Canonical Alias or Prominent Heading?"}
    Match -->|"Canonical Alias"| SetNorm["Switch Section: Save original_section + normalized_section"]
    Match -->|"Prominent Non-Standard"| SetUnk["Switch Section: Preserve original_section, normalized='Unknown'"]
    Match -->|"Standard Text"| KeepBody
    SetNorm --> Bounds["Record Multi-Page start_page / end_page in paper_sections"]
    SetUnk --> Bounds
    KeepBody --> Bounds
```

*Explanation:* `SectionDetector` preserves original layout headings while normalizing academic aliases, using page typography and bibliography-entry locks so vertical watermarks and reference lists do not corrupt section boundaries.

---

## 6. Chunking & Embedding Flow

```mermaid
flowchart LR
    Segs["Page Segments [{text, original_section, normalized_section}]"] --> Loop["For Each Segment on Page N"]
    Loop --> Split["Split Into 500-Word Windows (Step 400, Overlap 100)"]
    Split --> Meta["Attach page_number, section_name, chunk_metadata"]
    Meta --> BGE["LocalEmbeddingService.embed_documents (BAAI/bge-small-en-v1.5)"]
    BGE --> Vec["L2-Normalized 384-d Vector"]
    Vec --> Write["Save embedding (JSON) + embedding_vec (Vector 384) to document_chunks"]
    Write --> Trig["PostgreSQL Trigger Auto-Populates tsv_content (tsvector GIN)"]
```

*Explanation:* Chunks never cross page or section boundaries. Each chunk stores dual vector formats (`JSON` + `pgvector Vector(384)`) alongside a PostgreSQL trigger-maintained full-text `tsvector` column.

---

## 7. Hybrid Retrieval Flow

```mermaid
flowchart TD
    Q["User Query + project_id (+ optional paper_ids)"] --> CheckDB{"PostgreSQL Dialect?"}
    CheckDB -->|"Yes"| EmbedQ["Embed Query with BGE Retrieval Prefix"]
    EmbedQ --> Dense["SQL HNSW Cosine Search (LIMIT top_k * 2)"]
    Q --> Sparse["SQL ts_rank_cd on tsv_content GIN (LIMIT top_k * 2)"]
    Dense -->|"0 Sparse Hits?"| BM25Sub["BM25Okapi Re-Score Dense Candidates"]
    Dense --> RRF["Reciprocal Rank Fusion: sum(1 / (60 + rank + 1))"]
    Sparse --> RRF
    BM25Sub --> RRF
    CheckDB -->|"SQLite / Fallback"| Mem["In-Memory NumPy Cosine + BM25Okapi"]
    Mem --> RRF
    RRF --> Out["Return Top-K Deduplicated Chunks"]
```

*Explanation:* Dense vector search captures conceptual paraphrases while PostgreSQL FTS / BM25 captures exact terms and metrics; RRF (`k=60`) merges both ranked lists cleanly without fragile score calibration.

---

## 8. RAG Question Answering Flow

```mermaid
flowchart LR
    Ask["POST /api/v1/chat (project_id, message, strategy)"] --> Guard["Verify Project & Conversation Ownership"]
    Guard --> SaveU["Insert User Message Row"]
    SaveU --> Ret["RAGOrchestrator.retrieve_context (top_k=6)"]
    Ret --> Cites["CitationBuilder.build_citations (Deduplicate Paper + Page)"]
    Cites --> Prompt["Format [Source 1..N] Grounded Prompt"]
    Prompt --> LLM["LLMService.generate_grounded_answer (Per-User Provider)"]
    LLM -->|"Success"| SaveA["Save Assistant Message + JSON Citations"]
    LLM -->|"No Key / Error"| Fallback["Deterministic Verbatim Excerpt Synthesis"] --> SaveA
    SaveA --> UI["Render Chat Answer + Clickable Page Citations"]
```

*Explanation:* Retrieved passages are packaged into numbered `[Source i]` context blocks and citation objects before calling the user's selected LLM backend, keeping answers grounded in actual indexed text.

---

## 9. Structured Extraction Flow (Phase 1)

```mermaid
flowchart TD
    Start["POST /api/v1/papers/{id}/extract"] --> Conflict{"Active PROCESSING Row < 15m?"}
    Conflict -->|"Yes"| E409["Return HTTP 409 Conflict"]
    Conflict -->|"No"| ReCheck{"COMPLETED Exists & !force_reextract?"}
    ReCheck -->|"Yes"| ReturnCached["Return Existing Active Analysis"]
    ReCheck -->|"No"| Create["Insert New PROCESSING Version (is_active=False)"]
    Create --> RunBG["BackgroundTasks -> SessionLocal()"]
    RunBG --> Select["Select Non-References Chunks (or 4 Hybrid RAG Probes)"]
    Select --> Batches["Partition <= 6 Chunks / <= 12,000 Chars"]
    Batches --> CallLLM["generate_structured_json + Enforce 9 Top-Level Keys"]
    CallLLM -->|"Non-Retryable Auth Error"| MarkFail["Set New Row FAILED (Prior is_active Untouched)"]
    CallLLM -->|"Validated JSON"| Consolidate["Merge Multi-Batch Outputs -> EvidenceValidator"]
    Consolidate --> Promote["Deactivate Prior is_active -> Set COMPLETED/PARTIAL (is_active=True)"]
```

*Explanation:* Structured extraction never overwrites an existing verified analysis until the new version finishes batch consolidation and passes deterministic evidence checks.

---

## 10. Evidence Validation Flow

```mermaid
flowchart TD
    In["Raw Field {status, text, items, evidence}"] --> S1{"raw_status == 'not_found'?"}
    S1 -->|"Yes"| NF["Return Empty not_found Field"]
    S1 -->|"No"| Loop["For Each Evidence Entry"]
    Loop --> Own{"chunk_id in paper chunks_by_id?"}
    Own -->|"No"| Drop["Increment rejected_evidence_count & Drop"]
    Own -->|"Yes"| Pg{"page_number == chunk.page_number?"}
    Pg -->|"No"| Drop
    Pg -->|"Yes"| Txt{"Normalized Quote Matches Chunk?"}
    Txt -->|"No"| Drop
    Txt -->|"Yes"| Keep["Keep Evidence with DB Section & Page"]
    Keep --> HasEv{"valid_evidence Non-Empty?"}
    HasEv -->|"No"| NF
    HasEv -->|"Yes"| Quant{"Quantitative Numbers Match Chunks?"}
    Quant -->|"Mismatch"| Uncert["Set status='uncertain', Confidence 0.25-0.70"]
    Quant -->|"All Verified"| CheckRej{"Any Rejected Entries or raw=='uncertain'?"}
    CheckRej -->|"Yes"| Uncert
    CheckRej -->|"No"| Found["Set status='found', Confidence 0.55-0.95"]
```

*Explanation:* `EvidenceValidator` strips unsupported citations, corrects section labels from DB chunk metadata, verifies numerical tokens on quantitative fields, and guarantees zero fabricated quotes are saved.

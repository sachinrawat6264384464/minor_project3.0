# 05 — Structured Research Extraction & Evidence Validation (Phase 1)

Phase 1 adds an automated, versioned, **anti-hallucination structured extraction pipeline** implemented across `backend/app/schemas/extraction.py`, `backend/app/services/extraction_service.py`, `backend/app/rag/evidence_validator.py`, and `backend/app/api/routes/papers.py`.

---

## 1. The Nine Research Dimensions

Every indexed paper is analyzed to populate `PaperExtractionData` across **9 strictly typed `ExtractedField` slots**:

| # | Schema Key | Label | What It Captures | Why It Matters |
|---|---|---|---|---|
| 1 | `objective` | Research Objective | Primary aim, hypothesis, or contribution of the paper | Enables fast screening of paper relevance |
| 2 | `problem_statement` | Problem Statement | Specific scientific/technical gap or bottleneck addressed | Frames motivation and problem alignment |
| 3 | `methodology` | Methodology | Experimental pipeline, framework, or study design | Clarifies how the authors solve the problem |
| 4 | `models_algorithms` | Models / Algorithms | Architectures, statistical models, baselines, or algorithms | Supports method comparison and baseline lookup |
| 5 | `datasets` | Datasets | Named corpora, benchmarks, or clinical/domain datasets | Shows evaluation scope and data assumptions |
| 6 | `evaluation_metrics` | Evaluation Metrics | Quantitative/qualitative criteria (`F1`, `Recall@5`, `MRR`, etc.) | Prevents apples-to-oranges metric comparisons |
| 7 | `results` | Experimental Results | Grounded empirical numbers and comparative findings | Captures verified empirical outcomes |
| 8 | `limitations` | Limitations | Explicitly stated constraints, failure modes, threats to validity | Exposes open boundaries reported by authors |
| 9 | `future_work` | Future Work | Follow-up research directions and open challenges | Highlights author-suggested next steps |

---

## 2. Verified Pydantic v2 Schemas (`backend/app/schemas/extraction.py`)

### Field Status & Validation Invariants

- **`FieldStatus`:** `"found" | "not_found" | "uncertain"`
- **`ExtractionStatus` (run-level):** `"NOT_STARTED" | "PROCESSING" | "COMPLETED" | "PARTIAL" | "FAILED"`
- **`Evidence` (`extra="forbid"`):**
  - `quote: str` (`min_length=3`)
  - `page_number: int` (`ge=1`)
  - `original_section: Optional[str]`
  - `normalized_section: Optional[str]`
  - `chunk_id: str` (`min_length=1`)
- **`ExtractedField` (`extra="forbid"`):**
  - `status: FieldStatus`
  - `text: Optional[str] = None`
  - `items: List[str] = Field(default_factory=list)`
  - `evidence: List[Evidence] = Field(default_factory=list)`
  - `confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)`
  - **`@model_validator(mode="after")` enforces:**
    - `"not_found"` **cannot** contain `evidence`, non-empty `text`, or `items` (prevents fabricated claims on missing fields).
    - `"found"` **must** contain text/items **and** at least one supporting `Evidence` object.
    - `"uncertain"` with claims **must** still cite available `evidence`.
- **`PaperExtractionData` (`extra="allow"` for forward evolution):** Contains `paper_id`, `extraction_version` (`"1.0"`), `extraction_status`, `provider_used`, `model_used`, `created_at`, `updated_at`, plus all 9 `ExtractedField` properties.

---

## 3. Extraction Engine Execution (`ResearchExtractionService`)

Implemented in `backend/app/services/extraction_service.py`:

```mermaid
flowchart TD
    Trigger["Auto after PDF Upload OR POST /papers/{id}/extract"] --> Guard["create_processing_record: Check PROCESSING Conflict (409) & 15m Stale Recovery"]
    Guard -->|"Already COMPLETED & !force_reextract"| Reuse["Return Existing Verified Analysis"]
    Guard -->|"New Version Created (PROCESSING)"| Load["Load DocumentChunks Scoped by (paper_id, project_id)"]
    Load --> Filter["Exclude Pure 'References' Chunks Unless Very Short"]
    Filter --> CheckSec{"Distinct Known Headings Found?"}
    CheckSec -->|"Yes"| Order["Sort by PRIORITY_SECTION_ORDER -> Page -> Chunk Index"]
    CheckSec -->|"No & > 12 Chunks"| RAGProbe["4 Paper-Scoped Hybrid RAG Probes (paper_ids=[paper.id])"]
    Order --> Batch["Build Bounded Batches (<= 6 chunks, <= 12,000 chars)"]
    RAGProbe --> Batch
    Batch --> Call["LLMService.generate_structured_json (JSON Mode + Nested Schema Validation)"]
    Call -->|"Auth/Config Error"| FailFast["Abort Immediately (retryable=False) -> status='FAILED'"]
    Call -->|"Transient Error / Malformed Shape"| Retry["Bounded Retry (max_retries=2)"]
    Retry -->|"Succeeded"| Merge["_merge_batch_extractions Across All Batches"]
    Merge --> Val["EvidenceValidator.validate_extraction_payload"]
    Val --> Save["Deactivate Prior is_active Row -> Save COMPLETED/PARTIAL (is_active=True)"]
```

*Explanation:* Rather than sending an entire large paper blindly to an LLM, `ResearchExtractionService` filters out bibliography chunks, orders or RAG-probes relevant chunks into `<= 12,000`-character batches, validates that LLM responses follow the nested 9-key JSON structure, merges multi-batch discoveries, and passes everything through `EvidenceValidator` before touching the active version pointer.

### Key Operational Safeguards
- **Hybrid RAG Fallback:** When a PDF lacks reliable typography headings (`distinct_known_sections` is empty and chunks `> 12`), it preserves the first 3 opening chunks and runs 4 targeted `rag_orchestrator.retrieve_context(..., paper_ids=[paper.id], strategy="hybrid", top_k=4)` probes covering Objective/Problem, Methodology/Models, Datasets/Results, and Limitations/Future Work.
- **No Unnecessary Re-Extraction:** Unless `force_reextract=True`, calling `POST /extract` on an unchanged paper with an active `COMPLETED` version returns the existing analysis cleanly. (`process_and_index_paper` passes `force_reextract=True` when chunks are rebuilt so old `chunk_id` citations do not linger.)
- **Provider Failure Isolation:** Unconfigured keys, HTTP `401`/`403`, or `AuthenticationError` raise `LLMProviderError(..., retryable=False)` to fail fast on attempt 1 rather than burning all batches. Failures persist `status="FAILED"` with a safe error message—never mislabeling provider failures as `not_found`.
- **Non-Destructive Versioning & Crash Recovery:** Each run increments `version_number` (`is_active=False` initially). Previous active `COMPLETED`/`PARTIAL` rows stay `is_active=True` until a replacement run validates and commits. If a background worker crashes mid-run leaving a `PROCESSING` row older than 15 minutes, the next `create_processing_record` expires it to `FAILED` instead of permanently deadlocking at HTTP `409`.

---

## 4. Anti-Hallucination Evidence Validation (`EvidenceValidator`)

Implemented in `backend/app/rag/evidence_validator.py`:

```mermaid
flowchart LR
    Raw["Consolidated 9-Field LLM Payload"] --> Loop["For Each Evidence Entry"]
    Loop --> C1{"chunk_id in Target Paper Chunks?"}
    C1 -->|"No / Wrong Paper"| Rej["Reject Evidence Entry"]
    C1 -->|"Yes"| C2{"page_number == Chunk page_number?"}
    C2 -->|"No"| Rej
    C2 -->|"Yes"| C3{"verify_quote_in_chunk Passes?"}
    C3 -->|"No"| Rej
    C3 -->|"Yes"| Dedup["Deduplicate (chunk_id, normalized_quote)"]
    Dedup --> Num{"results/evaluation_metrics: All Claim Numbers in Chunks?"}
    Num -->|"No"| Downgrade["Force status='uncertain', Lower Confidence"]
    Num -->|"Yes"| Final["Compute Deterministic Confidence (0.25 - 0.95)"]
```

*Explanation:* Every LLM citation must pass deterministic Python verification against the real PostgreSQL/SQLite `DocumentChunk` records. Hallucinated chunk IDs, wrong page numbers, cross-paper citations, and unsupported numeric percentages are either dropped or force-downgraded before saving.

### Exact Validation Mechanics
1. **Strict Ownership & Page Provenance:** Verifies `chunk_id in chunks_by_id`, `chunk["paper_id"] == target_paper_id`, and `provided_page == chunk["page_number"]`. Overwrites section labels from persisted chunk metadata (`section_name`, `chunk_metadata["original_section"]`).
2. **Safe Quote Normalization (`verify_quote_in_chunk`):**
   - Expands Unicode ligatures (`ﬀ`, `ﬁ`, `ﬂ`, `ﬃ`, `ﬄ` -> `ff`, `fi`, `fl`, `ffi`, `ffl`), unifies smart quotes/dashes, collapses whitespace (`quality=1.0`).
   - Strips outer punctuation (`quality=0.98`) and line-break hyphen splits (`re.sub(r"-\s+", "", ...)`, `quality=0.95`).
   - For quotes `>= 6` words with minor OCR punctuation drift, checks numeric subsets AND localized sliding-window `>= 92%` word sequence overlap (`quality=0.85`).
3. **Zero-Evidence Rejection:** If zero valid evidence records survive for a field, the field is converted to `status="not_found"` with `text=None, items=[], evidence=[]`.
4. **Numeric Claim Guard (`results`, `evaluation_metrics`):** Strips thousands-separator commas (`1,000 -> 1000`) and verifies all numbers in summary/items exist in the verified evidence or source chunks; unsupported numbers downgrade `"found"` to `"uncertain"`.
5. **Deterministic Confidence:** Derived purely from evidence match quality, multi-passage count (`>= 2`), and alignment with `EXPECTED_SECTIONS_BY_FIELD` (`0.55–0.95` for `found`; `0.25–0.70` for `uncertain`).
6. **Overall Run Status:** Classified `"PARTIAL"` if `had_batch_failures`, `found_count == 0`, or `(found_count < 3 and uncertain_count > 0)`; otherwise `"COMPLETED"`.

---

## 5. Sample Schema Instance (Fictional Illustrative Data)

> *Note: The JSON below uses purely fictional example content to illustrate the verified `PaperExtractionData` shape.*

```json
{
  "paper_id": "00000000-0000-0000-0000-000000000001",
  "extraction_version": "1.0",
  "extraction_status": "PARTIAL",
  "provider_used": "openai",
  "model_used": "gpt-4o-mini",
  "objective": {
    "status": "found",
    "text": "Evaluate layout-aware chunking for reducing citation errors in clinical literature QA.",
    "items": ["Reduce citation errors in clinical QA"],
    "evidence": [
      {
        "quote": "We aim to reduce citation errors in clinical literature QA using layout-aware chunking.",
        "page_number": 1,
        "original_section": "1. Introduction",
        "normalized_section": "Introduction",
        "chunk_id": "chk-fictional-001"
      }
    ],
    "confidence": 0.82
  },
  "datasets": {
    "status": "found",
    "text": "Evaluated on SyntheticMedQA.",
    "items": ["SyntheticMedQA"],
    "evidence": [
      {
        "quote": "Experiments were conducted on SyntheticMedQA (1,200 pairs).",
        "page_number": 3,
        "original_section": "3.1 Datasets",
        "normalized_section": "Dataset",
        "chunk_id": "chk-fictional-004"
      }
    ],
    "confidence": 0.82
  },
  "future_work": {
    "status": "not_found",
    "text": null,
    "items": [],
    "evidence": [],
    "confidence": null
  }
}
```

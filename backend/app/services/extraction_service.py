import asyncio
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db import session as db_session_module
from app.models.chunk import DocumentChunk
from app.models.paper import Paper, PaperAnalysis
from app.rag.evidence_validator import evidence_validator
from app.rag.orchestrator import rag_orchestrator
from app.schemas.extraction import (
    EXTRACTION_FIELD_NAMES,
    PaperExtractionData,
    PaperAnalysisResponse,
)
from app.services.llm_service import LLMProviderError, llm_service

logger = logging.getLogger("researchgap.extraction")

EXTRACTION_VERSION = "1.0"
DEFAULT_BATCH_MAX_CHUNKS = 6
DEFAULT_BATCH_MAX_CHARS = 12000
DEFAULT_MAX_RETRIES = 2

# Canonical sections relevant across extraction passes (prioritized over References/boilerplate)
PRIORITY_SECTION_ORDER = [
    "Abstract",
    "Introduction",
    "Problem Statement",
    "Background",
    "Methodology",
    "Experimental Setup",
    "Dataset",
    "Results",
    "Discussion",
    "Limitations",
    "Conclusion",
    "Conclusion & Future Work",
    "Future Work",
    "Related Work",
    "Unknown",
]

EXTRACTION_SYSTEM_PROMPT = """You are a strict academic research extraction engine.
Given indexed passages from ONE research paper, extract structured research information into valid JSON ONLY.

Extract EXACTLY these 9 keys:
1. "objective": Primary goal or aim of the study.
2. "problem_statement": Specific scientific/technical problem or gap addressed.
3. "methodology": Proposed approach, experimental pipeline, or research design.
4. "models_algorithms": Specific models, neural architectures, mathematical methods, or algorithms used/proposed.
5. "datasets": Specific datasets, corpora, or benchmarks evaluated.
6. "evaluation_metrics": Quantitative/qualitative metrics used (e.g., F1, Accuracy, Recall@5, MRR, Dice, latency).
7. "results": Key empirical findings and quantitative performance comparisons reported.
8. "limitations": Explicitly stated limitations, constraints, failure modes, or threats to validity.
9. "future_work": Suggested future research directions or open problems.

Output MUST be ONE valid top-level JSON object containing those exact 9 top-level keys (do NOT return a single flat field object):
{
  "objective": {
    "status": "found" | "not_found" | "uncertain",
    "text": "Concise factual summary grounded ONLY in the passages (MUST be null if status is not_found)",
    "items": ["Distinct extracted item 1"],
    "evidence": [
      {
        "quote": "EXACT verbatim substring copied from the passage content below",
        "page_number": 1,
        "original_section": "Original heading shown or null",
        "normalized_section": "Normalized section name",
        "chunk_id": "EXACT chunk_id from the passage header"
      }
    ]
  },
  "problem_statement": { "status": "not_found", "text": null, "items": [], "evidence": [] },
  "methodology": { "status": "not_found", "text": null, "items": [], "evidence": [] },
  "models_algorithms": { "status": "not_found", "text": null, "items": [], "evidence": [] },
  "datasets": { "status": "not_found", "text": null, "items": [], "evidence": [] },
  "evaluation_metrics": { "status": "not_found", "text": null, "items": [], "evidence": [] },
  "results": { "status": "not_found", "text": null, "items": [], "evidence": [] },
  "limitations": { "status": "not_found", "text": null, "items": [], "evidence": [] },
  "future_work": { "status": "not_found", "text": null, "items": [], "evidence": [] }
}

CRITICAL RULES:
- NEVER fabricate or guess missing fields. If a passage batch does not cover a field, set status="not_found", text=null, items=[], evidence=[].
- If evidence is ambiguous or incomplete, set status="uncertain" and cite whatever supporting evidence exists.
- EVERY "quote" MUST be copied verbatim from the provided chunk content, and MUST cite the EXACT "chunk_id" and "page_number" shown in that passage's header.
- Do NOT report numerical metrics unless explicitly present in the quoted evidence.
- Output ONLY a single valid JSON object with those 9 keys."""


class ExtractionConflictError(RuntimeError):
    """Raised when extraction is already actively running for a paper."""
    pass


class ResearchExtractionService:
    def __init__(
        self,
        batch_max_chunks: int = DEFAULT_BATCH_MAX_CHUNKS,
        batch_max_chars: int = DEFAULT_BATCH_MAX_CHARS,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ):
        self.batch_max_chunks = batch_max_chunks
        self.batch_max_chars = batch_max_chars
        self.max_retries = max_retries

    def _load_paper_chunks(self, db: Session, paper: Paper) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        """Load DocumentChunks scoped strictly to this paper & project."""
        rows = (
            db.query(DocumentChunk)
            .filter(
                DocumentChunk.paper_id == paper.id,
                DocumentChunk.project_id == paper.project_id,
            )
            .order_by(DocumentChunk.page_number.asc(), DocumentChunk.chunk_index.asc())
            .all()
        )
        chunk_dicts: List[Dict[str, Any]] = []
        chunks_by_id: Dict[str, Dict[str, Any]] = {}
        for c in rows:
            d = {
                "id": str(c.id),
                "paper_id": str(c.paper_id),
                "project_id": str(c.project_id),
                "chunk_index": c.chunk_index,
                "page_number": int(c.page_number or 1),
                "section_name": c.section_name or "Unknown",
                "chunk_metadata": c.chunk_metadata or {},
                "content": c.content or "",
            }
            chunk_dicts.append(d)
            chunks_by_id[d["id"]] = d
        return chunk_dicts, chunks_by_id

    def _select_candidate_chunks(
        self,
        db: Session,
        paper: Paper,
        all_chunks: List[Dict[str, Any]],
        chunks_by_id: Dict[str, Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        Select high-value chunks ordered by academic section relevance.
        Excludes pure References bibliography unless the paper has very few chunks.
        If reliable sections are absent, uses Hybrid RAG retrieval fallback scoped to paper_id.
        """
        non_ref = [c for c in all_chunks if c["section_name"] != "References"]
        candidates = non_ref if non_ref else all_chunks
        if not candidates:
            return []

        distinct_known_sections = {
            c["section_name"] for c in candidates if c["section_name"] not in ("Unknown", "Body Text", "References")
        }

        # If reliable section structure is missing AND corpus is long, use hybrid retrieval probes
        if not distinct_known_sections and len(candidates) > self.batch_max_chunks * 2:
            probe_queries = [
                "research objective problem statement abstract",
                "methodology proposed model algorithm architecture",
                "datasets benchmarks evaluation metrics experimental results",
                "limitations threats to validity future work conclusion",
            ]
            selected_ids: List[str] = []
            seen_ids = set()
            # Always keep opening page chunks (title/abstract)
            for c in candidates[:3]:
                if c["id"] not in seen_ids:
                    seen_ids.add(c["id"])
                    selected_ids.append(c["id"])

            for pq in probe_queries:
                try:
                    retrieved = rag_orchestrator.retrieve_context(
                        db=db,
                        project_id=paper.project_id,
                        query=pq,
                        paper_ids=[paper.id],
                        strategy="hybrid",
                        top_k=4,
                    )
                    for r in retrieved:
                        cid = str(r["id"])
                        if cid in chunks_by_id and cid not in seen_ids:
                            seen_ids.add(cid)
                            selected_ids.append(cid)
                except Exception as exc:
                    logger.warning("RAG probe fallback note for paper %s: %s", paper.id, type(exc).__name__)

            if len(selected_ids) >= 3:
                return [chunks_by_id[cid] for cid in selected_ids]

        # Section-aware ordering: sort by academic section priority, then page/chunk order
        priority_map = {sec: idx for idx, sec in enumerate(PRIORITY_SECTION_ORDER)}
        ordered = sorted(
            candidates,
            key=lambda c: (
                priority_map.get(c["section_name"], len(PRIORITY_SECTION_ORDER)),
                c["page_number"],
                c["chunk_index"],
            ),
        )
        return ordered

    def _build_chunk_batches(
        self,
        chunks: List[Dict[str, Any]],
        max_chunks: Optional[int] = None,
        max_chars: Optional[int] = None,
    ) -> List[List[Dict[str, Any]]]:
        """Partition selected chunks into bounded prompt batches to avoid context overflow."""
        limit_chunks = max_chunks or self.batch_max_chunks
        limit_chars = max_chars or self.batch_max_chars
        batches: List[List[Dict[str, Any]]] = []
        current_batch: List[Dict[str, Any]] = []
        current_chars = 0

        for c in chunks:
            text_len = len(c.get("content", ""))
            if current_batch and (
                len(current_batch) >= limit_chunks
                or current_chars + text_len > limit_chars
            ):
                batches.append(current_batch)
                current_batch = []
                current_chars = 0

            current_batch.append(c)
            current_chars += text_len

        if current_batch:
            batches.append(current_batch)
        return batches

    @staticmethod
    def _format_batch_prompt(paper: Any, batch: List[Dict[str, Any]], batch_idx: int, total_batches: int) -> str:
        passages = []
        for c in batch:
            meta = c.get("chunk_metadata") or {}
            orig_sec = meta.get("original_section") or "Unspecified"
            norm_sec = c.get("section_name") or "Unknown"
            passages.append(
                f"--- PASSAGE ---\n"
                f"chunk_id: {c['id']}\n"
                f"page_number: {c['page_number']}\n"
                f"original_section: {orig_sec}\n"
                f"normalized_section: {norm_sec}\n"
                f"content:\n{c['content']}\n"
            )
        paper_title = getattr(paper, "title", "") or ""
        return (
            f"Paper Title: {paper_title}\n"
            f"Batch: {batch_idx + 1} of {total_batches}\n\n"
            f"Passages:\n" + "\n".join(passages)
        )

    @staticmethod
    def _merge_batch_extractions(batch_outputs: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Consolidate multi-batch raw JSON field extractions before validation."""
        consolidated: Dict[str, Any] = {}
        status_rank = {"not_found": 0, "uncertain": 1, "found": 2}

        for field_name in EXTRACTION_FIELD_NAMES:
            best_status = "not_found"
            summary_parts: List[str] = []
            seen_summaries = set()
            merged_items: List[str] = []
            seen_items = set()
            merged_evidence: List[Dict[str, Any]] = []

            for out in batch_outputs:
                f_data = out.get(field_name)
                if not isinstance(f_data, dict):
                    continue
                st = str(f_data.get("status") or "not_found").strip().lower()
                if st not in status_rank:
                    st = "uncertain"

                if st == "not_found":
                    continue

                if status_rank[st] > status_rank[best_status]:
                    best_status = st

                txt = f_data.get("text")
                if isinstance(txt, str) and txt.strip():
                    clean_t = txt.strip()
                    if clean_t.lower() not in seen_summaries:
                        seen_summaries.add(clean_t.lower())
                        summary_parts.append(clean_t)

                for item in f_data.get("items") or []:
                    if isinstance(item, str) and item.strip():
                        clean_i = item.strip()
                        if clean_i.lower() not in seen_items:
                            seen_items.add(clean_i.lower())
                            merged_items.append(clean_i)

                for ev in f_data.get("evidence") or []:
                    if isinstance(ev, dict):
                        merged_evidence.append(ev)

            if best_status == "not_found":
                consolidated[field_name] = {"status": "not_found", "text": None, "items": [], "evidence": []}
            else:
                consolidated[field_name] = {
                    "status": best_status,
                    "text": " ".join(summary_parts) if summary_parts else None,
                    "items": merged_items,
                    "evidence": merged_evidence,
                }

        return consolidated

    async def _call_batch_with_retry(
        self,
        paper: Any,
        batch: List[Dict[str, Any]],
        batch_idx: int,
        total_batches: int,
        provider_override: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], str, str]:
        user_prompt = self._format_batch_prompt(paper, batch, batch_idx, total_batches)
        last_error: Optional[Exception] = None
        paper_id = getattr(paper, "id", "unknown")

        for attempt in range(self.max_retries + 1):
            try:
                raw_json, provider_used, model_used = await llm_service.generate_structured_json(
                    system_prompt=EXTRACTION_SYSTEM_PROMPT,
                    user_prompt=user_prompt,
                    provider_override=provider_override,
                )
                if not any(isinstance(raw_json.get(k), dict) for k in EXTRACTION_FIELD_NAMES):
                    raise LLMProviderError(
                        "Malformed structured JSON: missing expected 9-field top-level keys.",
                        retryable=True,
                    )
                return raw_json, provider_used, model_used
            except LLMProviderError as exc:
                last_error = exc
                logger.warning(
                    "Extraction batch %d/%d attempt %d failed for paper %s: %s",
                    batch_idx + 1,
                    total_batches,
                    attempt + 1,
                    paper_id,
                    exc,
                )
                if not getattr(exc, "retryable", True):
                    raise
                if attempt < self.max_retries:
                    await asyncio.sleep(0.25 * (attempt + 1))

        raise LLMProviderError(str(last_error or "Extraction provider failed"))

    def create_processing_record(
        self,
        db: Session,
        paper: Paper,
        force_reextract: bool = False,
        provider_override: Optional[str] = None,
    ) -> PaperAnalysis:
        """
        Validate eligibility, prevent duplicate active processing runs, and persist a new PROCESSING
        PaperAnalysis row without overwriting any prior completed analysis.
        """
        existing_processing = (
            db.query(PaperAnalysis)
            .filter(
                PaperAnalysis.paper_id == paper.id,
                PaperAnalysis.status == "PROCESSING",
            )
            .first()
        )
        if existing_processing:
            # Recover stale orphaned PROCESSING runs (> 15 mins old) so papers never deadlock permanently
            updated_ts = existing_processing.updated_at or existing_processing.created_at
            if updated_ts is not None:
                if updated_ts.tzinfo is None:
                    updated_ts = updated_ts.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) - updated_ts > timedelta(minutes=15):
                    existing_processing.status = "FAILED"
                    existing_processing.error_message = "Previous extraction timed out before completion."
                    db.commit()
                else:
                    raise ExtractionConflictError("Structured extraction is already in progress for this paper.")
            else:
                raise ExtractionConflictError("Structured extraction is already in progress for this paper.")

        latest_version_row = (
            db.query(PaperAnalysis)
            .filter(PaperAnalysis.paper_id == paper.id)
            .order_by(PaperAnalysis.version_number.desc())
            .first()
        )

        # Avoid unnecessary duplicate extraction of unchanged paper unless re-extraction requested
        if (
            not force_reextract
            and latest_version_row
            and latest_version_row.is_active
            and latest_version_row.status == "COMPLETED"
            and latest_version_row.extraction_version == EXTRACTION_VERSION
        ):
            return latest_version_row

        next_version = (latest_version_row.version_number + 1) if latest_version_row else 1
        target_provider = provider_override or llm_service.provider

        analysis = PaperAnalysis(
            paper_id=paper.id,
            project_id=paper.project_id,
            status="PROCESSING",
            extraction_version=EXTRACTION_VERSION,
            version_number=next_version,
            is_active=False,
            provider_used=target_provider,
            model_used=llm_service.get_model_name(target_provider),
            extraction_data=None,
            error_message=None,
        )
        db.add(analysis)
        db.commit()
        db.refresh(analysis)
        return analysis

    @staticmethod
    def _refresh_db_connection(db: Session) -> None:
        """Ensure DB connection is alive after long async LLM work (recovers dropped Neon SSL sockets)."""
        try:
            db.execute(text("SELECT 1"))
        except OperationalError:
            try:
                db.rollback()
            except Exception:
                db.invalidate()
            db.expire_all()

    async def execute_extraction(
        self,
        db: Session,
        analysis_id: str,
        paper_id: str,
        provider_override: Optional[str] = None,
    ) -> PaperAnalysis:
        """
        Run structured extraction for `analysis_id` using the provided SQLAlchemy session.
        Updates the PaperAnalysis record atomically and preserves prior valid analyses on failure.
        """
        analysis = db.query(PaperAnalysis).filter(PaperAnalysis.id == analysis_id).first()
        paper = db.query(Paper).filter(Paper.id == paper_id).first()
        if not analysis or not paper:
            raise ValueError("Paper or PaperAnalysis record not found")

        paper_id_val = str(paper.id)
        paper_title_val = str(paper.title or "")
        analysis_created_at = analysis.created_at

        try:
            all_chunks, chunks_by_id = self._load_paper_chunks(db, paper)
            if not all_chunks:
                raise ValueError("Paper has no indexed text chunks available for structured extraction.")

            selected = self._select_candidate_chunks(db, paper, all_chunks, chunks_by_id)
            used_provider = (provider_override or llm_service.provider).strip().lower()
            used_model = llm_service.get_model_name(used_provider)

            # Use compact representative batches for local CPU Ollama so prompts finish before timeout
            if used_provider == "ollama":
                rep_chunks: List[Dict[str, Any]] = []
                sec_counts: Dict[str, int] = {}
                for c in selected:
                    sec = c["section_name"]
                    if sec_counts.get(sec, 0) < 1 or len(rep_chunks) < 4:
                        rep_chunks.append(c)
                        sec_counts[sec] = sec_counts.get(sec, 0) + 1
                    if len(rep_chunks) >= 4:
                        break
                batches = self._build_chunk_batches(rep_chunks or selected[:4], max_chunks=2, max_chars=5500)
            else:
                batches = self._build_chunk_batches(selected)

            # End open read transaction before long-running async LLM inference so Neon does not drop idle sockets
            try:
                db.commit()
            except Exception:
                db.rollback()

            paper_ref = SimpleNamespace(id=paper_id_val, title=paper_title_val)
            batch_outputs: List[Dict[str, Any]] = []
            had_batch_failures = False
            last_batch_error: Optional[str] = None
            consecutive_failures = 0

            for idx, batch in enumerate(batches):
                try:
                    out, used_provider, used_model = await self._call_batch_with_retry(
                        paper=paper_ref,
                        batch=batch,
                        batch_idx=idx,
                        total_batches=len(batches),
                        provider_override=provider_override,
                    )
                    batch_outputs.append(out)
                    consecutive_failures = 0
                except LLMProviderError as exc:
                    had_batch_failures = True
                    last_batch_error = str(exc)
                    consecutive_failures += 1
                    if not getattr(exc, "retryable", True) or consecutive_failures >= 2:
                        # Fail fast on non-retryable errors or repeated batch timeouts
                        raise

            if not batch_outputs:
                raise LLMProviderError(last_batch_error or "All extraction batches failed.")

            consolidated_raw = self._merge_batch_extractions(batch_outputs)
            validated: PaperExtractionData = evidence_validator.validate_extraction_payload(
                raw_payload=consolidated_raw,
                paper_id=paper_id_val,
                chunks_by_id=chunks_by_id,
                provider_used=used_provider,
                model_used=used_model,
                had_batch_failures=had_batch_failures,
            )

            now_utc = datetime.now(timezone.utc)
            validated.created_at = analysis_created_at or now_utc
            validated.updated_at = now_utc

            # Re-verify connection & re-fetch rows after async LLM inference (retry once if SSL dropped)
            for persist_attempt in range(2):
                try:
                    self._refresh_db_connection(db)
                    analysis = db.query(PaperAnalysis).filter(PaperAnalysis.id == analysis_id).first()
                    paper = db.query(Paper).filter(Paper.id == paper_id_val).first()
                    if not analysis or not paper:
                        raise ValueError("Paper or PaperAnalysis record disappeared before save")

                    # Deactivate previous active versions ONLY after replacement validation succeeds
                    db.query(PaperAnalysis).filter(
                        PaperAnalysis.paper_id == paper_id_val,
                        PaperAnalysis.id != analysis.id,
                        PaperAnalysis.is_active == True,
                    ).update({"is_active": False})

                    analysis.status = validated.extraction_status
                    analysis.provider_used = used_provider
                    analysis.model_used = used_model
                    analysis.extraction_data = validated.model_dump(mode="json")
                    analysis.error_message = (
                        f"Partial failure on subset of batches: {last_batch_error}"
                        if had_batch_failures and last_batch_error
                        else None
                    )
                    analysis.is_active = True
                    analysis.updated_at = now_utc

                    # Synchronize summary fields cleanly to Paper.extracted_findings for backward compat
                    paper.extracted_findings = self._to_legacy_summary(validated)
                    db.commit()
                    db.refresh(analysis)
                    return analysis
                except OperationalError:
                    db.rollback()
                    db.expire_all()
                    if persist_attempt == 1:
                        raise

        except Exception as exc:
            try:
                db.rollback()
            except Exception:
                db.invalidate()
            safe_msg = str(exc)[:400]
            # Re-fetch analysis safely after rollback / reconnect
            try:
                self._refresh_db_connection(db)
                analysis = db.query(PaperAnalysis).filter(PaperAnalysis.id == analysis_id).first()
                if analysis:
                    analysis.status = "FAILED"
                    analysis.is_active = False
                    analysis.error_message = safe_msg
                    analysis.updated_at = datetime.now(timezone.utc)
                    db.commit()
                    db.refresh(analysis)
            except Exception as persist_err:
                logger.error("Failed persisting FAILED status for paper %s: %s", paper_id_val, persist_err)
            logger.error("Structured extraction failed for paper %s: %s", paper_id_val, safe_msg)
            return analysis

    async def run_extraction_background(
        self,
        analysis_id: str,
        paper_id: str,
        provider_override: Optional[str] = None,
    ) -> None:
        """
        Background-safe runner creating and closing an independent SQLAlchemy session.
        """
        db = db_session_module.SessionLocal()
        try:
            await self.execute_extraction(
                db=db,
                analysis_id=analysis_id,
                paper_id=paper_id,
                provider_override=provider_override,
            )
        finally:
            try:
                db.close()
            except Exception:
                try:
                    db.invalidate()
                except Exception:
                    pass

    def get_latest_analysis_response(self, db: Session, paper: Paper) -> PaperAnalysisResponse:
        """
        Return the active completed/partial analysis, or the latest in-progress/failed record,
        or a clean NOT_STARTED response if extraction has never run.
        """
        # Prefer active/latest completed or in-progress run
        processing = (
            db.query(PaperAnalysis)
            .filter(PaperAnalysis.paper_id == paper.id, PaperAnalysis.status == "PROCESSING")
            .order_by(PaperAnalysis.version_number.desc())
            .first()
        )
        active = (
            db.query(PaperAnalysis)
            .filter(PaperAnalysis.paper_id == paper.id, PaperAnalysis.is_active == True)
            .order_by(PaperAnalysis.version_number.desc())
            .first()
        )
        latest = (
            db.query(PaperAnalysis)
            .filter(PaperAnalysis.paper_id == paper.id)
            .order_by(PaperAnalysis.version_number.desc())
            .first()
        )

        chosen = processing or active or latest
        if not chosen:
            return PaperAnalysisResponse(
                id=None,
                paper_id=paper.id,
                project_id=paper.project_id,
                status="NOT_STARTED",
                extraction_version=EXTRACTION_VERSION,
                extraction_data=None,
                error_message=None,
            )

        parsed_data: Optional[PaperExtractionData] = None
        if chosen.extraction_data:
            parsed_data = PaperExtractionData.model_validate(chosen.extraction_data)

        # Surface error note if most recent attempt failed while keeping prior active extraction intact
        err_msg = chosen.error_message
        if latest and latest.id != chosen.id and latest.status == "FAILED" and latest.error_message:
            err_msg = f"Latest re-extraction failed ({latest.error_message}); showing previous verified analysis."

        return PaperAnalysisResponse(
            id=chosen.id,
            paper_id=chosen.paper_id,
            project_id=chosen.project_id,
            status=chosen.status,
            extraction_version=chosen.extraction_version,
            provider_used=chosen.provider_used,
            model_used=chosen.model_used,
            extraction_data=parsed_data,
            error_message=err_msg,
            created_at=chosen.created_at,
            updated_at=chosen.updated_at,
        )

    @staticmethod
    def _to_legacy_summary(data: PaperExtractionData) -> Dict[str, Any]:
        def fmt(f) -> str:
            if f.status == "not_found":
                return "Not reported"
            val = f.text or ", ".join(f.items) or "Uncertain"
            return val[:500]

        return {
            "objective": fmt(data.objective),
            "methodology": fmt(data.methodology),
            "dataset": fmt(data.datasets),
            "evaluation_metrics": fmt(data.evaluation_metrics),
            "results": fmt(data.results),
            "limitations": fmt(data.limitations),
            "future_work": fmt(data.future_work),
        }


extraction_service = ResearchExtractionService()

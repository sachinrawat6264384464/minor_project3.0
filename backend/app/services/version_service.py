"""
Layer 8 Version Lifecycle, Incremental Indexing & Effective-Date Resolution Service.

Handles:
1. Initial v1 registration for newly uploaded papers.
2. Duplicate file-hash and document-identity detection without merging unrelated papers.
3. Staged (STAGING -> INDEXED | FAILED) ingestion of subsequent document versions:
   - Never overwrites or deletes historical version chunks.
   - Reuses embeddings from identical unchanged chunks only when embedding_model & vector dims match.
   - Embeds only new or modified chunks.
   - Preserves the previous active working version if ingestion fails.
4. Transaction-safe version activation and effective-date / authority / ambiguity resolution.
"""
from __future__ import annotations

import hashlib
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.chunk import DocumentChunk
from app.models.paper import Paper, PaperSection
from app.models.version import PaperVersion, VersionChange
from app.rag.embeddings import embedding_service
from app.rag.section_detector import section_detector
from app.rag.version_comparison import version_comparison_service


_PUBLICATION_AUTHORITY_RANK = {
    "Preprint": 1,
    "Original": 1,
    "Revised Preprint": 2,
    "Accepted Manuscript": 3,
    "Updated Document": 3,
    "Published Version": 4,
    "Correction": 5,
    "Retraction": 6,
}

UPLOAD_STORAGE_DIR = Path("storage/uploads")


def compute_content_hash(text: str) -> str:
    norm = re.sub(r"\s+", " ", (text or "")).strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def compute_file_hash(file_bytes: bytes) -> str:
    return hashlib.sha256(file_bytes).hexdigest()


def _parse_dt(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


class VersionService:
    """Manages versioned document ingestion, incremental indexing, and resolution."""

    def ensure_initial_version_for_paper(
        self,
        db: Session,
        paper: Paper,
        file_hash: Optional[str] = None,
        version_type: str = "Original",
        publication_status: str = "Published Version",
        effective_from: Optional[datetime] = None,
        effective_to: Optional[datetime] = None,
    ) -> PaperVersion:
        """Return existing active/first version for a paper, or create v1 idempotently."""
        existing = (
            db.query(PaperVersion)
            .filter(PaperVersion.paper_id == paper.id)
            .order_by(PaperVersion.version_number.asc())
            .first()
        )
        if existing:
            if not paper.current_version_id:
                paper.current_version_id = existing.id
            db.query(DocumentChunk).filter(
                DocumentChunk.paper_id == paper.id,
                DocumentChunk.version_id.is_(None),
            ).update({"version_id": existing.id, "is_active": True}, synchronize_session=False)
            db.flush()
            return existing

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        eff_from = _parse_dt(effective_from) or _parse_dt(paper.created_at) or now
        ver = PaperVersion(
            id=str(uuid.uuid4()),
            paper_id=paper.id,
            project_id=paper.project_id,
            version_number=1,
            version_label="v1",
            version_type=version_type,
            publication_status=publication_status,
            uploaded_at=_parse_dt(paper.created_at) or now,
            published_at=eff_from,
            effective_from=eff_from,
            effective_to=_parse_dt(effective_to),
            is_latest=True,
            is_active=True,
            status="INDEXED" if paper.ingestion_status == "INDEXED" else "STAGING",
            file_hash=file_hash or paper.file_hash,
            local_file_path=paper.local_file_path,
            embedding_model=settings.EMBEDDING_MODEL_NAME,
            chunks_count=0,
            reused_chunks_count=0,
            page_count=0,
        )
        db.add(ver)
        db.flush()
        paper.current_version_id = ver.id
        db.query(DocumentChunk).filter(
            DocumentChunk.paper_id == paper.id,
            DocumentChunk.version_id.is_(None),
        ).update({"version_id": ver.id, "is_active": True}, synchronize_session=False)
        db.flush()
        return ver

    def identify_target_paper(
        self,
        db: Session,
        project_id: str,
        file_hash: str,
        target_paper_id: Optional[str] = None,
        doi: Optional[str] = None,
    ) -> Tuple[Optional[Paper], bool, Optional[PaperVersion]]:
        """
        Safely determine whether an upload belongs to an existing paper and whether
        it is a duplicate of an already-indexed version.
        Returns (target_paper, is_duplicate, existing_duplicate_version).
        """
        if target_paper_id:
            paper = (
                db.query(Paper)
                .filter(Paper.id == target_paper_id, Paper.project_id == project_id)
                .first()
            )
            if paper:
                dup_ver = (
                    db.query(PaperVersion)
                    .filter(
                        PaperVersion.paper_id == paper.id,
                        PaperVersion.file_hash == file_hash,
                        PaperVersion.status == "INDEXED",
                    )
                    .first()
                )
                return paper, dup_ver is not None, dup_ver
            return None, False, None

        # Check exact file hash inside the project
        dup_ver = (
            db.query(PaperVersion)
            .filter(
                PaperVersion.project_id == project_id,
                PaperVersion.file_hash == file_hash,
                PaperVersion.status == "INDEXED",
            )
            .first()
        )
        if dup_ver:
            paper = db.query(Paper).filter(Paper.id == dup_ver.paper_id).first()
            return paper, True, dup_ver

        # Exact DOI identity matching only (never merge merely because titles look similar)
        if doi:
            clean_doi = doi.strip().lower()
            paper = (
                db.query(Paper)
                .filter(Paper.project_id == project_id, Paper.doi.ilike(clean_doi))
                .first()
            )
            if paper:
                return paper, False, None

        return None, False, None

    async def ingest_new_version(
        self,
        db: Session,
        paper: Paper,
        file_bytes: bytes,
        filename: str,
        file_type: str = "pdf",
        version_label: Optional[str] = None,
        version_type: str = "Revised Preprint",
        publication_status: str = "Updated Document",
        effective_from: Optional[datetime] = None,
        effective_to: Optional[datetime] = None,
        published_at: Optional[datetime] = None,
        source_file_id: Optional[str] = None,
        make_active: bool = True,
    ) -> Dict[str, Any]:
        """
        Stage, extract, incrementally embed, compare, and atomically activate a new
        PaperVersion without modifying or deleting any previous version's chunks.
        If ingestion fails at any step, marks ONLY the staged version FAILED and
        keeps the previously active working version intact.
        """
        from app.services.pdf_ingestion import pdf_ingestion_service

        file_hash = compute_file_hash(file_bytes)

        # Ensure paper has v1 record before adding v2+
        prev_v1 = self.ensure_initial_version_for_paper(db, paper)
        db.commit()

        # Duplicate upload check within this paper
        dup = (
            db.query(PaperVersion)
            .filter(
                PaperVersion.paper_id == paper.id,
                PaperVersion.file_hash == file_hash,
                PaperVersion.status == "INDEXED",
            )
            .first()
        )
        if dup:
            return {
                "status": "duplicate",
                "duplicate_detected": True,
                "message": (
                    f"Identical file content already exists as {dup.version_label} "
                    f"(v{dup.version_number}). No duplicate version created."
                ),
                "paper_id": paper.id,
                "version": dup,
                "changes_detected": 0,
            }

        prev_active = self.get_default_active_version(db, paper)
        latest_num_row = (
            db.query(PaperVersion.version_number)
            .filter(PaperVersion.paper_id == paper.id)
            .order_by(PaperVersion.version_number.desc())
            .first()
        )
        next_num = int(latest_num_row[0]) + 1 if latest_num_row else 1
        label = (version_label or f"v{next_num}").strip()

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        eff_from = _parse_dt(effective_from) or now
        eff_to = _parse_dt(effective_to)
        pub_dt = _parse_dt(published_at) or eff_from

        # Store version file on disk without overwriting v1's file
        UPLOAD_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = os.path.basename(filename or f"version_{next_num}.{file_type}")
        stored_path = str(UPLOAD_STORAGE_DIR / f"{paper.id}_v{next_num}_{safe_name}")
        with open(stored_path, "wb") as f:
            f.write(file_bytes)

        # Create STAGING record cleanly in its own committed state so failed steps cannot pollute prior versions
        staged_ver = PaperVersion(
            id=str(uuid.uuid4()),
            paper_id=paper.id,
            project_id=paper.project_id,
            version_number=next_num,
            version_label=label,
            version_type=version_type,
            publication_status=publication_status,
            uploaded_at=now,
            published_at=pub_dt,
            effective_from=eff_from,
            effective_to=eff_to,
            is_latest=False,
            is_active=False,
            status="STAGING",
            file_hash=file_hash,
            local_file_path=stored_path,
            source_file_id=source_file_id,
            embedding_model=settings.EMBEDDING_MODEL_NAME,
            chunks_count=0,
            reused_chunks_count=0,
            page_count=0,
        )
        db.add(staged_ver)
        db.commit()
        db.refresh(staged_ver)

        try:
            # Step 3: Parse text & sections using existing pipeline
            ftype = (file_type or "pdf").lower().lstrip(".")
            if ftype == "docx":
                parsed = pdf_ingestion_service.parse_docx_bytes(file_bytes)
            else:
                parsed = section_detector.parse_pdf(file_bytes)

            pages_data = parsed.get("pages", [])
            if not pages_data or not any((p.get("text") or "").strip() for p in pages_data):
                raise ValueError("Uploaded version document contains no extractable text.")

            chunks_data = pdf_ingestion_service.chunk_paper_pages(
                paper_id=paper.id,
                project_id=paper.project_id,
                pages_data=pages_data,
            )
            if not chunks_data:
                raise ValueError("No indexable text chunks could be generated from uploaded version.")

            # Step 4 & 5: Incremental embedding reuse lookup across prior INDEXED chunks of this paper
            prior_chunks = (
                db.query(DocumentChunk)
                .filter(
                    DocumentChunk.paper_id == paper.id,
                    DocumentChunk.version_id != staged_ver.id,
                    DocumentChunk.embedding_model == settings.EMBEDDING_MODEL_NAME,
                )
                .all()
            )
            reusable_embeddings: Dict[str, List[float]] = {}
            for pc in prior_chunks:
                chash = pc.content_hash or compute_content_hash(pc.content or "")
                emb = pc.embedding
                if (
                    chash
                    and isinstance(emb, list)
                    and len(emb) == embedding_service._dimension
                    and chash not in reusable_embeddings
                ):
                    reusable_embeddings[chash] = emb

            # Prepare hashes & collect ONLY new/modified chunks needing embedding computation
            chunk_hashes: List[str] = []
            texts_to_embed: List[str] = []
            embed_target_indices: List[int] = []
            reused_count = 0

            for idx, c_info in enumerate(chunks_data):
                chash = compute_content_hash(c_info["content"])
                chunk_hashes.append(chash)
                if chash in reusable_embeddings:
                    reused_count += 1
                else:
                    texts_to_embed.append(c_info["content"])
                    embed_target_indices.append(idx)

            computed_embeddings: Dict[int, List[float]] = {}
            if texts_to_embed:
                new_vecs = embedding_service.embed_documents(texts_to_embed)
                for pos, orig_idx in enumerate(embed_target_indices):
                    computed_embeddings[orig_idx] = new_vecs[pos] if pos < len(new_vecs) else []

            # Insert new version chunks cleanly (do NOT delete old version chunks!)
            max_page = max((int(c.get("page_number") or 1) for c in chunks_data), default=len(pages_data))
            for idx, c_info in enumerate(chunks_data):
                chash = chunk_hashes[idx]
                emb = reusable_embeddings.get(chash) or computed_embeddings.get(idx) or []
                chunk_meta = dict(c_info.get("chunk_metadata") or {})
                chunk_meta.update({
                    "version_id": staged_ver.id,
                    "version_number": next_num,
                    "version_label": label,
                    "publication_status": publication_status,
                })
                if paper.doi:
                    chunk_meta["doi"] = paper.doi

                chunk_obj = DocumentChunk(
                    paper_id=paper.id,
                    project_id=paper.project_id,
                    version_id=staged_ver.id,
                    chunk_index=c_info["chunk_index"],
                    content=c_info["content"],
                    content_hash=chash,
                    embedding_model=settings.EMBEDDING_MODEL_NAME,
                    is_active=True,
                    section_name=c_info["section_name"],
                    page_number=c_info["page_number"],
                    embedding=emb,
                    chunk_metadata=chunk_meta,
                )
                if hasattr(chunk_obj, "embedding_vec") and emb:
                    chunk_obj.embedding_vec = emb
                db.add(chunk_obj)

            # Flush new chunks so comparison can inspect their IDs & content
            db.flush()

            # Step 7 & 8: Transaction-safe activation
            staged_ver.status = "INDEXED"
            staged_ver.chunks_count = len(chunks_data)
            staged_ver.reused_chunks_count = reused_count
            staged_ver.page_count = max_page

            # Always update is_latest flag cleanly
            db.query(PaperVersion).filter(
                PaperVersion.paper_id == paper.id,
                PaperVersion.id != staged_ver.id,
            ).update({"is_latest": False}, synchronize_session=False)
            staged_ver.is_latest = True

            if make_active:
                db.query(PaperVersion).filter(
                    PaperVersion.paper_id == paper.id,
                    PaperVersion.id != staged_ver.id,
                ).update({"is_active": False}, synchronize_session=False)
                staged_ver.is_active = True
                paper.current_version_id = staged_ver.id
                paper.ingestion_status = "INDEXED"
                # Close open-ended predecessor effective_to safely if caller didn't set a future date
                if prev_active and prev_active.id != staged_ver.id and prev_active.effective_to is None and eff_from:
                    prev_eff = _parse_dt(prev_active.effective_from)
                    if prev_eff and eff_from > prev_eff:
                        prev_active.effective_to = eff_from

            db.commit()
            db.refresh(staged_ver)

            # Step 6: Compare new version against predecessor & persist VersionChange rows
            changes_detected = 0
            compare_base = prev_active or prev_v1
            if compare_base and compare_base.id != staged_ver.id:
                comp = version_comparison_service.compare_versions(
                    db=db,
                    paper=paper,
                    old_version=compare_base,
                    new_version=staged_ver,
                    persist=True,
                )
                changes_detected = len(comp.get("changes", []))

            return {
                "status": "success",
                "duplicate_detected": False,
                "message": (
                    f"Indexed {label} (v{next_num}) with {len(chunks_data)} chunks "
                    f"({reused_count} unchanged embeddings reused)."
                ),
                "paper_id": paper.id,
                "version": staged_ver,
                "changes_detected": changes_detected,
            }

        except Exception as exc:
            import logging
            logging.getLogger("researchlens.versions").exception("Version ingestion failed for paper %s: %s", paper.id, exc)
            db.rollback()
            # Ensure staged version is marked FAILED without disturbing previous active version!
            failed_ver = db.query(PaperVersion).filter(PaperVersion.id == staged_ver.id).first()
            if failed_ver:
                db.query(DocumentChunk).filter(DocumentChunk.version_id == staged_ver.id).delete(
                    synchronize_session=False
                )
                failed_ver.status = "FAILED"
                failed_ver.is_active = False
                failed_ver.is_latest = False
                failed_ver.error_message = str(exc)[:400]
                db.commit()
                db.refresh(failed_ver)
            raise

    def get_default_active_version(self, db: Session, paper: Paper) -> Optional[PaperVersion]:
        if paper.current_version_id:
            v = (
                db.query(PaperVersion)
                .filter(
                    PaperVersion.id == paper.current_version_id,
                    PaperVersion.status == "INDEXED",
                )
                .first()
            )
            if v:
                return v
        v = (
            db.query(PaperVersion)
            .filter(
                PaperVersion.paper_id == paper.id,
                PaperVersion.status == "INDEXED",
                PaperVersion.is_active == True,
            )
            .order_by(PaperVersion.version_number.desc())
            .first()
        )
        if v:
            return v
        return (
            db.query(PaperVersion)
            .filter(PaperVersion.paper_id == paper.id, PaperVersion.status == "INDEXED")
            .order_by(PaperVersion.version_number.desc())
            .first()
        )

    def resolve_applicable_version(
        self,
        db: Session,
        paper: Paper,
        mode: str = "CURRENT_VERSION",
        explicit_version_num: Optional[int] = None,
        explicit_version_id: Optional[str] = None,
        as_of: Optional[datetime] = None,
        context_version_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Resolve which version(s) of `paper` apply under strict temporal & authority rules.
        Returns a structured dict containing resolved version, optional warning (retraction/correction),
        or `ambiguous=True` when multiple candidates match without a decisive selection.
        """
        versions = (
            db.query(PaperVersion)
            .filter(
                PaperVersion.paper_id == paper.id,
                PaperVersion.status == "INDEXED",
            )
            .order_by(PaperVersion.version_number.asc())
            .all()
        )
        if not versions:
            return {
                "paper_id": paper.id,
                "version": None,
                "versions": [],
                "ambiguous": False,
                "ambiguity_reason": None,
                "retracted_warning": None,
                "correction_notice": None,
                "candidate_versions": [],
            }

        def _notices(v: Optional[PaperVersion]) -> Tuple[Optional[str], Optional[str]]:
            if not v:
                return None, None
            ret_warn = None
            corr_note = None
            if v.publication_status == "Retraction" or v.version_type == "Retraction":
                ret_warn = (
                    f"NOTICE: {paper.title} ({v.version_label}) has publication status 'Retraction'. "
                    "Its findings should NOT be presented as currently valid scientific consensus."
                )
            elif any(x.publication_status == "Retraction" or x.version_type == "Retraction" for x in versions):
                ret_ver = next(x for x in versions if x.publication_status == "Retraction" or x.version_type == "Retraction")
                ret_warn = (
                    f"NOTICE: {paper.title} has a Retraction recorded in {ret_ver.version_label}. "
                    f"Interpreting {v.version_label} in light of that retraction."
                )
            if v.publication_status == "Correction" or v.version_type == "Correction":
                corr_note = (
                    f"{paper.title} ({v.version_label}) is an official Correction updating earlier versions."
                )
            return ret_warn, corr_note

        # 1. Explicit version ID or explicit version number
        if explicit_version_id:
            match = next((v for v in versions if v.id == explicit_version_id), None)
            if match:
                rw, cn = _notices(match)
                return {
                    "paper_id": paper.id,
                    "version": match,
                    "versions": [match],
                    "ambiguous": False,
                    "ambiguity_reason": None,
                    "retracted_warning": rw,
                    "correction_notice": cn,
                    "candidate_versions": versions,
                }

        if explicit_version_num is not None:
            match = next((v for v in versions if v.version_number == explicit_version_num), None)
            if match:
                rw, cn = _notices(match)
                return {
                    "paper_id": paper.id,
                    "version": match,
                    "versions": [match],
                    "ambiguous": False,
                    "ambiguity_reason": None,
                    "retracted_warning": rw,
                    "correction_notice": cn,
                    "candidate_versions": versions,
                }
            return {
                "paper_id": paper.id,
                "version": None,
                "versions": [],
                "ambiguous": True,
                "ambiguity_reason": f"Requested version v{explicit_version_num} not found for '{paper.title}'. Available: {', '.join(v.version_label for v in versions)}.",
                "retracted_warning": None,
                "correction_notice": None,
                "candidate_versions": versions,
            }

        # 2. DATE_BASED_VERSION using effective_from / effective_to
        if mode == "DATE_BASED_VERSION" and as_of is not None:
            target_dt = _parse_dt(as_of)
            matches: List[PaperVersion] = []
            for v in versions:
                ef = _parse_dt(v.effective_from) or _parse_dt(v.published_at) or _parse_dt(v.uploaded_at)
                et = _parse_dt(v.effective_to)
                if ef and target_dt < ef:
                    continue
                if et and target_dt >= et:
                    continue
                matches.append(v)

            if len(matches) == 1:
                chosen = matches[0]
                rw, cn = _notices(chosen)
                return {
                    "paper_id": paper.id,
                    "version": chosen,
                    "versions": [chosen],
                    "ambiguous": False,
                    "ambiguity_reason": None,
                    "retracted_warning": rw,
                    "correction_notice": cn,
                    "candidate_versions": versions,
                }
            if len(matches) > 1:
                # Overlapping effective ranges: resolve only if one clearly has strictly higher authority; else report ambiguity!
                ranked = sorted(
                    matches,
                    key=lambda x: _PUBLICATION_AUTHORITY_RANK.get(x.publication_status or x.version_type, 1),
                    reverse=True,
                )
                top_rank = _PUBLICATION_AUTHORITY_RANK.get(ranked[0].publication_status or ranked[0].version_type, 1)
                second_rank = _PUBLICATION_AUTHORITY_RANK.get(ranked[1].publication_status or ranked[1].version_type, 1)
                if top_rank > second_rank:
                    chosen = ranked[0]
                    rw, cn = _notices(chosen)
                    return {
                        "paper_id": paper.id,
                        "version": chosen,
                        "versions": [chosen],
                        "ambiguous": False,
                        "ambiguity_reason": None,
                        "retracted_warning": rw,
                        "correction_notice": cn,
                        "candidate_versions": matches,
                    }
                return {
                    "paper_id": paper.id,
                    "version": None,
                    "versions": matches,
                    "ambiguous": True,
                    "ambiguity_reason": (
                        f"Multiple versions of '{paper.title}' have overlapping effective dates as of "
                        f"{target_dt.strftime('%Y-%m-%d')}: "
                        + ", ".join(f"{m.version_label} ({m.publication_status})" for m in matches)
                        + ". Please specify which version to use."
                    ),
                    "retracted_warning": None,
                    "correction_notice": None,
                    "candidate_versions": matches,
                }
            # No version strictly inside window -> report out-of-range cleanly
            return {
                "paper_id": paper.id,
                "version": None,
                "versions": [],
                "ambiguous": True,
                "ambiguity_reason": (
                    f"No version of '{paper.title}' was effective on {target_dt.strftime('%Y-%m-%d')}. "
                    f"Earliest version starts on "
                    f"{(_parse_dt(versions[0].effective_from) or _parse_dt(versions[0].uploaded_at)).strftime('%Y-%m-%d')}."
                ),
                "retracted_warning": None,
                "correction_notice": None,
                "candidate_versions": versions,
            }

        # 3. HISTORICAL_VERSION ("old version", "before the correction", "original paper")
        if mode == "HISTORICAL_VERSION":
            active = self.get_default_active_version(db, paper)
            historical = [v for v in versions if not active or v.id != active.id]
            if not historical:
                chosen = versions[0]
                rw, cn = _notices(chosen)
                return {
                    "paper_id": paper.id,
                    "version": chosen,
                    "versions": [chosen],
                    "ambiguous": False,
                    "ambiguity_reason": None,
                    "retracted_warning": rw,
                    "correction_notice": cn,
                    "candidate_versions": versions,
                }
            if len(historical) == 1:
                chosen = historical[0]
                rw, cn = _notices(chosen)
                return {
                    "paper_id": paper.id,
                    "version": chosen,
                    "versions": [chosen],
                    "ambiguous": False,
                    "ambiguity_reason": None,
                    "retracted_warning": rw,
                    "correction_notice": cn,
                    "candidate_versions": versions,
                }
            # Multiple historical versions exist: check conversation context pin first
            if context_version_id:
                ctx_match = next((v for v in historical if v.id == context_version_id), None)
                if ctx_match:
                    rw, cn = _notices(ctx_match)
                    return {
                        "paper_id": paper.id,
                        "version": ctx_match,
                        "versions": [ctx_match],
                        "ambiguous": False,
                        "ambiguity_reason": None,
                        "retracted_warning": rw,
                        "correction_notice": cn,
                        "candidate_versions": versions,
                    }
            return {
                "paper_id": paper.id,
                "version": None,
                "versions": historical,
                "ambiguous": True,
                "ambiguity_reason": (
                    f"Multiple older versions exist for '{paper.title}': "
                    + ", ".join(f"{h.version_label} ({h.publication_status})" for h in historical)
                    + ". Which version would you like to inspect?"
                ),
                "retracted_warning": None,
                "correction_notice": None,
                "candidate_versions": versions,
            }

        # 4. LATEST_UPLOADED_VERSION (most recently uploaded even if not active/effective)
        if mode == "LATEST_UPLOADED_VERSION":
            chosen = max(versions, key=lambda v: (v.version_number, _parse_dt(v.uploaded_at) or datetime.min))
            rw, cn = _notices(chosen)
            return {
                "paper_id": paper.id,
                "version": chosen,
                "versions": [chosen],
                "ambiguous": False,
                "ambiguity_reason": None,
                "retracted_warning": rw,
                "correction_notice": cn,
                "candidate_versions": versions,
            }

        # 5. COMPARE_VERSIONS / VERSION_CHANGE_SUMMARY -> pair previous active & latest (or v1 & v2)
        if mode in ("COMPARE_VERSIONS", "VERSION_CHANGE_SUMMARY"):
            if len(versions) >= 2:
                pair = versions[-2:]
                rw = next((_notices(v)[0] for v in pair if _notices(v)[0]), None)
                return {
                    "paper_id": paper.id,
                    "version": pair[-1],
                    "versions": pair,
                    "ambiguous": False,
                    "ambiguity_reason": None,
                    "retracted_warning": rw,
                    "correction_notice": None,
                    "candidate_versions": versions,
                }

        # 6. GENERAL_QUERY or CURRENT_VERSION
        # Note: if user explicitly pinned a sticky version in conversation for follow-up GENERAL_QUERY, use it!
        if mode == "GENERAL_QUERY" and context_version_id:
            ctx_match = next((v for v in versions if v.id == context_version_id), None)
            if ctx_match:
                rw, cn = _notices(ctx_match)
                return {
                    "paper_id": paper.id,
                    "version": ctx_match,
                    "versions": [ctx_match],
                    "ambiguous": False,
                    "ambiguity_reason": None,
                    "retracted_warning": rw,
                    "correction_notice": cn,
                    "candidate_versions": versions,
                }

        chosen = self.get_default_active_version(db, paper)
        rw, cn = _notices(chosen)
        return {
            "paper_id": paper.id,
            "version": chosen,
            "versions": [chosen] if chosen else [],
            "ambiguous": False,
            "ambiguity_reason": None,
            "retracted_warning": rw,
            "correction_notice": cn,
            "candidate_versions": versions,
        }


version_service = VersionService()

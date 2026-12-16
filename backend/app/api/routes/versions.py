"""
Layer 8 API Endpoints: Version-Aware Document Management, Comparison & Temporal Resolution.

Provides authenticated, ownership-verified routes for:
- Listing paginated document versions
- Uploading a new document version (with staged failure safety & incremental embedding reuse)
- Getting version details
- Activating / selecting a version (default or conversation-scoped)
- Comparing two versions
- Viewing persisted version changes
- Resolving the applicable version at a given date/time
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from app.api.routes.auth import get_current_user, verify_project_ownership
from app.db.session import get_db
from app.models.chat import Conversation
from app.models.paper import Paper
from app.models.user import User
from app.models.version import PaperVersion, VersionChange
from app.rag.version_comparison import version_comparison_service
from app.schemas.version import (
    PaperVersionResponse,
    VersionApplicableResponse,
    VersionChangeItem,
    VersionChangesListResponse,
    VersionComparisonResponse,
    VersionListResponse,
    VersionSelectRequest,
    VersionUploadResponse,
)
from app.services.version_service import version_service


router = APIRouter()

MAX_VERSION_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB


def _get_owned_paper(db: Session, paper_id: str, current_user: User) -> Paper:
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    verify_project_ownership(db, paper.project_id, current_user)
    return paper


def _parse_optional_iso(dt_str: Optional[str]) -> Optional[datetime]:
    if not dt_str or not dt_str.strip():
        return None
    raw = dt_str.strip()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid ISO date format: '{dt_str}'")


@router.get("/{paper_id}/versions", response_model=VersionListResponse)
def list_paper_versions(
    paper_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    paper = _get_owned_paper(db, paper_id, current_user)
    # Ensure indexed legacy papers expose v1 cleanly
    has_any = db.query(PaperVersion.id).filter(PaperVersion.paper_id == paper.id).first()
    if not has_any and paper.ingestion_status == "INDEXED":
        version_service.ensure_initial_version_for_paper(db, paper)
        db.commit()

    q = db.query(PaperVersion).filter(PaperVersion.paper_id == paper.id)
    total = q.count()
    versions = (
        q.order_by(PaperVersion.version_number.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return VersionListResponse(
        paper_id=paper.id,
        paper_title=paper.title,
        current_version_id=paper.current_version_id,
        total=total,
        limit=limit,
        offset=offset,
        versions=[PaperVersionResponse.model_validate(v) for v in versions],
    )


@router.post("/{paper_id}/versions", response_model=VersionUploadResponse)
async def upload_new_paper_version(
    paper_id: str,
    file: UploadFile = File(...),
    version_label: Optional[str] = Form(None),
    version_type: str = Form("Revised Preprint"),
    publication_status: str = Form("Updated Document"),
    effective_from: Optional[str] = Form(None),
    effective_to: Optional[str] = Form(None),
    published_at: Optional[str] = Form(None),
    make_active: bool = Form(True),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    paper = _get_owned_paper(db, paper_id, current_user)

    filename = (file.filename or "document.pdf").strip()
    lower = filename.lower()
    if lower.endswith(".pdf"):
        file_type = "pdf"
    elif lower.endswith(".docx"):
        file_type = "docx"
    else:
        raise HTTPException(status_code=400, detail="Only PDF or DOCX files are supported for document versions.")

    file_bytes = await file.read()
    if not file_bytes or len(file_bytes) > MAX_VERSION_UPLOAD_BYTES:
        raise HTTPException(
            status_code=400,
            detail="Invalid file size. Document must be non-empty and under 25 MB.",
        )

    if file_type == "pdf" and not file_bytes.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Uploaded file does not have a valid PDF signature.")
    if file_type == "docx" and not file_bytes.startswith(b"PK\x03\x04"):
        raise HTTPException(status_code=400, detail="Uploaded file does not have a valid DOCX archive signature.")

    eff_from_dt = _parse_optional_iso(effective_from)
    eff_to_dt = _parse_optional_iso(effective_to)
    pub_dt = _parse_optional_iso(published_at)

    try:
        res = await version_service.ingest_new_version(
            db=db,
            paper=paper,
            file_bytes=file_bytes,
            filename=filename,
            file_type=file_type,
            version_label=version_label,
            version_type=version_type,
            publication_status=publication_status,
            effective_from=eff_from_dt,
            effective_to=eff_to_dt,
            published_at=pub_dt,
            make_active=make_active,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="New version indexing failed. Previous active version remains intact.",
        )

    ver_obj = res.get("version")
    return VersionUploadResponse(
        status=res["status"],
        duplicate_detected=bool(res.get("duplicate_detected")),
        message=res["message"],
        paper_id=paper.id,
        version=PaperVersionResponse.model_validate(ver_obj) if ver_obj else None,
        changes_detected=int(res.get("changes_detected", 0)),
    )


@router.get("/{paper_id}/versions/applicable", response_model=VersionApplicableResponse)
def get_applicable_version(
    paper_id: str,
    as_of: Optional[str] = Query(default=None),
    version_number: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    paper = _get_owned_paper(db, paper_id, current_user)
    target_dt = _parse_optional_iso(as_of)
    mode = "SPECIFIC_VERSION" if version_number is not None else ("DATE_BASED_VERSION" if target_dt else "CURRENT_VERSION")
    resolved = version_service.resolve_applicable_version(
        db=db,
        paper=paper,
        mode=mode,
        explicit_version_num=version_number,
        as_of=target_dt,
    )
    app_v = resolved.get("version")
    return VersionApplicableResponse(
        paper_id=paper.id,
        as_of=target_dt,
        ambiguous=bool(resolved.get("ambiguous")),
        ambiguity_reason=resolved.get("ambiguity_reason"),
        retracted_warning=resolved.get("retracted_warning"),
        applicable_version=PaperVersionResponse.model_validate(app_v) if app_v else None,
        candidate_versions=[PaperVersionResponse.model_validate(v) for v in (resolved.get("candidate_versions") or [])],
    )


@router.get("/{paper_id}/versions/compare", response_model=VersionComparisonResponse)
def compare_paper_versions(
    paper_id: str,
    old_version_id: Optional[str] = Query(default=None),
    new_version_id: Optional[str] = Query(default=None),
    old_version_number: Optional[int] = Query(default=None),
    new_version_number: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    paper = _get_owned_paper(db, paper_id, current_user)
    versions = (
        db.query(PaperVersion)
        .filter(PaperVersion.paper_id == paper.id, PaperVersion.status == "INDEXED")
        .order_by(PaperVersion.version_number.asc())
        .all()
    )
    if len(versions) < 2:
        raise HTTPException(
            status_code=400,
            detail="At least 2 indexed versions are required to compare changes.",
        )

    old_v = None
    new_v = None
    if old_version_id:
        old_v = next((v for v in versions if v.id == old_version_id), None)
    elif old_version_number is not None:
        old_v = next((v for v in versions if v.version_number == old_version_number), None)
    else:
        old_v = versions[-2]

    if new_version_id:
        new_v = next((v for v in versions if v.id == new_version_id), None)
    elif new_version_number is not None:
        new_v = next((v for v in versions if v.version_number == new_version_number), None)
    else:
        new_v = versions[-1]

    if not old_v or not new_v:
        raise HTTPException(status_code=404, detail="Requested comparison version(s) not found for this paper.")

    comp = version_comparison_service.compare_versions(
        db=db, paper=paper, old_version=old_v, new_version=new_v, persist=True
    )
    return VersionComparisonResponse(
        paper_id=paper.id,
        paper_title=paper.title,
        old_version=PaperVersionResponse.model_validate(old_v),
        new_version=PaperVersionResponse.model_validate(new_v),
        added_sections=comp["added_sections"],
        removed_sections=comp["removed_sections"],
        modified_sections=comp["modified_sections"],
        unchanged_sections=comp["unchanged_sections"],
        changed_numerical_values=comp["changed_numerical_values"],
        changed_methodology=comp["changed_methodology"],
        changed_datasets=comp["changed_datasets"],
        changed_conclusions=comp["changed_conclusions"],
        changed_references=comp["changed_references"],
        potential_contradictions=comp["potential_contradictions"],
        changes=[VersionChangeItem(**c) for c in comp["changes"]],
        summary_markdown=comp["summary_markdown"],
        boundary_only_differences_ignored=comp["boundary_only_differences_ignored"],
    )


@router.get("/{paper_id}/versions/{version_id}", response_model=PaperVersionResponse)
def get_version_details(
    paper_id: str,
    version_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    paper = _get_owned_paper(db, paper_id, current_user)
    ver = (
        db.query(PaperVersion)
        .filter(PaperVersion.paper_id == paper.id, PaperVersion.id == version_id)
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail="Document version not found")
    return PaperVersionResponse.model_validate(ver)


@router.post("/{paper_id}/versions/{version_id}/activate", response_model=PaperVersionResponse)
def activate_or_select_version(
    paper_id: str,
    version_id: str,
    payload: Optional[VersionSelectRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Set a specific INDEXED version as the default active version for this paper
    and/or pin it into a conversation's temporal version_context.
    """
    paper = _get_owned_paper(db, paper_id, current_user)
    ver = (
        db.query(PaperVersion)
        .filter(PaperVersion.paper_id == paper.id, PaperVersion.id == version_id)
        .first()
    )
    if not ver:
        raise HTTPException(status_code=404, detail="Document version not found")
    if ver.status != "INDEXED":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot activate version with status '{ver.status}'. Only INDEXED versions can be activated.",
        )

    make_default = payload.make_default if payload is not None else True
    if make_default:
        db.query(PaperVersion).filter(
            PaperVersion.paper_id == paper.id,
            PaperVersion.id != ver.id,
        ).update({"is_active": False}, synchronize_session=False)
        ver.is_active = True
        paper.current_version_id = ver.id

    if payload and payload.conversation_id:
        conv = (
            db.query(Conversation)
            .filter(
                Conversation.id == payload.conversation_id,
                Conversation.project_id == paper.project_id,
            )
            .first()
        )
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")
        conv.version_context = {
            "mode": "SPECIFIC_VERSION",
            "pinned_version_id": ver.id,
            "version_number": ver.version_number,
            "version_label": ver.version_label,
        }

    db.commit()
    db.refresh(ver)
    return PaperVersionResponse.model_validate(ver)


@router.get("/{paper_id}/version-changes", response_model=VersionChangesListResponse)
def get_paper_version_changes(
    paper_id: str,
    old_version_id: Optional[str] = Query(default=None),
    new_version_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    paper = _get_owned_paper(db, paper_id, current_user)
    q = db.query(VersionChange).filter(VersionChange.paper_id == paper.id)
    if old_version_id:
        q = q.filter(VersionChange.old_version_id == old_version_id)
    if new_version_id:
        q = q.filter(VersionChange.new_version_id == new_version_id)
    rows = q.order_by(VersionChange.detected_at.desc()).limit(200).all()
    items = [
        VersionChangeItem(
            id=r.id,
            change_type=r.change_type,
            section_name=r.section_name,
            old_page=r.old_page,
            new_page=r.new_page,
            old_chunk_id=r.old_chunk_id,
            new_chunk_id=r.new_chunk_id,
            old_content=r.old_content,
            new_content=r.new_content,
            change_summary=r.change_summary,
            numeric_changes=r.numeric_changes or [],
            conflict_detail=r.conflict_detail,
        )
        for r in rows
    ]
    return VersionChangesListResponse(
        paper_id=paper.id,
        old_version_id=old_version_id,
        new_version_id=new_version_id,
        total=len(items),
        changes=items,
    )

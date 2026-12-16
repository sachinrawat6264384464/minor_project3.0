from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.routes.auth import get_current_user, verify_project_ownership
from app.db.session import get_db
from app.models.user import User
from app.schemas.doi import (
    DOIAccessResponse,
    DOIResolveRequest,
    DOIResolvedPaperResponse,
    DOISaveRequest,
    DOISaveResponse,
)
from app.services.doi import (
    DOINotFoundError,
    DOIRateLimitError,
    DOIValidationError,
    paper_access_service,
)

router = APIRouter()


def _map_doi_error(exc: Exception) -> HTTPException:
    if isinstance(exc, DOIValidationError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, DOINotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, DOIRateLimitError):
        return HTTPException(status_code=429, detail=str(exc))
    return HTTPException(status_code=502, detail=f"DOI verification service error: {exc}")


@router.post("/resolve", response_model=DOIResolvedPaperResponse)
async def resolve_doi_endpoint(
    payload: DOIResolveRequest,
    current_user: User = Depends(get_current_user),
):
    """Normalize, resolve, cross-verify, and inspect legal access for a DOI or DOI URL."""
    try:
        return await paper_access_service.resolve_and_verify(payload.doi_or_url)
    except (DOIValidationError, DOINotFoundError, DOIRateLimitError) as exc:
        raise _map_doi_error(exc)


@router.get("/{doi:path}/metadata", response_model=DOIResolvedPaperResponse)
async def get_doi_metadata(
    doi: str,
    current_user: User = Depends(get_current_user),
):
    """Retrieve cross-verified bibliographic metadata for a normalized DOI."""
    try:
        return await paper_access_service.resolve_and_verify(doi)
    except (DOIValidationError, DOINotFoundError, DOIRateLimitError) as exc:
        raise _map_doi_error(exc)


@router.get("/{doi:path}/access", response_model=DOIAccessResponse)
async def get_doi_access(
    doi: str,
    current_user: User = Depends(get_current_user),
):
    """Retrieve publisher landing URL and legal Open Access PDF availability for a DOI."""
    try:
        return await paper_access_service.get_access_info(doi)
    except (DOIValidationError, DOINotFoundError, DOIRateLimitError) as exc:
        raise _map_doi_error(exc)


@router.post("/{doi:path}/save", response_model=DOISaveResponse)
async def save_doi_paper_to_library(
    doi: str,
    req: DOISaveRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Save a DOI-verified paper into an owned workspace and index it into the RAG pipeline.
    Prevents duplicate DOI entries within the workspace.
    """
    project = verify_project_ownership(db, req.project_id, current_user)
    try:
        paper, already_exists, pdf_imported, chunks_created, message = (
            await paper_access_service.save_doi_to_library(
                db=db,
                project=project,
                raw_input=doi,
                import_pdf=req.import_pdf,
            )
        )
        return DOISaveResponse(
            paper=paper,
            already_exists=already_exists,
            pdf_imported=pdf_imported,
            chunks_created=chunks_created,
            message=message,
        )
    except (DOIValidationError, DOINotFoundError, DOIRateLimitError) as exc:
        raise _map_doi_error(exc)

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, BackgroundTasks
from sqlalchemy.orm import Session
from typing import List, Optional
import os
import uuid
from app.db.session import get_db
from app.models.user import User
from app.models.project import Project
from app.models.paper import Paper
from app.models.chunk import DocumentChunk
from app.schemas.paper import PaperSearchQuery, PaperCreate, PaperResponse, BatchIngestRequest
from app.schemas.extraction import (
    ExtractionTriggerRequest,
    ExtractionTriggerResponse,
    PaperAnalysisResponse,
)
from app.services.paper_discovery import discovery_service, parse_search_query
from app.services.pdf_ingestion import pdf_ingestion_service
from app.services.extraction_service import extraction_service, ExtractionConflictError
from app.services.llm_service import llm_service, VALID_PROVIDERS
from app.api.routes.auth import get_current_user, verify_project_ownership
from app.core.config import settings

router = APIRouter()

@router.post("/search")
async def search_academic_papers(
    query_in: PaperSearchQuery,
    current_user: User = Depends(get_current_user)
):
    clean_query, effective_limit = parse_search_query(query_in.query, query_in.limit)
    results = await discovery_service.search_all(
        query=clean_query,
        limit=effective_limit,
        source=query_in.source or "all"
    )
    return {
        "query": clean_query,
        "original_query": query_in.query,
        "requested_limit": effective_limit,
        "count": len(results),
        "papers": results,
    }

@router.post("/batch-process")
async def batch_process_papers(
    batch_in: BatchIngestRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = verify_project_ownership(db, batch_in.project_id, current_user)
    target_project_id = project.id

    processed_papers = []
    for item in batch_in.papers:
        existing = db.query(Paper).filter(
            Paper.project_id == target_project_id,
            Paper.title == item.title
        ).first()

        if existing:
            paper = existing
        else:
            paper = Paper(
                project_id=target_project_id,
                doi=item.doi,
                title=item.title,
                abstract=item.abstract,
                authors=item.authors,
                year=item.year,
                venue=item.venue,
                citation_count=item.citation_count or 0,
                source_url=item.source_url,
                pdf_url=item.pdf_url,
                is_open_access=item.is_open_access,
                ingestion_status="PROCESSING"
            )
            db.add(paper)
            db.commit()
            db.refresh(paper)

        if item.pdf_url:
            await pdf_ingestion_service.download_and_index_pdf(db, paper, item.pdf_url)
        else:
            await pdf_ingestion_service.index_paper_abstract_and_metadata(db, paper)

        db.refresh(paper)
        processed_papers.append({
            "id": paper.id,
            "title": paper.title,
            "ingestion_status": paper.ingestion_status,
            "year": paper.year,
            "citation_count": paper.citation_count,
            "has_full_pdf": bool(paper.local_file_path)
        })

    return {
        "status": "success",
        "count": len(processed_papers),
        "papers": processed_papers
    }

@router.post("", response_model=PaperResponse)
async def add_paper_to_project(
    paper_in: PaperCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    verify_project_ownership(db, paper_in.project_id, current_user)

    paper = Paper(
        project_id=paper_in.project_id,
        doi=paper_in.doi,
        title=paper_in.title,
        abstract=paper_in.abstract,
        authors=paper_in.authors,
        year=paper_in.year,
        venue=paper_in.venue,
        citation_count=paper_in.citation_count or 0,
        source_url=paper_in.source_url,
        pdf_url=paper_in.pdf_url,
        is_open_access=paper_in.is_open_access,
        ingestion_status="INDEXED" if not paper_in.pdf_url else "PENDING"
    )
    db.add(paper)
    db.commit()
    db.refresh(paper)

    return paper

@router.post("/upload", response_model=PaperResponse)
async def upload_pdf_paper(
    project_id: str = Form(...),
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    verify_project_ownership(db, project_id, current_user)

    safe_filename = os.path.basename(file.filename or "document.pdf")
    if not safe_filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")

    content = await file.read()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds maximum allowed upload size of {settings.MAX_UPLOAD_SIZE_MB} MB."
        )
    if len(content) < 4 or content[:4] != b"%PDF":
        raise HTTPException(status_code=400, detail="Invalid PDF file content.")

    file_hash = pdf_ingestion_service.compute_file_hash(content)

    # Check SHA-256 duplicate within this project
    duplicate = db.query(Paper).filter(
        Paper.project_id == project_id,
        Paper.file_hash == file_hash
    ).first()
    if duplicate:
        return duplicate

    file_id = str(uuid.uuid4())
    saved_filename = f"{file_id}_{safe_filename}"
    from app.services.storage_service import storage_service
    file_path = storage_service.upload_file(content, saved_filename)

    clean_title = safe_filename[:-4].replace("_", " ").title()

    paper = Paper(
        project_id=project_id,
        title=clean_title,
        local_file_path=file_path,
        file_hash=file_hash,
        ingestion_status="PROCESSING"
    )
    db.add(paper)
    db.commit()
    db.refresh(paper)

    # Run background ingestion with an independent DB session
    if background_tasks:
        background_tasks.add_task(
            pdf_ingestion_service.process_and_index_paper_background,
            paper_id=paper.id,
            pdf_bytes=content
        )
    else:
        await pdf_ingestion_service.process_and_index_paper(db, paper, content)

    return paper

@router.get("/project/{project_id}", response_model=List[PaperResponse])
def get_project_papers(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    verify_project_ownership(db, project_id, current_user)
    return db.query(Paper).filter(Paper.project_id == project_id).all()

@router.get("/{paper_id}", response_model=PaperResponse)
def get_paper_details(
    paper_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    verify_project_ownership(db, paper.project_id, current_user)
    return paper

@router.post("/{paper_id}/extract", response_model=ExtractionTriggerResponse)
async def trigger_paper_extraction(
    paper_id: str,
    req: Optional[ExtractionTriggerRequest] = None,
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    verify_project_ownership(db, paper.project_id, current_user)

    if paper.ingestion_status == "PROCESSING":
        raise HTTPException(status_code=409, detail="Paper is still being ingested. Wait until indexing finishes.")

    chunk_count = db.query(DocumentChunk).filter(
        DocumentChunk.paper_id == paper.id,
        DocumentChunk.project_id == paper.project_id
    ).count()
    if chunk_count == 0:
        raise HTTPException(
            status_code=400,
            detail="Paper has no indexed text chunks available for structured extraction."
        )

    req_obj = req or ExtractionTriggerRequest()
    effective_provider = (req_obj.provider or llm_service.get_user_provider(current_user.id)).strip().lower()
    if effective_provider not in VALID_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Invalid provider. Choose from {sorted(VALID_PROVIDERS)}")

    try:
        analysis = extraction_service.create_processing_record(
            db=db,
            paper=paper,
            force_reextract=req_obj.force_reextract,
            provider_override=effective_provider,
        )
    except ExtractionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    if analysis.status == "PROCESSING":
        if background_tasks:
            background_tasks.add_task(
                extraction_service.run_extraction_background,
                analysis_id=analysis.id,
                paper_id=paper.id,
                provider_override=effective_provider,
            )
            msg = "Structured research extraction started in background."
        else:
            await extraction_service.execute_extraction(
                db=db,
                analysis_id=analysis.id,
                paper_id=paper.id,
                provider_override=effective_provider,
            )
            db.refresh(analysis)
            msg = f"Structured research extraction finished with status {analysis.status}."
    else:
        msg = "Existing completed analysis returned (pass force_reextract=true to re-run)."

    return ExtractionTriggerResponse(
        analysis_id=analysis.id,
        paper_id=paper.id,
        status=analysis.status,
        extraction_version=analysis.extraction_version,
        message=msg,
    )

@router.get("/{paper_id}/analysis", response_model=PaperAnalysisResponse)
def get_paper_analysis(
    paper_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    verify_project_ownership(db, paper.project_id, current_user)
    return extraction_service.get_latest_analysis_response(db, paper)

@router.get("/{paper_id}/bibtex")
def get_paper_bibtex(
    paper_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.utils.bibtex import generate_bibtex
    from fastapi import Response
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")

    verify_project_ownership(db, paper.project_id, current_user)

    bib_str = generate_bibtex({
        "title": paper.title,
        "authors": paper.authors,
        "year": paper.year,
        "venue": paper.venue,
        "doi": paper.doi
    })

    return Response(
        content=bib_str,
        media_type="text/plain",
        headers={"Content-Disposition": f"attachment; filename={paper_id}.bib"}
    )

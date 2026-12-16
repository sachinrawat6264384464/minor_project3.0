from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, BackgroundTasks
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session
from typing import List, Optional
import os
import uuid
from app.db.session import get_db
from app.models.user import User
from app.models.project import Project
from app.models.paper import Paper, PaperSection, PaperAnalysis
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


@router.get("/sources")
async def get_discovery_sources(current_user: User = Depends(get_current_user)):
    """Return configured discovery connectors so the UI can disable uncredentialed ones."""
    return {"sources": await discovery_service.get_source_statuses()}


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
    background_tasks: BackgroundTasks = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.models.paper import Paper, PaperSection, PaperAnalysis
    from app.rag.embeddings import embedding_service

    project = verify_project_ownership(db, batch_in.project_id, current_user)
    target_project_id = project.id

    titles = [item.title for item in batch_in.papers]
    dois = [item.doi for item in batch_in.papers if item.doi]
    existing_map = {
        p.title: p
        for p in db.query(Paper).filter(
            Paper.project_id == target_project_id,
            Paper.title.in_(titles)
        ).all()
    } if titles else {}
    existing_doi_map = {
        p.doi: p
        for p in db.query(Paper).filter(
            Paper.project_id == target_project_id,
            Paper.doi.in_(dois)
        ).all()
        if p.doi
    } if dois else {}

    papers_to_index = []
    papers_needing_pdf = []
    all_papers = []

    for item in batch_in.papers:
        paper = (existing_doi_map.get(item.doi) if item.doi else None) or existing_map.get(item.title)
        if not paper:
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
                ingestion_status="INDEXED"
            )
            db.add(paper)
            existing_map[item.title] = paper
            if item.doi:
                existing_doi_map[item.doi] = paper
        all_papers.append((paper, item))

    db.flush()

    existing_paper_ids = [p.id for p, _ in all_papers]
    chunked_paper_ids = {
        row[0]
        for row in db.query(DocumentChunk.paper_id).filter(
            DocumentChunk.paper_id.in_(existing_paper_ids)
        ).distinct().all()
    } if existing_paper_ids else set()

    for paper, item in all_papers:
        if paper.id not in chunked_paper_ids:
            author_names = ", ".join(paper.authors) if paper.authors else "Not listed"
            summary_content = (
                f"Title: {paper.title}\n"
                f"Authors: {author_names}\n"
                f"Year: {paper.year or 'Recent'}\n"
                f"Venue: {paper.venue or 'Academic Publication'}\n"
                f"Abstract: {paper.abstract or 'Summary of study on ' + paper.title}"
            )
            papers_to_index.append((paper, summary_content))

        if item.pdf_url and not paper.local_file_path:
            papers_needing_pdf.append((paper.id, item.pdf_url))

    if papers_to_index:
        embeddings = await run_in_threadpool(
            embedding_service.embed_documents,
            [txt for _, txt in papers_to_index],
        )
        for idx, (paper, summary_content) in enumerate(papers_to_index):
            emb0 = embeddings[idx] if idx < len(embeddings) else []
            db.add(PaperSection(
                paper_id=paper.id,
                section_name="Abstract",
                content=paper.abstract or f"Paper title: {paper.title}"
            ))
            db.add(PaperSection(
                paper_id=paper.id,
                section_name="Methodology & Overview",
                content=summary_content
            ))
            chunk_obj = DocumentChunk(
                paper_id=paper.id,
                project_id=paper.project_id,
                chunk_index=0,
                content=summary_content,
                section_name="Abstract",
                page_number=1,
                embedding=emb0,
                chunk_metadata={
                    "original_section": "Abstract",
                    "normalized_section": "Abstract",
                },
            )
            if hasattr(chunk_obj, "embedding_vec") and emb0:
                chunk_obj.embedding_vec = emb0
            db.add(chunk_obj)
            paper.extracted_findings = {
                "objective": (paper.abstract or paper.title)[:300],
                "methodology": "Not reported",
                "dataset": "Not reported",
                "evaluation_metrics": "Not reported",
                "results": "Not reported",
                "limitations": "Not reported",
                "future_work": "Not reported",
            }
            paper.ingestion_status = "INDEXED"

    db.commit()

    if background_tasks:
        for pid, pdf_url in papers_needing_pdf:
            background_tasks.add_task(
                pdf_ingestion_service.download_and_index_pdf_background,
                paper_id=pid,
                pdf_url=pdf_url,
            )

    processed_papers = [
        {
            "id": p.id,
            "title": p.title,
            "ingestion_status": p.ingestion_status,
            "year": p.year,
            "citation_count": p.citation_count,
            "has_full_pdf": bool(p.local_file_path),
        }
        for p, _ in all_papers
    ]

    return {
        "status": "success",
        "count": len(processed_papers),
        "papers": processed_papers,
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


@router.delete("/{paper_id}")
def delete_paper_permanently(
    paper_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Permanently delete a paper and all associated vector chunks, sections, analyses, and stored file."""
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    verify_project_ownership(db, paper.project_id, current_user)

    deleted_chunks = db.query(DocumentChunk).filter(DocumentChunk.paper_id == paper.id).delete(synchronize_session=False)
    deleted_sections = db.query(PaperSection).filter(PaperSection.paper_id == paper.id).delete(synchronize_session=False)
    deleted_analyses = db.query(PaperAnalysis).filter(PaperAnalysis.paper_id == paper.id).delete(synchronize_session=False)

    file_path = paper.local_file_path
    db.delete(paper)
    db.commit()

    from app.services.storage_service import storage_service
    storage_service.delete_file(file_path)

    return {
        "status": "deleted",
        "paper_id": paper_id,
        "deleted_chunks": deleted_chunks,
        "deleted_sections": deleted_sections,
        "deleted_analyses": deleted_analyses,
    }

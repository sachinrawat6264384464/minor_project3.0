from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, BackgroundTasks
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session
from typing import List, Optional
import os
import uuid
from app.db.session import get_db
from app.models.user import User
from app.models.project import Project
from app.models.paper import Paper, PaperSection, PaperAnalysis, PaperFigure
from app.models.chunk import DocumentChunk
from app.models.gap import GapEvidence
from app.models.uploaded_file import UploadedFile
from app.schemas.paper import (
    PaperSearchQuery,
    PaperCreate,
    PaperResponse,
    BatchIngestRequest,
    UploadedFileResponse,
    UploadedFileUpdateRequest,
    SaveUploadsToWorkspaceRequest,
    SaveUploadsToWorkspaceResponse,
)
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
    from app.models.paper import Paper, PaperSection, PaperAnalysis, PaperFigure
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
                publication_year=item.year,
                venue=item.venue,
                journal_name=item.venue,
                citation_count=item.citation_count or 0,
                source_url=item.source_url,
                landing_page_url=item.source_url,
                pdf_url=item.pdf_url,
                is_open_access=item.is_open_access,
                open_access_status="open_access" if item.is_open_access else "unknown",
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
                    "doi": paper.doi,
                    "source_url": paper.landing_page_url or paper.source_url,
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

def _validate_and_detect_upload_type(filename: str, content: bytes) -> str:
    lower = (filename or "").lower()
    if lower.endswith(".pdf"):
        if len(content) < 4 or content[:4] != b"%PDF":
            raise HTTPException(status_code=400, detail=f"Invalid PDF file content for '{filename}'.")
        return "pdf"
    if lower.endswith(".docx"):
        if len(content) < 4 or content[:2] != b"PK":
            raise HTTPException(status_code=400, detail=f"Invalid DOCX file content for '{filename}'.")
        return "docx"
    if lower.endswith(".doc"):
        raise HTTPException(
            status_code=400,
            detail=f"Legacy binary .doc ('{filename}') is not supported directly; please convert to .docx or .pdf.",
        )
    raise HTTPException(status_code=400, detail="Only .pdf and .docx files are supported.")


@router.post("/uploads", response_model=List[UploadedFileResponse])
async def stage_uploaded_files(
    project_id: str = Form(...),
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Upload one or multiple PDF / DOCX files into persistent Upload History (staging).
    Files are saved safely in DB & storage; RAG indexing runs when the user selects and saves them to workspace.
    """
    verify_project_ownership(db, project_id, current_user)
    from app.services.storage_service import storage_service

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    created_records: List[UploadedFile] = []

    for up_file in files:
        safe_filename = os.path.basename(up_file.filename or "document.pdf")
        content = await up_file.read()
        if len(content) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File '{safe_filename}' exceeds maximum allowed upload size of {settings.MAX_UPLOAD_SIZE_MB} MB.",
            )

        file_type = _validate_and_detect_upload_type(safe_filename, content)
        file_hash = pdf_ingestion_service.compute_file_hash(content)

        existing = (
            db.query(UploadedFile)
            .filter(
                UploadedFile.project_id == project_id,
                UploadedFile.file_hash == file_hash,
            )
            .first()
        )
        if existing:
            created_records.append(existing)
            continue

        file_id = str(uuid.uuid4())
        saved_filename = f"{file_id}_{safe_filename}"
        content_type = (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            if file_type == "docx"
            else "application/pdf"
        )
        storage_path = storage_service.upload_file(content, saved_filename, content_type=content_type)
        base_name = os.path.splitext(safe_filename)[0]
        clean_title = base_name.replace("_", " ").replace("-", " ").strip().title() or safe_filename

        record = UploadedFile(
            id=file_id,
            project_id=project_id,
            user_id=current_user.id,
            filename=safe_filename,
            title=clean_title,
            file_type=file_type,
            mime_type=content_type,
            file_size=len(content),
            file_hash=file_hash,
            storage_path=storage_path,
            status="UPLOADED",
        )
        db.add(record)
        created_records.append(record)

    db.commit()
    for rec in created_records:
        db.refresh(rec)
    return created_records


@router.get("/uploads/project/{project_id}", response_model=List[UploadedFileResponse])
def list_project_uploaded_files(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return full upload history (staged & workspace-saved files) for an owned workspace."""
    verify_project_ownership(db, project_id, current_user)
    return (
        db.query(UploadedFile)
        .filter(UploadedFile.project_id == project_id)
        .order_by(UploadedFile.created_at.desc())
        .all()
    )


@router.patch("/uploads/{upload_id}", response_model=UploadedFileResponse)
def update_uploaded_file_metadata(
    upload_id: str,
    req: UploadedFileUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update title or notes on an uploaded file (and sync to Paper if already saved)."""
    rec = db.query(UploadedFile).filter(UploadedFile.id == upload_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Uploaded file not found")
    verify_project_ownership(db, rec.project_id, current_user)

    if req.title is not None and req.title.strip():
        rec.title = req.title.strip()
        if rec.paper_id:
            linked_paper = db.query(Paper).filter(Paper.id == rec.paper_id).first()
            if linked_paper:
                linked_paper.title = rec.title
    if req.notes is not None:
        rec.notes = req.notes

    db.commit()
    db.refresh(rec)
    return rec


@router.post("/uploads/save-to-workspace", response_model=SaveUploadsToWorkspaceResponse)
async def save_uploaded_files_to_workspace(
    req: SaveUploadsToWorkspaceRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Save user-selected uploaded files into the Workspace Paper Collection and run the
    RAG vector pipeline (extract sections -> chunk -> embed -> pgvector DocumentChunk).
    """
    verify_project_ownership(db, req.project_id, current_user)
    if not req.upload_ids:
        raise HTTPException(status_code=400, detail="Select at least one uploaded file to save.")

    from app.services.storage_service import storage_service

    records = (
        db.query(UploadedFile)
        .filter(
            UploadedFile.project_id == req.project_id,
            UploadedFile.id.in_(req.upload_ids),
        )
        .all()
    )
    if not records:
        raise HTTPException(status_code=404, detail="No matching uploaded files found in this workspace.")

    saved_papers: List[Paper] = []
    updated_uploads: List[UploadedFile] = []

    for rec in records:
        file_bytes = storage_service.read_file(rec.storage_path)
        if not file_bytes:
            rec.status = "FAILED"
            rec.error_message = "Stored file content is missing from storage."
            db.commit()
            db.refresh(rec)
            updated_uploads.append(rec)
            continue

        rec.status = "INDEXING"
        rec.error_message = None
        db.commit()

        paper = (
            db.query(Paper).filter(Paper.id == rec.paper_id).first()
            if rec.paper_id
            else db.query(Paper)
            .filter(Paper.project_id == req.project_id, Paper.file_hash == rec.file_hash)
            .first()
        )
        if not paper:
            paper = Paper(
                project_id=req.project_id,
                title=rec.title,
                local_file_path=rec.storage_path,
                file_hash=rec.file_hash,
                ingestion_status="PROCESSING",
            )
            db.add(paper)
            db.commit()
            db.refresh(paper)
        else:
            paper.title = rec.title
            paper.local_file_path = rec.storage_path
            db.commit()

        chunks_created = await pdf_ingestion_service.process_and_index_document(
            db=db,
            paper=paper,
            file_bytes=file_bytes,
            file_type=rec.file_type,
            auto_extract=False,
        )
        db.refresh(paper)

        rec.paper_id = paper.id
        rec.chunks_count = chunks_created
        rec.status = "SAVED_TO_WORKSPACE" if paper.ingestion_status == "INDEXED" else "FAILED"
        rec.error_message = paper.error_message if paper.ingestion_status == "FAILED" else None
        db.commit()
        db.refresh(rec)

        saved_papers.append(paper)
        updated_uploads.append(rec)

    return SaveUploadsToWorkspaceResponse(
        saved_count=len([u for u in updated_uploads if u.status == "SAVED_TO_WORKSPACE"]),
        papers=saved_papers,
        uploads=updated_uploads,
    )


@router.delete("/uploads/{upload_id}")
def delete_uploaded_file_permanently(
    upload_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Permanently delete an uploaded file from Upload History, Workspace Paper Collection,
    Vector Database (document_chunks), sections, analyses, and storage.
    """
    rec = db.query(UploadedFile).filter(UploadedFile.id == upload_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Uploaded file not found")
    verify_project_ownership(db, rec.project_id, current_user)

    deleted_chunks = 0
    if rec.paper_id:
        linked_paper = db.query(Paper).filter(Paper.id == rec.paper_id).first()
        if linked_paper:
            db.query(GapEvidence).filter(GapEvidence.paper_id == linked_paper.id).update(
                {"paper_id": None}, synchronize_session=False
            )
            deleted_chunks = db.query(DocumentChunk).filter(DocumentChunk.paper_id == linked_paper.id).delete(
                synchronize_session=False
            )
            db.query(PaperFigure).filter(PaperFigure.paper_id == linked_paper.id).delete(synchronize_session=False)
            db.query(PaperSection).filter(PaperSection.paper_id == linked_paper.id).delete(synchronize_session=False)
            db.query(PaperAnalysis).filter(PaperAnalysis.paper_id == linked_paper.id).delete(synchronize_session=False)
            db.delete(linked_paper)

    storage_path = rec.storage_path
    db.delete(rec)
    db.commit()

    from app.services.storage_service import storage_service
    storage_service.delete_file(storage_path)

    return {
        "status": "deleted",
        "upload_id": upload_id,
        "deleted_chunks": deleted_chunks,
    }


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
    content = await file.read()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds maximum allowed upload size of {settings.MAX_UPLOAD_SIZE_MB} MB."
        )
    file_type = _validate_and_detect_upload_type(safe_filename, content)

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

    clean_title = os.path.splitext(safe_filename)[0].replace("_", " ").title()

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

    # Run ingestion directly/background according to document type
    if file_type == "docx":
        await pdf_ingestion_service.process_and_index_document(db, paper, content, file_type="docx")
    elif background_tasks:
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


@router.get("/{paper_id}/figures")
def get_paper_figures(
    paper_id: str,
    q: Optional[str] = None,
    limit: int = 8,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Extract and return real figures, graphs, and diagrams directly from a saved paper's PDF."""
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    verify_project_ownership(db, paper.project_id, current_user)

    from app.services.figure_extractor import figure_extractor
    figures = figure_extractor.extract_for_papers(
        papers=[paper],
        query=q,
        max_total_figures=max(1, min(12, limit)),
        db=db,
    )
    return {
        "paper_id": paper.id,
        "paper_title": paper.title,
        "count": len(figures),
        "figures": figures,
    }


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

    db.query(GapEvidence).filter(GapEvidence.paper_id == paper.id).update(
        {"paper_id": None}, synchronize_session=False
    )
    db.query(UploadedFile).filter(UploadedFile.paper_id == paper.id).update(
        {"paper_id": None, "status": "UPLOADED", "chunks_count": 0}, synchronize_session=False
    )
    from app.models.version import PaperVersion, VersionChange
    db.query(VersionChange).filter(VersionChange.paper_id == paper.id).delete(synchronize_session=False)
    paper.current_version_id = None
    db.flush()
    db.query(PaperVersion).filter(PaperVersion.paper_id == paper.id).delete(synchronize_session=False)
    deleted_chunks = db.query(DocumentChunk).filter(DocumentChunk.paper_id == paper.id).delete(synchronize_session=False)
    db.query(PaperFigure).filter(PaperFigure.paper_id == paper.id).delete(synchronize_session=False)
    deleted_sections = db.query(PaperSection).filter(PaperSection.paper_id == paper.id).delete(synchronize_session=False)
    deleted_analyses = db.query(PaperAnalysis).filter(PaperAnalysis.paper_id == paper.id).delete(synchronize_session=False)

    file_path = paper.local_file_path
    linked_history = db.query(UploadedFile).filter(UploadedFile.storage_path == file_path).first() if file_path else None
    db.delete(paper)
    db.commit()

    if not linked_history:
        from app.services.storage_service import storage_service
        storage_service.delete_file(file_path)

    return {
        "status": "deleted",
        "paper_id": paper_id,
        "deleted_chunks": deleted_chunks,
        "deleted_sections": deleted_sections,
        "deleted_analyses": deleted_analyses,
    }

import fitz  # PyMuPDF
import hashlib
import re
from typing import List, Dict, Any, Tuple, Optional
from sqlalchemy.orm import Session
from app.models.paper import Paper, PaperSection
from app.models.chunk import DocumentChunk
from app.rag.embeddings import embedding_service
from app.rag.section_detector import section_detector

SECTION_KEYWORDS = {
    "Abstract": [r"\babstract\b"],
    "Introduction": [r"\bintroduction\b", r"\bbackground\b"],
    "Methodology": [r"\bmethodology\b", r"\bmethod\b", r"\bproposed approach\b", r"\barchitecture\b", r"\bexperimental setup\b"],
    "Results": [r"\bresults\b", r"\bevaluation\b", r"\bexperiments\b", r"\bfindings\b"],
    "Discussion": [r"\bdiscussion\b", r"\banalysis\b"],
    "Limitations": [r"\blimitations\b", r"\bthreats to validity\b"],
    "Future Work": [r"\bfuture work\b", r"\bopen challenges\b", r"\bfuture directions\b"],
    "Conclusion": [r"\bconclusion\b", r"\bsummary\b"],
    "References": [r"\breferences\b", r"\bbibliography\b"]
}

class PDFIngestionService:
    def compute_file_hash(self, file_bytes: bytes) -> str:
        return hashlib.sha256(file_bytes).hexdigest()

    def extract_text_and_sections(self, pdf_bytes: bytes) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
        """
        Extract pages with PyMuPDF font/layout-aware SectionDetector and segment into section boundaries.
        Returns (pages_list, detected_sections_map).
        """
        parsed = section_detector.parse_pdf(pdf_bytes)
        self._last_section_bounds = parsed.get("section_bounds", {})
        return parsed["pages"], parsed["sections_map"]

    def chunk_paper_pages(
        self,
        paper_id: str,
        project_id: str,
        pages_data: List[Dict[str, Any]],
        chunk_size: int = 500,
        overlap: int = 100
    ) -> List[Dict[str, Any]]:
        """
        Section-aware chunking preserving page numbers, original headings, and normalized section labels.
        """
        chunks = []
        chunk_idx = 0

        for p_info in pages_data:
            page_num = p_info["page_number"]
            segments = p_info.get("segments")

            if not segments:
                text = p_info.get("text", "")
                if text:
                    segments = [{
                        "text": text,
                        "original_section": None,
                        "normalized_section": "Unknown",
                    }]
                else:
                    segments = []

            for seg in segments:
                seg_text = seg.get("text", "")
                words = seg_text.split()
                if not words:
                    continue

                orig_sec = seg.get("original_section")
                norm_sec = seg.get("normalized_section") or "Unknown"

                i = 0
                step = max(1, chunk_size - overlap)
                while i < len(words):
                    chunk_words = words[i:i + chunk_size]
                    chunk_text = " ".join(chunk_words)

                    chunks.append({
                        "paper_id": paper_id,
                        "project_id": project_id,
                        "chunk_index": chunk_idx,
                        "content": chunk_text,
                        "section_name": norm_sec,
                        "original_section": orig_sec,
                        "normalized_section": norm_sec,
                        "page_number": page_num,
                        "parent_id": None,
                        "chunk_metadata": {
                            "original_section": orig_sec,
                            "normalized_section": norm_sec,
                            "bbox": seg.get("bbox"),
                        },
                    })

                    chunk_idx += 1
                    if i + chunk_size >= len(words):
                        break
                    i += step

        return chunks

    async def process_and_index_paper(
        self,
        db: Session,
        paper: Paper,
        pdf_bytes: bytes,
        auto_extract: bool = True
    ) -> None:
        """
        Full ingestion pipeline: Extract -> Section Map -> Chunk -> Embed -> Database Save.
        """
        try:
            paper.ingestion_status = "PROCESSING"
            db.commit()

            # 1. Extract text and sections via layout-aware SectionDetector
            parsed = section_detector.parse_pdf(pdf_bytes)
            pages_data = parsed["pages"]
            sections_map = parsed["sections_map"]
            section_bounds = parsed.get("section_bounds", {})

            # Remove prior chunks/sections cleanly if re-indexing
            db.query(PaperSection).filter(PaperSection.paper_id == paper.id).delete()
            db.query(DocumentChunk).filter(DocumentChunk.paper_id == paper.id).delete()

            # Save sections to DB with page spans
            for sec_name, content in sections_map.items():
                bounds = section_bounds.get(sec_name, {})
                sec_obj = PaperSection(
                    paper_id=paper.id,
                    section_name=sec_name,
                    start_page=bounds.get("start_page", 1),
                    end_page=bounds.get("end_page", 1),
                    content=content[:50000]
                )
                db.add(sec_obj)

            # 2. Section-aware Chunking
            chunks_data = self.chunk_paper_pages(
                paper_id=paper.id,
                project_id=paper.project_id,
                pages_data=pages_data
            )

            # 3. Generate embeddings & Store Chunks
            chunk_texts = [c["content"] for c in chunks_data]
            embeddings = embedding_service.embed_documents(chunk_texts)

            for idx, c_info in enumerate(chunks_data):
                emb = embeddings[idx] if idx < len(embeddings) else []
                chunk_obj = DocumentChunk(
                    paper_id=c_info["paper_id"],
                    project_id=c_info["project_id"],
                    chunk_index=c_info["chunk_index"],
                    content=c_info["content"],
                    section_name=c_info["section_name"],
                    page_number=c_info["page_number"],
                    embedding=emb,
                    chunk_metadata=c_info.get("chunk_metadata", {})
                )
                if hasattr(chunk_obj, "embedding_vec") and emb:
                    chunk_obj.embedding_vec = emb
                db.add(chunk_obj)

            # Extract basic section snippets without fabricating absent fields
            paper.extracted_findings = self._extract_findings_fallback(sections_map)
            paper.ingestion_status = "INDEXED"
            db.commit()

            # Trigger Phase 1 structured extraction automatically when requested and an LLM provider is configured
            if auto_extract:
                try:
                    from app.services.llm_service import llm_service
                    from app.services.extraction_service import extraction_service
                    if llm_service.has_configured_provider() and chunks_data:
                        analysis = extraction_service.create_processing_record(
                            db=db, paper=paper, force_reextract=True
                        )
                        if analysis.status == "PROCESSING":
                            await extraction_service.execute_extraction(
                                db=db,
                                analysis_id=analysis.id,
                                paper_id=paper.id,
                            )
                except Exception as ext_exc:
                    # Never mark paper ingestion FAILED if extraction encounters a transient issue
                    print(f"Auto structured extraction note for paper {paper.id}: {ext_exc}")

        except Exception as e:
            db.rollback()
            paper.ingestion_status = "FAILED"
            paper.error_message = str(e)
            db.commit()
            print(f"Ingestion failed for paper {paper.id}: {e}")

    async def process_and_index_paper_background(
        self,
        paper_id: str,
        pdf_bytes: bytes
    ) -> None:
        """
        Background-safe wrapper that creates and closes an independent SQLAlchemy session.
        """
        from app.db.session import SessionLocal
        db = SessionLocal()
        try:
            paper = db.query(Paper).filter(Paper.id == paper_id).first()
            if not paper:
                return
            await self.process_and_index_paper(db=db, paper=paper, pdf_bytes=pdf_bytes)
        finally:
            try:
                db.close()
            except Exception:
                try:
                    db.invalidate()
                except Exception:
                    pass

    def _extract_findings_fallback(self, sections_map: Dict[str, str]) -> Dict[str, Any]:
        return {
            "objective": sections_map.get("Abstract", sections_map.get("Introduction", "Not reported"))[:300],
            "methodology": sections_map.get("Methodology", "Not reported")[:400],
            "dataset": "Not reported",
            "evaluation_metrics": sections_map.get("Results", "Not reported")[:300],
            "results": sections_map.get("Results", "Not reported")[:400],
            "limitations": sections_map.get("Limitations", "Not reported")[:300],
            "future_work": sections_map.get("Future Work", "Not reported")[:300]
        }

    async def index_paper_abstract_and_metadata(self, db: Session, paper: Paper) -> None:
        """
        Indexes paper abstract and structured metadata when full PDF is not directly downloadable.
        Ensures chunks exist in vector DB for RAG.
        """
        try:
            paper.ingestion_status = "PROCESSING"
            db.commit()

            # Remove prior chunks/sections cleanly so re-saving does not duplicate chunks
            db.query(PaperSection).filter(PaperSection.paper_id == paper.id).delete()
            db.query(DocumentChunk).filter(DocumentChunk.paper_id == paper.id).delete()

            # Save sections
            sec_abs = PaperSection(
                paper_id=paper.id,
                section_name="Abstract",
                content=paper.abstract or f"Paper title: {paper.title}"
            )
            db.add(sec_abs)
            
            author_names = ", ".join(paper.authors) if paper.authors else "Not listed"
            summary_content = (
                f"Title: {paper.title}\n"
                f"Authors: {author_names}\n"
                f"Year: {paper.year or 'Recent'}\n"
                f"Venue: {paper.venue or 'Academic Publication'}\n"
                f"Abstract: {paper.abstract or 'Summary of study on ' + paper.title}"
            )
            sec_overview = PaperSection(
                paper_id=paper.id,
                section_name="Methodology & Overview",
                content=summary_content
            )
            db.add(sec_overview)

            # Create document chunk
            chunk_texts = [summary_content]
            embeddings = embedding_service.embed_documents(chunk_texts)
            emb0 = embeddings[0] if embeddings else []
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
                }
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
                "future_work": "Not reported"
            }
            paper.ingestion_status = "INDEXED"
            db.commit()
        except Exception as e:
            db.rollback()
            paper.ingestion_status = "FAILED"
            paper.error_message = str(e)
            db.commit()

    async def download_and_index_pdf(
        self,
        db: Session,
        paper: Paper,
        pdf_url: str,
        auto_extract: bool = True
    ) -> bool:
        """
        Attempts to fetch PDF from URL and index it. If download fails, falls back to abstract indexing.
        """
        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            }
            import httpx
            import uuid

            async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, headers=headers) as client:
                resp = await client.get(pdf_url)
                if resp.status_code == 200 and len(resp.content) > 1000 and resp.content[:4] == b"%PDF":
                    file_id = str(uuid.uuid4())
                    clean_filename = f"{file_id}.pdf"
                    from app.services.storage_service import storage_service
                    file_path = storage_service.upload_file(resp.content, clean_filename)
                    
                    paper.local_file_path = file_path
                    paper.file_hash = self.compute_file_hash(resp.content)
                    db.commit()

                    await self.process_and_index_paper(
                        db, paper, resp.content, auto_extract=auto_extract
                    )
                    return True
        except Exception as e:
            print(f"PDF download note for {pdf_url}: {e}. Keeping abstract index.")

        has_chunks = db.query(DocumentChunk.id).filter(DocumentChunk.paper_id == paper.id).first() is not None
        if not has_chunks:
            await self.index_paper_abstract_and_metadata(db, paper)
        return False

    async def download_and_index_pdf_background(self, paper_id: str, pdf_url: str) -> None:
        """
        Background-safe PDF download and full-text chunk upgrade using an independent DB session.
        """
        from app.db.session import SessionLocal
        db = SessionLocal()
        try:
            paper = db.query(Paper).filter(Paper.id == paper_id).first()
            if not paper:
                return
            await self.download_and_index_pdf(db=db, paper=paper, pdf_url=pdf_url, auto_extract=False)
        finally:
            try:
                db.close()
            except Exception:
                try:
                    db.invalidate()
                except Exception:
                    pass

pdf_ingestion_service = PDFIngestionService()

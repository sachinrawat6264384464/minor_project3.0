import fitz  # PyMuPDF
import hashlib
import io
import re
from typing import List, Dict, Any, Tuple, Optional
from sqlalchemy.orm import Session
from app.core.config import settings
from app.models.paper import Paper, PaperSection, PaperFigure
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

    def parse_docx_bytes(self, docx_bytes: bytes) -> Dict[str, Any]:
        """
        Extract structured paragraphs, headings, and tables from a .docx file into
        the same page/section format used by PDF ingestion.
        """
        from docx import Document

        doc = Document(io.BytesIO(docx_bytes))
        blocks: List[Tuple[str, Optional[str], str]] = []  # (text, original_heading, normalized_section)
        current_orig: Optional[str] = None
        current_norm: str = "Unknown"

        for para in doc.paragraphs:
            txt = re.sub(r"\s+", " ", (para.text or "").strip())
            if not txt:
                continue
            style_name = (para.style.name if para.style else "") or ""
            is_heading_style = style_name.lower().startswith("heading") or style_name.lower() in {"title", "subtitle"}
            norm_candidate = section_detector.normalize_heading(txt) if len(txt) <= 120 else "Unknown"
            if is_heading_style or (norm_candidate != "Unknown" and len(txt.split()) <= 10):
                current_orig = txt
                current_norm = norm_candidate if norm_candidate != "Unknown" else txt[:80]
                continue
            blocks.append((txt, current_orig, current_norm))

        for table in doc.tables:
            row_lines: List[str] = []
            for row in table.rows:
                cells = [re.sub(r"\s+", " ", c.text.strip()) for c in row.cells if c.text and c.text.strip()]
                if cells:
                    row_lines.append(" | ".join(cells))
            if row_lines:
                blocks.append(("\n".join(row_lines), current_orig, current_norm))

        # Fallback if document had only headings and no body paragraphs
        if not blocks:
            all_lines = [re.sub(r"\s+", " ", (p.text or "").strip()) for p in doc.paragraphs if (p.text or "").strip()]
            if all_lines:
                blocks.append(("\n".join(all_lines), None, "General"))

        # Group into virtual pages (~450 words per page) preserving section provenance
        pages_data: List[Dict[str, Any]] = []
        sections_acc: Dict[str, List[str]] = {}
        section_bounds: Dict[str, Dict[str, int]] = {}

        cur_page_num = 1
        cur_words = 0
        cur_segments: List[Dict[str, Any]] = []

        for txt, orig_sec, norm_sec in blocks:
            w_count = len(txt.split())
            if cur_words > 0 and cur_words + w_count > 450:
                pages_data.append({
                    "page_number": cur_page_num,
                    "text": "\n".join(s["text"] for s in cur_segments),
                    "segments": cur_segments,
                })
                cur_page_num += 1
                cur_words = 0
                cur_segments = []

            cur_segments.append({
                "text": txt,
                "original_section": orig_sec,
                "normalized_section": norm_sec,
            })
            cur_words += w_count
            sections_acc.setdefault(norm_sec, []).append(txt)
            if norm_sec not in section_bounds:
                section_bounds[norm_sec] = {"start_page": cur_page_num, "end_page": cur_page_num}
            else:
                section_bounds[norm_sec]["end_page"] = cur_page_num

        if cur_segments:
            pages_data.append({
                "page_number": cur_page_num,
                "text": "\n".join(s["text"] for s in cur_segments),
                "segments": cur_segments,
            })

        sections_map = {sec: "\n".join(parts) for sec, parts in sections_acc.items()}
        return {
            "pages": pages_data,
            "sections_map": sections_map,
            "section_bounds": section_bounds,
        }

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
        await self.process_and_index_document(
            db=db,
            paper=paper,
            file_bytes=pdf_bytes,
            file_type="pdf",
            auto_extract=auto_extract,
        )

    async def process_and_index_document(
        self,
        db: Session,
        paper: Paper,
        file_bytes: bytes,
        file_type: str = "pdf",
        auto_extract: bool = True,
    ) -> int:
        """
        Full ingestion pipeline for PDF or DOCX:
        Extract -> Section Map -> Chunk -> Embed -> Vector Database Save.
        Returns number of DocumentChunk rows created.
        """
        try:
            paper.ingestion_status = "PROCESSING"
            db.commit()

            # 1. Extract text and sections according to document type
            ftype = (file_type or "pdf").lower().lstrip(".")
            if ftype == "docx":
                parsed = self.parse_docx_bytes(file_bytes)
            else:
                parsed = section_detector.parse_pdf(file_bytes)

            pages_data = parsed["pages"]
            sections_map = parsed["sections_map"]
            section_bounds = parsed.get("section_bounds", {})

            # Remove prior chunks/sections/figures cleanly if re-indexing
            db.query(PaperFigure).filter(PaperFigure.paper_id == paper.id).delete()
            db.query(PaperSection).filter(PaperSection.paper_id == paper.id).delete()
            db.query(DocumentChunk).filter(DocumentChunk.paper_id == paper.id).delete()

            # Save sections to DB with page spans and track IDs for hierarchical parent_id linking
            section_ids_by_name: Dict[str, str] = {}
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
                db.flush()
                section_ids_by_name[sec_name] = sec_obj.id

            # 2. Section-aware Chunking
            chunks_data = self.chunk_paper_pages(
                paper_id=paper.id,
                project_id=paper.project_id,
                pages_data=pages_data
            )

            # 2.5 Ensure Layer 8 initial PaperVersion (v1) exists before writing chunks
            from app.services.version_service import version_service, compute_content_hash
            initial_ver = version_service.ensure_initial_version_for_paper(
                db=db,
                paper=paper,
                file_hash=paper.file_hash,
            )

            # 3. Generate embeddings & Store Chunks
            chunk_texts = [c["content"] for c in chunks_data]
            embeddings = embedding_service.embed_documents(chunk_texts)

            for idx, c_info in enumerate(chunks_data):
                emb = embeddings[idx] if idx < len(embeddings) else []
                chash = compute_content_hash(c_info["content"])
                chunk_meta = dict(c_info.get("chunk_metadata") or {})
                chunk_meta["version_id"] = initial_ver.id
                chunk_meta["version_number"] = initial_ver.version_number
                chunk_meta["version_label"] = initial_ver.version_label
                chunk_meta["publication_status"] = initial_ver.publication_status
                if paper.doi:
                    chunk_meta["doi"] = paper.doi
                if paper.landing_page_url or paper.source_url:
                    chunk_meta["source_url"] = paper.landing_page_url or paper.source_url
                if paper.metadata_source:
                    chunk_meta["metadata_source"] = paper.metadata_source
                if paper.publisher:
                    chunk_meta["publisher"] = paper.publisher
                chunk_obj = DocumentChunk(
                    paper_id=c_info["paper_id"],
                    project_id=c_info["project_id"],
                    version_id=initial_ver.id,
                    chunk_index=c_info["chunk_index"],
                    content=c_info["content"],
                    content_hash=chash,
                    embedding_model=settings.EMBEDDING_MODEL_NAME,
                    is_active=True,
                    section_name=c_info["section_name"],
                    page_number=c_info["page_number"],
                    parent_id=section_ids_by_name.get(c_info["section_name"]),
                    embedding=emb,
                    chunk_metadata=chunk_meta
                )
                if hasattr(chunk_obj, "embedding_vec") and emb:
                    chunk_obj.embedding_vec = emb
                db.add(chunk_obj)

            # Extract real PDF figures/graphs and persist to DB so cloud ephemeral disks don't lose them
            if ftype == "pdf":
                try:
                    from app.services.figure_extractor import figure_extractor

                    sec_segs_by_page: Dict[int, List[Dict[str, Any]]] = {
                        int(p_info["page_number"]): list(p_info.get("segments") or [])
                        for p_info in pages_data
                        if p_info.get("page_number")
                    }
                    extracted_figs = figure_extractor.extract_figures_from_bytes(
                        pdf_bytes=file_bytes,
                        paper_id=paper.id,
                        paper_title=paper.title,
                        query=None,
                        max_figures=16,
                        render_images=True,
                        section_segments_by_page=sec_segs_by_page,
                    )
                    if extracted_figs:
                        figure_extractor.save_figures_to_db(db, paper, extracted_figs)
                except Exception as fig_err:
                    print(f"Figure persistence note for paper {paper.id}: {fig_err}")

            # Extract basic section snippets without fabricating absent fields
            paper.extracted_findings = self._extract_findings_fallback(sections_map)
            paper.ingestion_status = "INDEXED"
            initial_ver.status = "INDEXED"
            initial_ver.chunks_count = len(chunks_data)
            initial_ver.page_count = max((int(c.get("page_number") or 1) for c in chunks_data), default=len(pages_data))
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

            try:
                from app.rag.graph_rag import graph_rag_service
                graph_rag_service.build_project_graph(db=db, project_id=paper.project_id)
            except Exception as g_exc:
                print(f"GraphRAG background update note for paper {paper.id}: {g_exc}")

            return len(chunks_data)

        except Exception as e:
            db.rollback()
            paper.ingestion_status = "FAILED"
            paper.error_message = str(e)
            db.commit()
            print(f"Ingestion failed for paper {paper.id}: {e}")
            return 0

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

            from app.services.version_service import version_service, compute_content_hash
            initial_ver = version_service.ensure_initial_version_for_paper(
                db=db,
                paper=paper,
                file_hash=paper.file_hash,
            )

            # Create document chunk
            chunk_texts = [summary_content]
            embeddings = embedding_service.embed_documents(chunk_texts)
            emb0 = embeddings[0] if embeddings else []
            chunk_meta = {
                "original_section": "Abstract",
                "normalized_section": "Abstract",
                "version_id": initial_ver.id,
                "version_number": initial_ver.version_number,
                "version_label": initial_ver.version_label,
                "publication_status": initial_ver.publication_status,
            }
            if paper.doi:
                chunk_meta["doi"] = paper.doi
            if paper.landing_page_url or paper.source_url:
                chunk_meta["source_url"] = paper.landing_page_url or paper.source_url
            if paper.metadata_source:
                chunk_meta["metadata_source"] = paper.metadata_source
            if paper.publisher:
                chunk_meta["publisher"] = paper.publisher
            chunk_obj = DocumentChunk(
                paper_id=paper.id,
                project_id=paper.project_id,
                version_id=initial_ver.id,
                chunk_index=0,
                content=summary_content,
                content_hash=compute_content_hash(summary_content),
                embedding_model=settings.EMBEDDING_MODEL_NAME,
                is_active=True,
                section_name="Abstract",
                page_number=1,
                embedding=emb0,
                chunk_metadata=chunk_meta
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
            initial_ver.status = "INDEXED"
            initial_ver.chunks_count = 1
            initial_ver.page_count = 1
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

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.chunk import DocumentChunk
from app.models.paper import Paper
from app.models.project import Project
from app.services.doi.crossref_service import crossref_service
from app.services.doi.datacite_service import datacite_service
from app.services.doi.doi_resolver import (
    DOINotFoundError,
    DOIRateLimitError,
    doi_resolver,
    extract_and_normalize_doi,
)
from app.services.doi.metadata_validator import metadata_validator
from app.services.doi.unpaywall_service import unpaywall_service
from app.services.pdf_ingestion import pdf_ingestion_service


class PaperAccessService:
    async def resolve_and_verify(self, raw_input: str) -> Dict[str, Any]:
        doi = extract_and_normalize_doi(raw_input)

        resolver_res, crossref_res, datacite_res, unpaywall_res = await asyncio.gather(
            doi_resolver.resolve_doi(doi),
            crossref_service.get_work_metadata(doi),
            datacite_service.get_work_metadata(doi),
            unpaywall_service.get_open_access_info(doi),
        )

        # Check rate limiting if all registries failed with 429
        if (
            not resolver_res.get("registered")
            and not crossref_res.get("found")
            and not datacite_res.get("found")
        ):
            if any(
                r.get("rate_limited")
                for r in (resolver_res, crossref_res, datacite_res, unpaywall_res)
            ):
                raise DOIRateLimitError("Upstream DOI metadata registries are temporarily rate-limited. Please retry shortly.")
            raise DOINotFoundError(f"DOI '{doi}' could not be found in doi.org, Crossref, or DataCite registries.")

        merged = metadata_validator.validate_and_merge(
            doi=doi,
            resolver_res=resolver_res,
            crossref_res=crossref_res,
            datacite_res=datacite_res,
            unpaywall_res=unpaywall_res,
        )

        open_access_status = unpaywall_res.get("open_access_status") or "unknown"
        is_oa = bool(unpaywall_res.get("is_oa"))
        legal_pdf_url = unpaywall_res.get("pdf_url") or (crossref_res.get("pdf_url") if is_oa else None)

        if legal_pdf_url:
            legal_access_note = "Legally accessible Open Access PDF verified via repository/publisher OA metadata."
        elif is_oa:
            legal_access_note = "Open Access landing page available; direct PDF link not exposed by registry. View original publisher page or upload your legally obtained PDF."
        else:
            legal_access_note = "Publisher paywall / closed access. Direct PDF download is restricted; view original publisher page or upload your legally obtained PDF."

        access_info = {
            "doi_resolver_url": merged["doi_url"],
            "view_original_paper_url": merged["doi_url"],
            "publisher_page_url": merged["landing_page_url"],
            "pdf_url": legal_pdf_url,
            "can_read_pdf": bool(legal_pdf_url),
            "is_open_access": is_oa,
            "open_access_status": open_access_status,
            "oa_status": unpaywall_res.get("oa_status"),
            "host_type": unpaywall_res.get("host_type"),
            "license": unpaywall_res.get("license"),
            "legal_access_note": legal_access_note,
        }

        return {
            **merged,
            "access": access_info,
        }

    async def get_access_info(self, raw_input: str) -> Dict[str, Any]:
        resolved = await self.resolve_and_verify(raw_input)
        return {
            "doi": resolved["doi"],
            "title": resolved.get("title"),
            "verification_status": resolved["verification_status"],
            **resolved["access"],
        }

    async def save_doi_to_library(
        self,
        db: Session,
        project: Project,
        raw_input: str,
        import_pdf: bool = True,
    ) -> Tuple[Paper, bool, bool, int, str]:
        """
        Save a DOI-verified paper into the workspace's Research Library and index it into RAG.
        Returns (paper, already_exists, pdf_imported, chunks_created, message).
        """
        resolved = await self.resolve_and_verify(raw_input)
        doi = resolved["doi"]
        access = resolved["access"]

        existing = (
            db.query(Paper)
            .filter(
                Paper.project_id == project.id,
                func.lower(Paper.doi) == doi.lower(),
            )
            .first()
        )

        doi_meta_blob = {
            "doi_url": resolved["doi_url"],
            "doi_registered": resolved["doi_registered"],
            "publication_date": resolved.get("publication_date"),
            "volume": resolved.get("volume"),
            "issue": resolved.get("issue"),
            "page_numbers": resolved.get("page_numbers"),
            "issn": resolved.get("issn") or [],
            "references_count": resolved.get("references_count") or 0,
            "retraction_status": resolved.get("retraction_status"),
            "retraction_detail": resolved.get("retraction_detail"),
            "sources_checked": resolved.get("sources_checked") or [],
            "verified_at": resolved.get("verified_at"),
            "oa_status": access.get("oa_status"),
            "license": access.get("license"),
            "host_type": access.get("host_type"),
            "legal_access_note": access.get("legal_access_note"),
        }

        already_exists = existing is not None
        if existing:
            paper = existing
            if not paper.title and resolved.get("title"):
                paper.title = resolved["title"]
            if not paper.abstract and resolved.get("abstract"):
                paper.abstract = resolved["abstract"]
            if (not paper.authors) and resolved.get("authors"):
                paper.authors = resolved["authors"]
            paper.publisher = paper.publisher or resolved.get("publisher")
            paper.journal_name = paper.journal_name or resolved.get("journal_name")
            paper.venue = paper.venue or resolved.get("journal_name") or resolved.get("publisher")
            paper.publication_year = paper.publication_year or resolved.get("publication_year")
            paper.year = paper.year or resolved.get("publication_year")
            paper.landing_page_url = paper.landing_page_url or resolved.get("landing_page_url")
            paper.source_url = paper.source_url or resolved.get("doi_url")
            paper.pdf_url = paper.pdf_url or access.get("pdf_url")
            paper.is_open_access = bool(paper.is_open_access or access.get("is_open_access"))
            paper.open_access_status = access.get("open_access_status")
            paper.verification_status = resolved.get("verification_status")
            paper.metadata_source = resolved.get("metadata_source")
            paper.doi_metadata = doi_meta_blob
            paper.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(paper)
        else:
            paper = Paper(
                project_id=project.id,
                doi=doi,
                title=resolved.get("title") or f"DOI Document ({doi})",
                abstract=resolved.get("abstract"),
                authors=resolved.get("authors") or [],
                year=resolved.get("publication_year"),
                publication_year=resolved.get("publication_year"),
                venue=resolved.get("journal_name") or resolved.get("publisher"),
                journal_name=resolved.get("journal_name"),
                publisher=resolved.get("publisher"),
                citation_count=int(resolved.get("citation_count") or 0),
                source_url=resolved.get("doi_url"),
                landing_page_url=resolved.get("landing_page_url"),
                pdf_url=access.get("pdf_url"),
                is_open_access=bool(access.get("is_open_access")),
                open_access_status=access.get("open_access_status"),
                verification_status=resolved.get("verification_status"),
                metadata_source=resolved.get("metadata_source"),
                doi_metadata=doi_meta_blob,
                ingestion_status="PENDING",
            )
            db.add(paper)
            db.commit()
            db.refresh(paper)

        # RAG Pipeline integration
        pdf_imported = False
        legal_pdf_url = access.get("pdf_url")
        if import_pdf and legal_pdf_url and not paper.local_file_path:
            pdf_imported = await pdf_ingestion_service.download_and_index_pdf(
                db=db,
                paper=paper,
                pdf_url=legal_pdf_url,
                auto_extract=False,
            )
        else:
            has_chunks = db.query(DocumentChunk.id).filter(DocumentChunk.paper_id == paper.id).first() is not None
            if not has_chunks:
                await pdf_ingestion_service.index_paper_abstract_and_metadata(db=db, paper=paper)

        db.refresh(paper)
        chunks_created = db.query(DocumentChunk).filter(DocumentChunk.paper_id == paper.id).count()

        if already_exists:
            msg = "Paper with this DOI is already in this workspace; verified metadata refreshed."
        elif pdf_imported:
            msg = f"DOI verified, Open Access PDF imported, and {chunks_created} chunk(s) indexed for RAG search."
        else:
            msg = (
                "DOI verified and abstract/metadata indexed for RAG search. "
                "Full PDF is not legally open-access; upload your legally obtained PDF in Workspace if needed."
            )

        return paper, already_exists, pdf_imported, chunks_created, msg


paper_access_service = PaperAccessService()

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from app.schemas.paper import PaperResponse


class DOIResolveRequest(BaseModel):
    doi_or_url: str = Field(..., min_length=3, description="DOI string or https://doi.org/... URL")


class DOISourceCheck(BaseModel):
    source: str
    status: str
    checked_at: str
    detail: Optional[str] = None


class DOIReferenceItem(BaseModel):
    doi: Optional[str] = None
    title: Optional[str] = None
    author: Optional[str] = None
    year: Optional[str] = None


class DOIAccessInfo(BaseModel):
    doi_resolver_url: str
    view_original_paper_url: str
    publisher_page_url: str
    pdf_url: Optional[str] = None
    can_read_pdf: bool = False
    is_open_access: bool = False
    open_access_status: str = "unknown"
    oa_status: Optional[str] = None
    host_type: Optional[str] = None
    license: Optional[str] = None
    legal_access_note: str


class DOIResolvedPaperResponse(BaseModel):
    doi: str
    doi_url: str
    doi_registered: bool
    verification_status: str
    metadata_source: str
    title: Optional[str] = None
    authors: List[str] = Field(default_factory=list)
    abstract: Optional[str] = None
    publisher: Optional[str] = None
    journal_name: Optional[str] = None
    publication_date: Optional[str] = None
    publication_year: Optional[int] = None
    volume: Optional[str] = None
    issue: Optional[str] = None
    page_numbers: Optional[str] = None
    issn: List[str] = Field(default_factory=list)
    citation_count: int = 0
    references_count: int = 0
    references: List[DOIReferenceItem] = Field(default_factory=list)
    landing_page_url: str
    registration_metadata: Dict[str, Any] = Field(default_factory=dict)
    retraction_status: str
    retraction_detail: Optional[str] = None
    sources_checked: List[DOISourceCheck] = Field(default_factory=list)
    verified_at: str
    verification_disclaimer: str
    access: DOIAccessInfo


class DOIAccessResponse(DOIAccessInfo):
    doi: str
    title: Optional[str] = None
    verification_status: str


class DOISaveRequest(BaseModel):
    project_id: str
    import_pdf: bool = True


class DOISaveResponse(BaseModel):
    paper: PaperResponse
    already_exists: bool = False
    pdf_imported: bool = False
    chunks_created: int = 0
    message: str

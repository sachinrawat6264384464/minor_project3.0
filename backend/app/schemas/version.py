"""
Pydantic schemas for Layer 8: Version-Aware Temporal RAG & Document Versioning.
"""
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


VersionTypeLiteral = Literal[
    "Original",
    "Preprint",
    "Revised Preprint",
    "Accepted Manuscript",
    "Published Version",
    "Correction",
    "Retraction",
    "Updated Document",
]

ChangeTypeLiteral = Literal[
    "Added",
    "Modified",
    "Removed",
    "Unchanged",
    "Potentially Conflicting",
]

TemporalIntentLiteral = Literal[
    "CURRENT_VERSION",
    "LATEST_UPLOADED_VERSION",
    "HISTORICAL_VERSION",
    "SPECIFIC_VERSION",
    "DATE_BASED_VERSION",
    "COMPARE_VERSIONS",
    "VERSION_CHANGE_SUMMARY",
    "GENERAL_QUERY",
]


class PaperVersionResponse(BaseModel):
    id: str
    paper_id: str
    project_id: str
    version_number: int
    version_label: str
    version_type: str
    publication_status: str
    uploaded_at: Optional[datetime] = None
    published_at: Optional[datetime] = None
    effective_from: Optional[datetime] = None
    effective_to: Optional[datetime] = None
    is_latest: bool
    is_active: bool
    status: str
    file_hash: Optional[str] = None
    embedding_model: Optional[str] = None
    chunks_count: int = 0
    reused_chunks_count: int = 0
    page_count: int = 0
    error_message: Optional[str] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class VersionListResponse(BaseModel):
    paper_id: str
    paper_title: str
    current_version_id: Optional[str] = None
    total: int
    limit: int
    offset: int
    versions: List[PaperVersionResponse] = Field(default_factory=list)


class VersionUploadResponse(BaseModel):
    status: str
    duplicate_detected: bool = False
    message: str
    paper_id: str
    version: Optional[PaperVersionResponse] = None
    changes_detected: int = 0


class VersionChangeItem(BaseModel):
    id: Optional[str] = None
    change_type: str
    section_name: Optional[str] = None
    old_page: Optional[int] = None
    new_page: Optional[int] = None
    old_chunk_id: Optional[str] = None
    new_chunk_id: Optional[str] = None
    old_content: Optional[str] = None
    new_content: Optional[str] = None
    change_summary: Optional[str] = None
    numeric_changes: List[Dict[str, Any]] = Field(default_factory=list)
    conflict_detail: Optional[Dict[str, Any]] = None


class VersionComparisonResponse(BaseModel):
    paper_id: str
    paper_title: str
    old_version: PaperVersionResponse
    new_version: PaperVersionResponse
    added_sections: List[str] = Field(default_factory=list)
    removed_sections: List[str] = Field(default_factory=list)
    modified_sections: List[str] = Field(default_factory=list)
    unchanged_sections: List[str] = Field(default_factory=list)
    changed_numerical_values: List[Dict[str, Any]] = Field(default_factory=list)
    changed_methodology: List[str] = Field(default_factory=list)
    changed_datasets: List[str] = Field(default_factory=list)
    changed_conclusions: List[str] = Field(default_factory=list)
    changed_references: List[str] = Field(default_factory=list)
    potential_contradictions: List[Dict[str, Any]] = Field(default_factory=list)
    changes: List[VersionChangeItem] = Field(default_factory=list)
    summary_markdown: str = ""
    boundary_only_differences_ignored: int = 0


class VersionChangesListResponse(BaseModel):
    paper_id: str
    old_version_id: Optional[str] = None
    new_version_id: Optional[str] = None
    total: int
    changes: List[VersionChangeItem] = Field(default_factory=list)


class VersionApplicableResponse(BaseModel):
    paper_id: str
    as_of: Optional[datetime] = None
    ambiguous: bool = False
    ambiguity_reason: Optional[str] = None
    retracted_warning: Optional[str] = None
    applicable_version: Optional[PaperVersionResponse] = None
    candidate_versions: List[PaperVersionResponse] = Field(default_factory=list)


class VersionSelectRequest(BaseModel):
    version_id: Optional[str] = None
    version_number: Optional[int] = None
    conversation_id: Optional[str] = None
    make_default: bool = False

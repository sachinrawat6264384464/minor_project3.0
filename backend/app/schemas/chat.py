from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime

class CitationItem(BaseModel):
    paper_id: str
    title: str
    year: Optional[int] = None
    doi: Optional[str] = None
    page_number: Optional[int] = None
    paragraph_number: Optional[int] = None
    section_name: Optional[str] = None
    original_section: Optional[str] = None
    location_label: Optional[str] = None
    bbox: Optional[List[float]] = None
    figure_labels: List[str] = []
    excerpt: str
    version_id: Optional[str] = None
    version_number: Optional[int] = None
    version_label: Optional[str] = None
    publication_status: Optional[str] = None


class FigureItem(BaseModel):
    paper_id: str
    paper_title: str
    page_number: int
    figure_number: Optional[str] = None
    figure_label: str
    section_name: Optional[str] = None
    location_label: Optional[str] = None
    bbox: Optional[List[float]] = None
    caption: str
    image_data_url: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None

class ChatRequest(BaseModel):
    project_id: str
    message: str
    conversation_id: Optional[str] = None
    paper_ids: Optional[List[str]] = None  # Specific paper filter
    strategy: Optional[str] = "hybrid"  # dense, bm25, hybrid, graph, iterative
    provider: Optional[str] = None  # Per-request LLM provider override
    version_context: Optional[Dict[str, Any]] = None  # Optional explicit version filter/selection

class MessageResponse(BaseModel):
    id: str
    conversation_id: str
    role: str
    content: str
    citations: List[CitationItem] = []
    figures: List[FigureItem] = []
    verification: Optional[Dict[str, Any]] = None
    rag_trace: Optional[Dict[str, Any]] = None
    temporal_info: Optional[Dict[str, Any]] = None
    created_at: datetime

    class Config:
        from_attributes = True

class ConversationResponse(BaseModel):
    id: str
    project_id: str
    title: str
    version_context: Optional[Dict[str, Any]] = None
    is_pinned: bool = False
    is_archived: bool = False
    is_locked: bool = False
    created_at: datetime
    updated_at: Optional[datetime] = None
    messages: List[MessageResponse] = []

    class Config:
        from_attributes = True


class ConversationSummaryResponse(BaseModel):
    id: str
    project_id: str
    title: str
    is_pinned: bool = False
    is_archived: bool = False
    is_locked: bool = False
    message_count: int = 0
    created_at: datetime
    updated_at: Optional[datetime] = None


class ConversationCreateRequest(BaseModel):
    project_id: str
    title: Optional[str] = "New Chat"


class ConversationUpdateRequest(BaseModel):
    title: Optional[str] = None
    is_pinned: Optional[bool] = None
    is_archived: Optional[bool] = None
    is_locked: Optional[bool] = None
    target_project_id: Optional[str] = None

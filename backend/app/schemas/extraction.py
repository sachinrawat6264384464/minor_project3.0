from datetime import datetime
from typing import List, Optional, Literal
from pydantic import BaseModel, Field, ConfigDict, model_validator

FieldStatus = Literal["found", "not_found", "uncertain"]
ExtractionStatus = Literal["NOT_STARTED", "PROCESSING", "COMPLETED", "PARTIAL", "FAILED"]

EXTRACTION_FIELD_NAMES = (
    "objective",
    "problem_statement",
    "methodology",
    "models_algorithms",
    "datasets",
    "evaluation_metrics",
    "results",
    "limitations",
    "future_work",
)


class Evidence(BaseModel):
    quote: str = Field(..., min_length=3, description="Exact supporting excerpt from the paper chunk")
    page_number: int = Field(..., ge=1, description="Actual PDF page number")
    original_section: Optional[str] = Field(default=None, description="Original heading from PDF layout")
    normalized_section: Optional[str] = Field(default=None, description="Normalized canonical section name")
    chunk_id: str = Field(..., min_length=1, description="Verified source DocumentChunk identifier")

    model_config = ConfigDict(extra="forbid")


class ExtractedField(BaseModel):
    status: FieldStatus
    text: Optional[str] = None
    items: List[str] = Field(default_factory=list)
    evidence: List[Evidence] = Field(default_factory=list)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_field_consistency(self) -> "ExtractedField":
        if self.status == "not_found":
            if self.evidence:
                raise ValueError("A field with status 'not_found' cannot contain evidence.")
            if self.text and self.text.strip():
                raise ValueError("A field with status 'not_found' cannot contain extracted text.")
            if self.items:
                raise ValueError("A field with status 'not_found' cannot contain extracted items.")
            self.text = None
            return self

        has_content = bool((self.text and self.text.strip()) or self.items)
        if self.status == "found":
            if not has_content:
                raise ValueError("A field with status 'found' must contain extracted text or items.")
            if not self.evidence:
                raise ValueError("A field with status 'found' must have at least one supporting Evidence record.")

        if self.status == "uncertain":
            if has_content and not self.evidence:
                raise ValueError("An 'uncertain' field with extracted claims must cite available evidence.")

        return self


def default_not_found_field() -> ExtractedField:
    return ExtractedField(status="not_found", text=None, items=[], evidence=[], confidence=None)


class PaperExtractionData(BaseModel):
    paper_id: str
    extraction_version: str = "1.0"
    extraction_status: ExtractionStatus = "COMPLETED"
    provider_used: Optional[str] = None
    model_used: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    objective: ExtractedField = Field(default_factory=default_not_found_field)
    problem_statement: ExtractedField = Field(default_factory=default_not_found_field)
    methodology: ExtractedField = Field(default_factory=default_not_found_field)
    models_algorithms: ExtractedField = Field(default_factory=default_not_found_field)
    datasets: ExtractedField = Field(default_factory=default_not_found_field)
    evaluation_metrics: ExtractedField = Field(default_factory=default_not_found_field)
    results: ExtractedField = Field(default_factory=default_not_found_field)
    limitations: ExtractedField = Field(default_factory=default_not_found_field)
    future_work: ExtractedField = Field(default_factory=default_not_found_field)

    model_config = ConfigDict(extra="allow")


class ExtractionTriggerRequest(BaseModel):
    force_reextract: bool = False
    provider: Optional[str] = None


class ExtractionTriggerResponse(BaseModel):
    analysis_id: str
    paper_id: str
    status: ExtractionStatus
    extraction_version: str = "1.0"
    message: str


class PaperAnalysisResponse(BaseModel):
    id: Optional[str] = None
    paper_id: str
    project_id: str
    status: ExtractionStatus
    extraction_version: str = "1.0"
    provider_used: Optional[str] = None
    model_used: Optional[str] = None
    extraction_data: Optional[PaperExtractionData] = None
    error_message: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

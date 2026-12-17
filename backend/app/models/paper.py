from sqlalchemy import Column, String, Text, Integer, Boolean, ForeignKey, DateTime, JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
import uuid
from app.db.session import Base

class Paper(Base):
    __tablename__ = "papers"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    doi = Column(String, index=True, nullable=True)
    title = Column(String, nullable=False, index=True)
    abstract = Column(Text, nullable=True)
    authors = Column(JSON, default=list)  # List of author names
    year = Column(Integer, nullable=True, index=True)
    venue = Column(String, nullable=True)
    citation_count = Column(Integer, default=0)
    source_url = Column(String, nullable=True)
    pdf_url = Column(String, nullable=True)
    local_file_path = Column(String, nullable=True)
    is_open_access = Column(Boolean, default=False)
    publisher = Column(String, nullable=True)
    journal_name = Column(String, nullable=True)
    publication_year = Column(Integer, nullable=True)
    landing_page_url = Column(String, nullable=True)
    open_access_status = Column(String, nullable=True)  # open_access, closed, unknown
    verification_status = Column(String, nullable=True)  # verified, partial, unverified
    metadata_source = Column(String, nullable=True)
    doi_metadata = Column(JSON, nullable=True)
    ingestion_status = Column(String, default="PENDING", index=True)  # PENDING, PROCESSING, INDEXED, FAILED
    error_message = Column(Text, nullable=True)
    file_hash = Column(String, index=True, nullable=True)
    
    # Summary metadata fields synchronized from structured extraction when available
    extracted_findings = Column(JSON, nullable=True)

    # Layer 8 Version-Aware Temporal RAG identity metadata
    document_type = Column(String, nullable=False, default="research_paper")
    current_version_id = Column(String, nullable=True, index=True)
    
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    project = relationship("Project", back_populates="papers")
    sections = relationship("PaperSection", back_populates="paper", cascade="all, delete-orphan")
    chunks = relationship("DocumentChunk", back_populates="paper", cascade="all, delete-orphan")
    analyses = relationship("PaperAnalysis", back_populates="paper", cascade="all, delete-orphan")
    figures = relationship("PaperFigure", back_populates="paper", cascade="all, delete-orphan")
    versions = relationship(
        "PaperVersion",
        back_populates="paper",
        foreign_keys="PaperVersion.paper_id",
        cascade="all, delete-orphan",
    )

class PaperSection(Base):
    __tablename__ = "paper_sections"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    paper_id = Column(String, ForeignKey("papers.id"), nullable=False)
    section_name = Column(String, nullable=False)
    start_page = Column(Integer, default=1)
    end_page = Column(Integer, default=1)
    content = Column(Text, nullable=False)

    paper = relationship("Paper", back_populates="sections")

class PaperAnalysis(Base):
    __tablename__ = "paper_analyses"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    paper_id = Column(String, ForeignKey("papers.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)

    status = Column(String, nullable=False, default="NOT_STARTED", index=True)  # NOT_STARTED, PROCESSING, COMPLETED, PARTIAL, FAILED
    extraction_version = Column(String, nullable=False, default="1.0")
    version_number = Column(Integer, nullable=False, default=1)
    is_active = Column(Boolean, nullable=False, default=False, index=True)

    provider_used = Column(String, nullable=True)
    model_used = Column(String, nullable=True)
    extraction_data = Column(JSON().with_variant(JSONB, "postgresql"), nullable=True)
    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    paper = relationship("Paper", back_populates="analyses")


class PaperFigure(Base):
    __tablename__ = "paper_figures"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    paper_id = Column(String, ForeignKey("papers.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)

    page_number = Column(Integer, nullable=False, default=1)
    figure_number = Column(String, nullable=True)
    figure_label = Column(String, nullable=False)
    section_name = Column(String, nullable=True)
    location_label = Column(String, nullable=True)
    bbox = Column(JSON, nullable=True)
    caption = Column(Text, nullable=False)
    image_data_url = Column(Text, nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)

    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    paper = relationship("Paper", back_populates="figures")

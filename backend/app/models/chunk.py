from sqlalchemy import Column, String, Text, Integer, Boolean, ForeignKey, DateTime, JSON, Index
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
import uuid
from app.db.session import Base

try:
    from pgvector.sqlalchemy import Vector
    HAS_PGVECTOR = True
except ImportError:
    HAS_PGVECTOR = False

class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    paper_id = Column(String, ForeignKey("papers.id"), nullable=False, index=True)
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    
    chunk_index = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    section_name = Column(String, nullable=True)
    page_number = Column(Integer, nullable=True)
    
    # Store JSON list of floats for embedding vector compatibility across SQLite/pgvector
    embedding = Column(JSON, nullable=True)
    
    # Native pgvector column for HNSW indexing in PostgreSQL (384-dim for bge-small-en-v1.5)
    if HAS_PGVECTOR:
        embedding_vec = Column(Vector(384), nullable=True)
    
    # Metadata for parent-child context
    parent_id = Column(String, nullable=True)
    chunk_metadata = Column(JSON, default=dict)

    # Layer 8 Version-Aware provenance & incremental embedding reuse
    version_id = Column(String, ForeignKey("paper_versions.id", ondelete="CASCADE"), nullable=True, index=True)
    content_hash = Column(String, nullable=True, index=True)
    embedding_model = Column(String, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, index=True)

    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    paper = relationship("Paper", back_populates="chunks")

    __table_args__ = (
        Index("idx_document_chunks_project_paper_idx", "project_id", "paper_id", "chunk_index"),
        Index("idx_document_chunks_version_idx", "project_id", "paper_id", "version_id", "is_active"),
    )

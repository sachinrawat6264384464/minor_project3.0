from datetime import datetime, timezone
import uuid
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship
from app.db.session import Base


class PaperVersion(Base):
    __tablename__ = "paper_versions"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    paper_id = Column(String, ForeignKey("papers.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)

    version_number = Column(Integer, nullable=False)
    version_label = Column(String, nullable=False, default="v1")
    version_type = Column(String, nullable=False, default="Original")
    # Original | Preprint | Revised Preprint | Accepted Manuscript | Published Version | Correction | Retraction | Updated Document
    publication_status = Column(String, nullable=False, default="published")
    # preprint | accepted | published | correction | retracted | draft | active

    uploaded_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)
    published_at = Column(DateTime, nullable=True)
    effective_from = Column(DateTime, nullable=True, index=True)
    effective_to = Column(DateTime, nullable=True, index=True)

    is_latest = Column(Boolean, nullable=False, default=True, index=True)
    is_active = Column(Boolean, nullable=False, default=True, index=True)
    status = Column(String, nullable=False, default="INDEXED", index=True)  # STAGING | INDEXED | FAILED

    file_hash = Column(String, nullable=True, index=True)
    local_file_path = Column(String, nullable=True)
    source_file_id = Column(String, ForeignKey("uploaded_files.id", ondelete="SET NULL"), nullable=True, index=True)
    embedding_model = Column(String, nullable=True)
    chunks_count = Column(Integer, nullable=False, default=0)
    reused_chunks_count = Column(Integer, nullable=False, default=0)
    page_count = Column(Integer, nullable=False, default=0)
    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    paper = relationship("Paper", back_populates="versions", foreign_keys=[paper_id])

    __table_args__ = (
        UniqueConstraint("paper_id", "version_number", name="uq_paper_versions_paper_num"),
        Index("idx_paper_versions_temporal", "project_id", "paper_id", "is_active", "effective_from", "effective_to"),
    )


class VersionChange(Base):
    __tablename__ = "version_changes"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    paper_id = Column(String, ForeignKey("papers.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    old_version_id = Column(String, ForeignKey("paper_versions.id", ondelete="CASCADE"), nullable=False, index=True)
    new_version_id = Column(String, ForeignKey("paper_versions.id", ondelete="CASCADE"), nullable=False, index=True)

    change_type = Column(String, nullable=False, index=True)
    # Added | Modified | Removed | Unchanged | Potentially Conflicting
    old_chunk_id = Column(String, nullable=True)
    new_chunk_id = Column(String, nullable=True)
    old_page = Column(Integer, nullable=True)
    new_page = Column(Integer, nullable=True)
    section_name = Column(String, nullable=True)

    old_content = Column(Text, nullable=True)
    new_content = Column(Text, nullable=True)
    change_summary = Column(Text, nullable=False)
    numeric_changes = Column(JSON, default=list)
    conflict_detail = Column(JSON, nullable=True)

    detected_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)

    __table_args__ = (
        Index("idx_version_changes_pair", "paper_id", "old_version_id", "new_version_id"),
    )

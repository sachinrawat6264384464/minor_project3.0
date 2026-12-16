from datetime import datetime, timezone
import uuid
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship
from app.db.session import Base


class UploadedFile(Base):
    __tablename__ = "uploaded_files"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    paper_id = Column(String, ForeignKey("papers.id", ondelete="SET NULL"), nullable=True, index=True)

    filename = Column(String, nullable=False)
    title = Column(String, nullable=False)
    notes = Column(Text, nullable=True)
    file_type = Column(String, nullable=False)  # pdf, docx, doc
    mime_type = Column(String, nullable=True)
    file_size = Column(Integer, default=0)
    file_hash = Column(String, index=True, nullable=True)
    storage_path = Column(String, nullable=False)

    # Staging -> Vector Pipeline lifecycle: UPLOADED | INDEXING | SAVED_TO_WORKSPACE | FAILED
    status = Column(String, nullable=False, default="UPLOADED", index=True)
    error_message = Column(Text, nullable=True)
    chunks_count = Column(Integer, default=0)

    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    project = relationship("Project", back_populates="uploaded_files")
    paper = relationship("Paper")

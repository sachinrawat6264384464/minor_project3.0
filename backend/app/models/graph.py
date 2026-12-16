from sqlalchemy import Column, String, ForeignKey, DateTime, JSON, Index
from datetime import datetime, timezone
import uuid
from app.db.session import Base

class GraphEntity(Base):
    __tablename__ = "graph_entities"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    name = Column(String, nullable=False, index=True)
    entity_type = Column(String, nullable=False)  # Paper, Author, Method, Dataset, Metric, Limitation
    attributes = Column(JSON, default=dict)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        Index("idx_graph_entities_project_type", "project_id", "entity_type"),
    )

class GraphRelationship(Base):
    __tablename__ = "graph_relationships"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String, ForeignKey("projects.id"), nullable=False, index=True)
    source_id = Column(String, ForeignKey("graph_entities.id"), nullable=False, index=True)
    target_id = Column(String, ForeignKey("graph_entities.id"), nullable=False, index=True)
    relation_type = Column(String, nullable=False)  # USES_DATASET, PROPOSES_METHOD, CITES, HAS_LIMITATION
    confidence = Column(String, default="HIGH")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

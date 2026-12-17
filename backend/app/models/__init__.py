from app.db.session import Base
from app.models.user import User
from app.models.project import Project
from app.models.paper import Paper, PaperSection, PaperAnalysis, PaperFigure
from app.models.chunk import DocumentChunk
from app.models.chat import Conversation, Message
from app.models.gap import ResearchGapAnalysis, CandidateGap, GapEvidence
from app.models.report import Report
from app.models.graph import GraphEntity, GraphRelationship
from app.models.uploaded_file import UploadedFile
from app.models.version import PaperVersion, VersionChange

__all__ = [
    "Base",
    "User",
    "Project",
    "Paper",
    "PaperSection",
    "PaperAnalysis",
    "PaperFigure",
    "DocumentChunk",
    "Conversation",
    "Message",
    "ResearchGapAnalysis",
    "CandidateGap",
    "GapEvidence",
    "Report",
    "GraphEntity",
    "GraphRelationship",
    "UploadedFile",
    "PaperVersion",
    "VersionChange",
]

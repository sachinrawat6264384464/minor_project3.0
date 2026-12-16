from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.models.user import User
from app.api.routes.auth import get_current_user, verify_project_ownership
from app.rag.graph_rag import graph_rag_service

router = APIRouter()


@router.get("/project/{project_id}")
def get_knowledge_graph(
    project_id: str,
    rebuild: bool = Query(default=False, description="Force rebuild of extracted Knowledge Graph entities and relationships"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = verify_project_ownership(db, project_id, current_user)
    return graph_rag_service.get_project_graph_payload(db=db, project=project, force_rebuild=rebuild)


@router.post("/project/{project_id}/rebuild")
def rebuild_knowledge_graph(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = verify_project_ownership(db, project_id, current_user)
    stats = graph_rag_service.build_project_graph(db=db, project_id=project.id)
    payload = graph_rag_service.get_project_graph_payload(db=db, project=project, force_rebuild=False)
    payload["rebuilt"] = stats
    return payload

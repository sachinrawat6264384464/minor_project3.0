from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.models.user import User
from app.models.paper import Paper
from app.api.routes.auth import get_current_user, verify_project_ownership

router = APIRouter()

@router.get("/project/{project_id}")
def get_knowledge_graph(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = verify_project_ownership(db, project_id, current_user)
    papers = db.query(Paper).filter(Paper.project_id == project.id).all()

    nodes = [
        {"id": f"project_{project.id}", "label": project.title, "type": "Project", "val": 25}
    ]
    edges = []

    for idx, p in enumerate(papers):
        p_node_id = f"paper_{p.id}"
        nodes.append({"id": p_node_id, "label": p.title[:30] + "...", "type": "Paper", "val": 15})
        edges.append({"source": f"project_{project.id}", "target": p_node_id, "label": "CONTAINS"})

        method_id = f"method_{idx}"
        nodes.append({"id": method_id, "label": "Hybrid RAG / Vector Search", "type": "Method", "val": 10})
        edges.append({"source": p_node_id, "target": method_id, "label": "USES_METHOD"})

    return {"nodes": nodes, "edges": edges}

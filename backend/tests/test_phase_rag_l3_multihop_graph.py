import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402
from app.core.security import create_access_token, get_password_hash  # noqa: E402
from app.db import session as db_session_module  # noqa: E402
from app.db.session import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.chunk import DocumentChunk  # noqa: E402
from app.models.graph import GraphEntity, GraphRelationship  # noqa: E402
from app.models.paper import Paper, PaperAnalysis  # noqa: E402
from app.models.project import Project  # noqa: E402
from app.models.user import User  # noqa: E402
from app.rag.embeddings import embedding_service  # noqa: E402
from app.rag.graph_rag import graph_rag_service  # noqa: E402
from app.rag.multi_hop import multi_hop_retriever  # noqa: E402
from app.rag.orchestrator import rag_orchestrator  # noqa: E402
from app.rag.query_intelligence import query_planner  # noqa: E402
from app.rag.routing import rag_router  # noqa: E402


@pytest.fixture()
def l3_env():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    orig_get_db = app.dependency_overrides.get(get_db)
    orig_session_local = db_session_module.SessionLocal
    orig_engine = db_session_module.engine
    orig_demo_mode = settings.DEMO_MODE
    orig_db_url = settings.DATABASE_URL
    orig_emb_model = embedding_service._model

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    db_session_module.SessionLocal = TestingSessionLocal
    db_session_module.engine = test_engine
    settings.DEMO_MODE = False
    settings.DATABASE_URL = "sqlite://"
    embedding_service._model = False

    client = TestClient(app)
    try:
        yield client, TestingSessionLocal
    finally:
        if orig_get_db is not None:
            app.dependency_overrides[get_db] = orig_get_db
        else:
            app.dependency_overrides.pop(get_db, None)
        db_session_module.SessionLocal = orig_session_local
        db_session_module.engine = orig_engine
        settings.DEMO_MODE = orig_demo_mode
        settings.DATABASE_URL = orig_db_url
        embedding_service._model = orig_emb_model
        Base.metadata.drop_all(bind=test_engine)


def _seed_connected_papers(db):
    user = User(
        email="l3_graph@example.com",
        username="l3_graph",
        hashed_password=get_password_hash("StrongPass!2026"),
        role="researcher",
        is_active=True,
    )
    other_user = User(
        email="l3_other@example.com",
        username="l3_other",
        hashed_password=get_password_hash("StrongPass!2026"),
        role="researcher",
        is_active=True,
    )
    db.add_all([user, other_user])
    db.commit()
    db.refresh(user)
    db.refresh(other_user)

    proj_a = Project(title="MultiHop Graph Project", research_topic="Retrieval & Pruning", user_id=user.id)
    proj_b = Project(title="Isolated Other Project", research_topic="Secret", user_id=other_user.id)
    db.add_all([proj_a, proj_b])
    db.commit()
    db.refresh(proj_a)
    db.refresh(proj_b)

    # Paper 1 discusses Spectral Pruning bottleneck & HotpotQA
    p1 = Paper(
        project_id=proj_a.id,
        title="Limits of Single-Shot Dense Retrievers in Multi-Document QA",
        authors=["Alice Smith", "Bob Patel"],
        year=2024,
        doi="10.1000/p1-dense",
        ingestion_status="INDEXED",
    )
    # Paper 2 is connected via shared entity/citation "SpectralGraphPruner" and addresses Hop 1's bottleneck!
    p2 = Paper(
        project_id=proj_a.id,
        title="SpectralGraphPruner: Bridging Multi-Hop Evidence on HotpotQA",
        authors=["Carlos Diaz"],
        year=2025,
        doi="10.1000/p2-pruner",
        ingestion_status="INDEXED",
    )
    # Other user's isolated project paper
    p_other = Paper(
        project_id=proj_b.id,
        title="Confidential Secret Project Paper",
        authors=["Eve Secret"],
        year=2025,
        ingestion_status="INDEXED",
    )
    db.add_all([p1, p2, p_other])
    db.commit()
    db.refresh(p1)
    db.refresh(p2)
    db.refresh(p_other)

    c1_txt = (
        "Single-shot dense RAG systems suffer from context fragmentation on HotpotQA. "
        "Earlier experiments left the SpectralGraphPruner bridge mechanism untested."
    )
    c2_txt = (
        "SpectralGraphPruner resolves multi-document fragmentation by pruning redundant candidate edges "
        "and improves Recall@10 and F1 on HotpotQA compared to 10.1000/p1-dense."
    )
    c_other_txt = "CONFIDENTIAL_CROSS_PROJECT_DATA SpectralGraphPruner HotpotQA."

    embs = embedding_service.embed_documents([c1_txt, c2_txt, c_other_txt])
    db.add_all([
        DocumentChunk(
            paper_id=p1.id, project_id=proj_a.id, chunk_index=0,
            content=c1_txt, section_name="Limitations", page_number=4, embedding=embs[0],
        ),
        DocumentChunk(
            paper_id=p2.id, project_id=proj_a.id, chunk_index=0,
            content=c2_txt, section_name="Methodology", page_number=6, embedding=embs[1],
        ),
        DocumentChunk(
            paper_id=p_other.id, project_id=proj_b.id, chunk_index=0,
            content=c_other_txt, section_name="Results", page_number=1, embedding=embs[2],
        ),
    ])

    ana1 = PaperAnalysis(
        paper_id=p1.id,
        project_id=proj_a.id,
        status="COMPLETED",
        is_active=True,
        extraction_data={
            "datasets": {"status": "found", "items": ["HotpotQA"], "evidence": []},
            "limitations": {"status": "found", "items": ["Context fragmentation on multi-hop QA"], "evidence": []},
        },
    )
    ana2 = PaperAnalysis(
        paper_id=p2.id,
        project_id=proj_a.id,
        status="COMPLETED",
        is_active=True,
        extraction_data={
            "methodology": {"status": "found", "items": ["SpectralGraphPruner"], "evidence": []},
            "datasets": {"status": "found", "items": ["HotpotQA"], "evidence": []},
            "evaluation_metrics": {"status": "found", "items": ["Recall@10", "F1"], "evidence": []},
        },
    )
    db.add_all([ana1, ana2])
    db.commit()
    return user, other_user, proj_a, proj_b, p1, p2


def test_graph_builder_traversal_and_isolation(l3_env):
    _, SessionFactory = l3_env
    db = SessionFactory()
    try:
        _, _, proj_a, proj_b, p1, p2 = _seed_connected_papers(db)
        stats = graph_rag_service.build_project_graph(db, proj_a.id)
        assert stats["paper_count"] == 2
        assert stats["entity_count"] >= 6
        assert stats["relationship_count"] >= 6

        rels = db.query(GraphRelationship).filter(GraphRelationship.project_id == proj_a.id).all()
        rel_types = {r.relation_type for r in rels}
        assert "AUTHORED_BY" in rel_types
        assert "USES_DATASET" in rel_types
        assert "USES_METHOD" in rel_types
        assert "REPORTS_LIMITATION" in rel_types
        assert "CITES" in rel_types  # p2 cites p1's DOI 10.1000/p1-dense!

        # Verify shared HotpotQA entity links BOTH papers cleanly
        hotpot_ent = (
            db.query(GraphEntity)
            .filter(GraphEntity.project_id == proj_a.id, GraphEntity.name == "HotpotQA")
            .first()
        )
        assert hotpot_ent is not None
        assert set(hotpot_ent.attributes["paper_ids"]) == {p1.id, p2.id}

        # Run graph traversal starting from limitations / p1
        g_res = graph_rag_service.retrieve_via_graph(
            db=db,
            project_id=proj_a.id,
            query="context fragmentation multi-hop QA",
            max_hops=2,
            top_k=5,
        )
        assert len(g_res["chunks"]) >= 1
        assert len(g_res["connected_paper_ids"]) == 2
        assert len(g_res["graph_paths"]) >= 1
        assert "CONFIDENTIAL_CROSS_PROJECT_DATA" not in str(g_res)
        # Project B has no graph entities leaked from Project A
        assert db.query(GraphEntity).filter(GraphEntity.project_id == proj_b.id).count() == 0
    finally:
        db.close()


def test_multi_hop_retriever_follows_bridge_entities_and_stops_cleanly(l3_env):
    _, SessionFactory = l3_env
    db = SessionFactory()
    try:
        _, _, proj_a, _, p1, p2 = _seed_connected_papers(db)
        graph_rag_service.build_project_graph(db, proj_a.id)

        mh = multi_hop_retriever.retrieve(
            db=db,
            project_id=proj_a.id,
            query="Why do single-shot dense retrievers suffer context fragmentation and how can multi-hop improve it?",
            single_query_fn=rag_orchestrator._retrieve_single_query,
            candidate_k=8,
            max_hops=2,
            use_graph=True,
        )
        assert len(mh["hop_traces"]) >= 1
        assert len(mh["chunks"]) >= 2
        retrieved_paper_ids = {c["paper_id"] for c in mh["chunks"]}
        assert {p1.id, p2.id}.issubset(retrieved_paper_ids)
        assert any(
            b.lower() in ("spectralgraphpruner", "hotpotqa", "recall@10")
            for b in mh["bridge_entities"]
        )
        # Ensure strict deduplication across hops
        ids = [c["id"] for c in mh["chunks"]]
        assert len(ids) == len(set(ids))
        assert "CONFIDENTIAL_CROSS_PROJECT_DATA" not in str(mh)
    finally:
        db.close()


def test_router_and_real_graph_and_chat_endpoints(l3_env):
    client, SessionFactory = l3_env
    db = SessionFactory()
    try:
        user, other_user, proj_a, proj_b, _, _ = _seed_connected_papers(db)
        user_token = create_access_token(subject=user.id)
        other_token = create_access_token(subject=other_user.id)
        proj_a_id = proj_a.id
    finally:
        db.close()

    # Router check
    mh_plan = asyncio.run(
        query_planner.plan("Why do dense retrievers fail and how can multi-hop retrieval improve them?")
    )
    mh_cfg = rag_router.select_execution_plan(mh_plan, user_selected_strategy="hybrid")
    assert mh_cfg["strategy"] == "multi_hop"
    assert mh_cfg["use_graph"] is True
    assert mh_cfg["max_hops"] >= 2

    graph_override = rag_router.select_execution_plan(mh_plan, user_selected_strategy="graph")
    assert graph_override["strategy"] == "graph"
    assert graph_override["use_graph"] is True

    # Real Knowledge Graph API check (no mock "Hybrid RAG / Vector Search")
    g_resp = client.get(
        f"/api/v1/graph/project/{proj_a_id}",
        headers={"Authorization": f"Bearer {user_token}"},
    )
    assert g_resp.status_code == 200
    g_data = g_resp.json()
    node_labels = [n["label"] for n in g_data["nodes"]]
    assert "Hybrid RAG / Vector Search" not in node_labels
    assert any("SpectralGraphPruner" in lbl for lbl in node_labels)
    assert any(e["label"] == "CITES" for e in g_data["edges"])

    # Ownership protection check
    forbidden_resp = client.get(
        f"/api/v1/graph/project/{proj_a_id}",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert forbidden_resp.status_code in (403, 404)

    # Rebuild endpoint check
    rebuild_resp = client.post(
        f"/api/v1/graph/project/{proj_a_id}/rebuild",
        headers={"Authorization": f"Bearer {user_token}"},
    )
    assert rebuild_resp.status_code == 200
    assert rebuild_resp.json()["rebuilt"]["paper_count"] == 2

    # End-to-end /api/v1/chat executing multi-hop + graph
    with patch(
        "app.api.routes.chat.llm_service.generate_grounded_answer",
        new=AsyncMock(return_value={"answer": "SpectralGraphPruner resolves fragmentation across HotpotQA papers.", "provider": "mock"}),
    ):
        chat_resp = client.post(
            "/api/v1/chat",
            json={
                "project_id": proj_a_id,
                "message": "Why do single-shot dense retrievers fail and how can multi-hop retrieval improve HotpotQA recall?",
            },
            headers={"Authorization": f"Bearer {user_token}"},
        )
    assert chat_resp.status_code == 200
    assert len(chat_resp.json()["citations"]) >= 1

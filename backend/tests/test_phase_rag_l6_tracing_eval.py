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
from app.models.paper import Paper, PaperSection  # noqa: E402
from app.models.project import Project  # noqa: E402
from app.models.user import User  # noqa: E402
from app.rag.embeddings import embedding_service  # noqa: E402
from app.rag.evaluator import (  # noqa: E402
    mrr_at_k,
    ndcg_at_k,
    percentile_ms,
    recall_at_k,
    retrieval_evaluator,
)
from app.rag.pipeline_tracer import pipeline_tracer  # noqa: E402


@pytest.fixture()
def l6_env():
    pipeline_tracer.clear()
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
        pipeline_tracer.clear()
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


def test_ir_metrics_and_reproducible_benchmark(l6_env):
    assert recall_at_k(["p1", "p2", "p3"], ["p1", "p4"], k=3) == 0.5
    assert mrr_at_k(["p2", "p1", "p3"], ["p1"], k=3) == 0.5
    assert ndcg_at_k(["p1", "p2"], ["p1", "p2"], k=2) == 1.0
    assert percentile_ms([10.0, 20.0, 30.0, 100.0], 95) == 100.0

    _, SessionFactory = l6_env
    db = SessionFactory()
    try:
        user = User(
            email="l6_eval@example.com",
            username="l6_eval",
            hashed_password=get_password_hash("StrongPass!2026"),
            role="researcher",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        proj = Project(title="Eval Benchmark", research_topic="IR Metrics", user_id=user.id)
        db.add(proj)
        db.commit()
        db.refresh(proj)

        p1 = Paper(project_id=proj.id, title="Dense Passage Study", year=2024, ingestion_status="INDEXED")
        p2 = Paper(project_id=proj.id, title="BM25 Lexical Matching Study", year=2025, ingestion_status="INDEXED")
        db.add_all([p1, p2])
        db.commit()
        db.refresh(p1)
        db.refresh(p2)

        sec1 = PaperSection(paper_id=p1.id, section_name="Methodology", content="Dense embeddings on HotpotQA.", start_page=1, end_page=2)
        db.add(sec1)
        db.flush()

        t1 = "Dense BGE-small embeddings capture semantic similarity on HotpotQA."
        t2 = "BM25 excels on exact biomedical identifiers like BRCA1 and DOI matching."
        embs = embedding_service.embed_documents([t1, t2])
        db.add_all([
            DocumentChunk(paper_id=p1.id, project_id=proj.id, parent_id=sec1.id, chunk_index=0, content=t1, section_name="Methodology", page_number=1, embedding=embs[0]),
            DocumentChunk(paper_id=p2.id, project_id=proj.id, chunk_index=0, content=t2, section_name="Results", page_number=3, embedding=embs[1]),
        ])
        db.commit()

        bench = retrieval_evaluator.evaluate_strategies(
            db=db,
            project_id=proj.id,
            eval_cases=[
                {"query": "semantic embeddings HotpotQA", "relevant_paper_ids": [p1.id]},
                {"query": "BRCA1 exact biomedical identifiers", "relevant_paper_ids": [p2.id]},
            ],
            strategies=("dense", "bm25", "hybrid", "hierarchical", "multi_hop", "graph"),
            k=2,
            match_by="paper_id",
        )
        assert set(bench["strategies"].keys()) == {"dense", "bm25", "hybrid", "hierarchical", "multi_hop", "graph"}
        for strat, metrics in bench["strategies"].items():
            assert metrics["queries_evaluated"] == 2
            assert 0.0 <= metrics["recall@2"] <= 1.0
            assert 0.0 <= metrics["mrr@2"] <= 1.0
            assert 0.0 <= metrics["ndcg@2"] <= 1.0
            assert metrics["p50_latency_ms"] >= 0.0
    finally:
        db.close()


def test_chat_records_7layer_trace_isolation_and_timeout_handling(l6_env):
    client, SessionFactory = l6_env
    db = SessionFactory()
    try:
        owner = User(
            email="l6_owner@example.com",
            username="l6_owner",
            hashed_password=get_password_hash("StrongPass!2026"),
            role="researcher",
            is_active=True,
        )
        intruder = User(
            email="l6_intruder@example.com",
            username="l6_intruder",
            hashed_password=get_password_hash("StrongPass!2026"),
            role="researcher",
            is_active=True,
        )
        db.add_all([owner, intruder])
        db.commit()
        db.refresh(owner)
        db.refresh(intruder)

        proj = Project(title="Traced RAG", research_topic="Observability", user_id=owner.id)
        db.add(proj)
        db.commit()
        db.refresh(proj)

        paper = Paper(project_id=proj.id, title="Observed RAG Paper", year=2025, ingestion_status="INDEXED")
        db.add(paper)
        db.commit()
        db.refresh(paper)

        txt = "Observed RAG achieves 95.0% citation faithfulness using RRF and Cross-Encoder reranking."
        embs = embedding_service.embed_documents([txt])
        db.add(
            DocumentChunk(
                paper_id=paper.id, project_id=proj.id, chunk_index=0,
                content=txt, section_name="Results", page_number=2, embedding=embs[0],
            )
        )
        db.commit()
        proj_id = proj.id
        owner_tok = create_access_token(subject=owner.id)
        intruder_tok = create_access_token(subject=intruder.id)
    finally:
        db.close()

    with patch(
        "app.api.routes.chat.llm_service.generate_grounded_answer",
        new=AsyncMock(return_value={"answer": "Observed RAG achieves 95.0% citation faithfulness [Source 1 — Page 2].", "provider": "mock"}),
    ):
        resp = client.post(
            "/api/v1/chat",
            json={"project_id": proj_id, "message": "What faithfulness did Observed RAG achieve?"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["rag_trace"] is not None
    assert body["rag_trace"]["strategy"] == "hybrid"
    assert "retrieval" in body["rag_trace"]["stage_latencies_ms"]
    assert "llm_synthesis" in body["rag_trace"]["stage_latencies_ms"]
    assert body["rag_trace"]["verification_passed"] is True

    # Owner can inspect traces; intruder is blocked
    tr_resp = client.get(
        f"/api/v1/chat/project/{proj_id}/traces",
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert tr_resp.status_code == 200
    assert len(tr_resp.json()["traces"]) == 1

    bad_tr = client.get(
        f"/api/v1/chat/project/{proj_id}/traces",
        headers={"Authorization": f"Bearer {intruder_tok}"},
    )
    assert bad_tr.status_code in (403, 404)

    # Graceful timeout handling on LLM synthesis stage
    with patch(
        "app.api.routes.chat.llm_service.generate_grounded_answer",
        new=AsyncMock(side_effect=asyncio.TimeoutError()),
    ):
        to_resp = client.post(
            "/api/v1/chat",
            json={"project_id": proj_id, "message": "Summarize Observed RAG."},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
    assert to_resp.status_code == 200
    to_body = to_resp.json()
    assert to_body["rag_trace"]["timed_out"] is True
    assert "timed out" in to_body["content"].lower()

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
from app.models.paper import Paper  # noqa: E402
from app.models.project import Project  # noqa: E402
from app.models.user import User  # noqa: E402
from app.rag.embeddings import embedding_service  # noqa: E402
from app.rag.query_intelligence import (  # noqa: E402
    entity_extractor,
    query_classifier,
    query_decomposer,
    query_intelligence_rewriter,
    query_planner,
)


@pytest.fixture()
def chat_l1_env():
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


def test_query_classifier_all_10_academic_intents():
    cases = [
        ("What accuracy did ResNet achieve in 2024?", None, "factual"),
        ("Explain how cross-encoder reranking works in RAG.", None, "conceptual"),
        ("Summarize the main contributions of this paper.", ["p-1"], "single_paper_summary"),
        ("Compare performance across multiple papers in my workspace.", None, "multi_paper_comparison"),
        ("Compare the methodologies between BM25 and dense Transformers.", None, "methodology_comparison"),
        ("What empirical limitations and threats to validity are reported?", None, "research_limitations"),
        ("Do any papers report contradictory or conflicting findings?", None, "contradiction_analysis"),
        ("What research gaps and open challenges remain unexplored?", None, "research_gap_identification"),
        ("Why do standard retrievers fail and how can multi-hop reasoning improve recall?", None, "multi_hop_reasoning"),
        ("Which page mentions DOI 10.1109/5.771073 and what references support it?", None, "citation_based"),
    ]
    for q, pids, expected_intent in cases:
        entities = entity_extractor.extract(q)
        intent, _, conf = query_classifier.classify(q, entities=entities, paper_ids=pids)
        assert intent == expected_intent, f"Expected {expected_intent} for '{q}', got {intent}"
        assert 0.0 <= conf <= 1.0


def test_entity_extractor_and_rewriter():
    q = 'Evaluate Transformer and BM25 on SQuAD in 2024 for DOI 10.1145/3292500.3330919 using F1 and "hybrid retrieval"'
    ent = entity_extractor.extract(q)
    assert "10.1145/3292500.3330919" in ent.dois
    assert 2024 in ent.years
    assert "transformer" in ent.methods_models
    assert "bm25" in ent.methods_models
    assert "squad" in ent.datasets
    assert "f1" in ent.metrics
    assert "hybrid retrieval" in ent.quoted_terms

    rewrites = query_intelligence_rewriter.rewrite(
        "What limitations exist in RAG?", intent="research_limitations"
    )
    assert rewrites[0] == "What limitations exist in RAG?"
    assert len(rewrites) >= 2


def test_query_decomposer_simple_vs_complex():
    # Simple query must NOT over-decompose
    simple_sq = query_decomposer.decompose_deterministic(
        "What dataset was used?",
        intent="factual",
        complexity="simple",
        entities=entity_extractor.extract("What dataset was used?"),
    )
    assert len(simple_sq) == 1

    # Complex multi-part query MUST decompose into 2+ traceable sub-queries
    complex_q = "What are the limitations of current RAG systems and how can multi-hop retrieval improve them?"
    complex_sq = query_decomposer.decompose_deterministic(
        complex_q,
        intent="multi_hop_reasoning",
        complexity="complex",
        entities=entity_extractor.extract(complex_q),
    )
    assert len(complex_sq) >= 2
    assert any("limitation" in sq.query.lower() for sq in complex_sq)
    assert any("multi-hop" in sq.query.lower() for sq in complex_sq)


def test_query_planner_async_and_chat_integration(chat_l1_env):
    client, SessionFactory = chat_l1_env
    db = SessionFactory()
    try:
        user = User(
            email="qplanner@example.com",
            username="qplanner",
            hashed_password=get_password_hash("StrongPass!2026"),
            role="researcher",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        proj = Project(title="RAG Intelligence", research_topic="Multi-Layer RAG", user_id=user.id)
        db.add(proj)
        db.commit()
        db.refresh(proj)

        paper = Paper(project_id=proj.id, title="Hybrid Multi-Hop RAG Study", year=2025, ingestion_status="INDEXED")
        db.add(paper)
        db.commit()
        db.refresh(paper)

        c1_txt = "Limitations of naive single-shot RAG include context fragmentation and missed multi-document links."
        c2_txt = "Multi-hop retrieval improves recall by issuing follow-up queries across linked evidence passages."
        embs = embedding_service.embed_documents([c1_txt, c2_txt])
        db.add(DocumentChunk(
            paper_id=paper.id, project_id=proj.id, chunk_index=0,
            content=c1_txt, section_name="Limitations", page_number=2, embedding=embs[0],
        ))
        db.add(DocumentChunk(
            paper_id=paper.id, project_id=proj.id, chunk_index=1,
            content=c2_txt, section_name="Methodology", page_number=5, embedding=embs[1],
        ))
        db.commit()
        proj_id = proj.id
        token = create_access_token(subject=user.id)
    finally:
        db.close()

    plan = asyncio.run(
        query_planner.plan(
            "What are the limitations of RAG systems and how can multi-hop retrieval improve them?"
        )
    )
    assert plan.complexity == "complex"
    assert len(plan.sub_queries) >= 2
    assert plan.recommended_strategy == "multi_hop"

    with patch(
        "app.api.routes.chat.llm_service.generate_grounded_answer",
        new=AsyncMock(return_value={"answer": "Multi-hop retrieval addresses single-shot fragmentation.", "provider": "mock"}),
    ):
        resp = client.post(
            "/api/v1/chat",
            json={
                "project_id": proj_id,
                "message": "What are the limitations of RAG systems and how can multi-hop retrieval improve them?",
            },
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert "Multi-hop retrieval" in body["content"]
    assert len(body["citations"]) >= 1

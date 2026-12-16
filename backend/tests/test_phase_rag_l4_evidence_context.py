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
from app.models.paper import Paper, PaperAnalysis  # noqa: E402
from app.models.project import Project  # noqa: E402
from app.models.user import User  # noqa: E402
from app.rag.context_compressor import context_compressor  # noqa: E402
from app.rag.embeddings import embedding_service  # noqa: E402
from app.rag.evidence_analyzer import evidence_analyzer  # noqa: E402
from app.rag.orchestrator import rag_orchestrator  # noqa: E402


@pytest.fixture()
def l4_env():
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


def test_evidence_analyzer_stances_counter_augmentation_and_matrix(l4_env):
    _, SessionFactory = l4_env
    db = SessionFactory()
    try:
        user = User(
            email="l4_ev@example.com",
            username="l4_ev",
            hashed_password=get_password_hash("StrongPass!2026"),
            role="researcher",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        proj = Project(title="Evidence Synthesis", research_topic="RAG Evaluation", user_id=user.id)
        db.add(proj)
        db.commit()
        db.refresh(proj)

        p1 = Paper(project_id=proj.id, title="Paper Support", year=2024, ingestion_status="INDEXED")
        p2 = Paper(project_id=proj.id, title="Paper Conflict", year=2025, ingestion_status="INDEXED")
        db.add_all([p1, p2])
        db.commit()
        db.refresh(p1)
        db.refresh(p2)

        c_sup = "Hybrid RAG achieves 91% Recall@10 on MS MARCO with BGE embeddings."
        c_ctr = "However, in contrast to prior claims, reranking fails to improve latency and underperforms BM25 on rare acronyms."
        c_lim = "A major limitation is computational overhead on long documents exceeding 4096 tokens."
        embs = embedding_service.embed_documents([c_sup, c_ctr, c_lim])

        ch1 = DocumentChunk(
            paper_id=p1.id, project_id=proj.id, chunk_index=0,
            content=c_sup, section_name="Results", page_number=5, embedding=embs[0],
        )
        ch2 = DocumentChunk(
            paper_id=p2.id, project_id=proj.id, chunk_index=0,
            content=c_ctr, section_name="Discussion", page_number=7, embedding=embs[1],
        )
        ch3 = DocumentChunk(
            paper_id=p2.id, project_id=proj.id, chunk_index=1,
            content=c_lim, section_name="Limitations", page_number=8, embedding=embs[2],
        )
        db.add_all([ch1, ch2, ch3])
        db.add(PaperAnalysis(
            paper_id=p1.id,
            project_id=proj.id,
            status="COMPLETED",
            is_active=True,
            extraction_data={
                "models_algorithms": {"status": "found", "items": ["BGE-small"], "evidence": []},
                "datasets": {"status": "found", "items": ["MS MARCO"], "evidence": []},
            },
        ))
        db.commit()
        db.refresh(ch1)

        initial_chunk = [{
            "id": ch1.id,
            "paper_id": p1.id,
            "content": c_sup,
            "section_name": "Results",
            "page_number": 5,
            "chunk_index": 0,
            "dense_score": 0.9,
            "paper": {"id": p1.id, "title": "Paper Support", "year": 2024},
        }]
        bundle = evidence_analyzer.analyze_and_augment(
            db=db,
            project_id=proj.id,
            query="Does Hybrid RAG consistently improve latency and recall on MS MARCO?",
            chunks=initial_chunk,
            intent="contradiction_analysis",
            needs_counter_evidence=True,
            retrieve_fn=rag_orchestrator.retrieve_context,
        )
        assert bundle["summary"]["counter_chunks_fetched"] >= 1
        assert bundle["summary"]["counter_evidence_count"] >= 1
        assert len(bundle["cross_paper_matrix"]) == 2

        # Scientific integrity: single-paper gap query warns against absence fallacy
        single_gap = evidence_analyzer.analyze_and_augment(
            db=db,
            project_id=proj.id,
            query="What research gaps exist?",
            chunks=initial_chunk,
            intent="research_gap_identification",
            needs_counter_evidence=False,
            retrieve_fn=None,
        )
        assert single_gap["absence_warning"] is not None
    finally:
        db.close()


def test_context_compressor_dedup_budget_and_metadata_preservation():
    raw_chunks = [
        {
            "id": "c1",
            "paper_id": "p1",
            "content": "Vision Transformer achieves 94.2% accuracy on PlantVillage dataset. " * 6,
            "section_name": "Results",
            "page_number": 4,
            "chunk_index": 2,
            "rerank_score": 0.92,
            "evidence_stance": "supporting",
            "paper": {"id": "p1", "title": "ViT Study", "year": 2025},
        },
        {
            "id": "c2",
            "paper_id": "p1",
            # Near duplicate of c1 (>0.80 Jaccard) with lower score -> should be deduplicated
            "content": "Vision Transformer achieves 94.2% accuracy on PlantVillage dataset. " * 5,
            "section_name": "Results",
            "page_number": 4,
            "chunk_index": 3,
            "rerank_score": 0.60,
            "evidence_stance": "supporting",
            "paper": {"id": "p1", "title": "ViT Study", "year": 2025},
        },
        {
            "id": "c3",
            "paper_id": "p2",
            "content": (
                "Background sentence about image classification history. " * 15
                + "However, ViT suffers high GPU memory overhead and underperforms CNN on small training sets."
            ),
            "section_name": "Limitations",
            "page_number": 9,
            "chunk_index": 7,
            "rerank_score": 0.85,
            "evidence_stance": "limitation",
            "paper": {"id": "p2", "title": "CNN vs ViT Benchmark", "year": 2024},
        },
    ]

    prepared = context_compressor.prepare_context(
        query="What is ViT accuracy and limitation on small training sets?",
        chunks=raw_chunks,
        provider="cloudflare",
        token_budget=450,
    )
    assert prepared["stats"]["original_count"] == 3
    assert prepared["stats"]["deduped_count"] == 2
    assert prepared["stats"]["estimated_tokens"] <= 460
    assert len(prepared["selected_chunks"]) >= 1
    ctx = prepared["compressed_context"]
    assert "=== Paper: ViT Study ===" in ctx
    assert "[Source 1 | Paper: ViT Study | Page 4 | Section: Results | Paragraph #3 | Type: supporting]" in ctx
    # Ensure source index 1-to-1 sync with selected_chunks
    for idx, ch in enumerate(prepared["selected_chunks"], start=1):
        assert ch["source_number"] == idx
        assert f"[Source {idx} |" in ctx


def test_chat_endpoint_passes_layer4_and_layer5_compressed_context(l4_env):
    client, SessionFactory = l4_env
    db = SessionFactory()
    try:
        user = User(
            email="l4_chat@example.com",
            username="l4_chat",
            hashed_password=get_password_hash("StrongPass!2026"),
            role="researcher",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        proj = Project(title="Compressed Chat", research_topic="Contradictions", user_id=user.id)
        db.add(proj)
        db.commit()
        db.refresh(proj)

        paper = Paper(project_id=proj.id, title="RAG Contradictions Paper", year=2025, ingestion_status="INDEXED")
        db.add(paper)
        db.commit()
        db.refresh(paper)

        txt = (
            "Dense retrieval improves semantic recall on open-domain queries. "
            "However, contradictory evidence shows sparse BM25 outperforms dense vectors on exact biomedical identifiers."
        )
        embs = embedding_service.embed_documents([txt])
        db.add(
            DocumentChunk(
                paper_id=paper.id,
                project_id=proj.id,
                chunk_index=0,
                content=txt,
                section_name="Discussion",
                page_number=6,
                embedding=embs[0],
            )
        )
        db.commit()
        proj_id = proj.id
        token = create_access_token(subject=user.id)
    finally:
        db.close()

    mock_gen = AsyncMock(
        return_value={"answer": "Contradictory findings show BM25 excels on exact identifiers [Source 1].", "provider": "mock"}
    )
    with patch("app.api.routes.chat.llm_service.generate_grounded_answer", new=mock_gen):
        resp = client.post(
            "/api/v1/chat",
            json={
                "project_id": proj_id,
                "message": "Are there contradictory findings between dense retrieval and BM25?",
            },
            headers={"Authorization": f"Bearer {token}"},
        )

    assert resp.status_code == 200
    assert mock_gen.called
    call_kwargs = mock_gen.call_args.kwargs
    assert call_kwargs.get("compressed_context")
    assert "=== Paper: RAG Contradictions Paper ===" in call_kwargs["compressed_context"]
    assert call_kwargs["evidence_summary"]["counter_evidence_count"] >= 1
    assert len(resp.json()["citations"]) >= 1

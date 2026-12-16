import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import fitz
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
from app.rag.orchestrator import rag_orchestrator  # noqa: E402
from app.rag.query_intelligence import query_planner  # noqa: E402
from app.rag.reranker import CrossEncoderReranker  # noqa: E402
from app.rag.routing import rag_router  # noqa: E402
from app.services.pdf_ingestion import pdf_ingestion_service  # noqa: E402


@pytest.fixture()
def l2_env():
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


def _build_academic_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (50, 60),
        "1. Introduction\n"
        "Dense vector retrieval captures semantic similarity across transformer benchmarks. "
        "Sparse lexical search handles rare acronyms and exact identifiers.\n\n"
        "2. Methodology\n"
        "We fuse dense embeddings and BM25 using Reciprocal Rank Fusion with k=60. "
        "A cross-encoder reranks top candidates before citation binding.\n",
        fontsize=11,
    )
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def test_rag_router_adaptive_execution_plans():
    factual_plan = asyncio.run(query_planner.plan("What F1 score did BERT achieve?"))
    factual_cfg = rag_router.select_execution_plan(factual_plan, user_selected_strategy="hybrid")
    assert factual_cfg["strategy"] == "hybrid"
    assert factual_cfg["use_hierarchical_parents"] is False

    summary_plan = asyncio.run(query_planner.plan("Summarize the main contributions of this paper.", paper_ids=["p1"]))
    summary_cfg = rag_router.select_execution_plan(summary_plan, user_selected_strategy="hybrid")
    assert summary_cfg["strategy"] == "hierarchical"
    assert summary_cfg["use_hierarchical_parents"] is True

    compare_plan = asyncio.run(
        query_planner.plan("Compare the datasets and evaluation metrics across multiple papers.")
    )
    compare_cfg = rag_router.select_execution_plan(compare_plan, user_selected_strategy="hybrid")
    assert compare_cfg["strategy"] == "multi_query"
    assert len(compare_cfg["queries"]) >= 2

    gap_plan = asyncio.run(
        query_planner.plan("What are the limitations of RAG systems and how can multi-hop retrieval improve them?")
    )
    gap_cfg = rag_router.select_execution_plan(gap_plan, user_selected_strategy="hybrid")
    assert gap_cfg["strategy"] == "multi_hop"
    assert len(gap_cfg["queries"]) >= 2
    assert gap_cfg["use_hierarchical_parents"] is True
    assert gap_cfg["use_graph"] is True

    dense_override = rag_router.select_execution_plan(compare_plan, user_selected_strategy="dense")
    assert dense_override["strategy"] == "dense"

    sparse_override = rag_router.select_execution_plan(compare_plan, user_selected_strategy="sparse")
    assert sparse_override["strategy"] == "bm25"


def test_ingestion_populates_chunk_parent_id_and_hierarchical_isolation(l2_env):
    _, SessionFactory = l2_env
    db = SessionFactory()
    try:
        user = User(
            email="l2_hier@example.com",
            username="l2_hier",
            hashed_password=get_password_hash("StrongPass!2026"),
            role="researcher",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        proj_a = Project(title="Project A", research_topic="Retrieval", user_id=user.id)
        proj_b = Project(title="Project B", research_topic="Secret Isolation", user_id=user.id)
        db.add_all([proj_a, proj_b])
        db.commit()
        db.refresh(proj_a)
        db.refresh(proj_b)

        paper_a = Paper(project_id=proj_a.id, title="Paper Alpha", year=2025, ingestion_status="PENDING")
        paper_b = Paper(project_id=proj_b.id, title="Paper Beta", year=2025, ingestion_status="INDEXED")
        db.add_all([paper_a, paper_b])
        db.commit()
        db.refresh(paper_a)
        db.refresh(paper_b)

        # Ingest real PDF into Project A
        pdf_bytes = _build_academic_pdf_bytes()
        chunk_count = asyncio.run(
            pdf_ingestion_service.process_and_index_document(
                db=db,
                paper=paper_a,
                file_bytes=pdf_bytes,
                file_type="pdf",
                auto_extract=False,
            )
        )
        assert chunk_count >= 1
        assert paper_a.ingestion_status == "INDEXED"

        a_sections = db.query(PaperSection).filter(PaperSection.paper_id == paper_a.id).all()
        a_chunks = db.query(DocumentChunk).filter(DocumentChunk.paper_id == paper_a.id).order_by(DocumentChunk.chunk_index).all()
        assert len(a_sections) >= 1
        assert len(a_chunks) >= 1
        sec_ids = {s.id for s in a_sections}
        assert all(c.parent_id in sec_ids for c in a_chunks)

        # Seed unrelated Project B section & chunk with overlapping words to verify strict isolation
        sec_b = PaperSection(
            paper_id=paper_b.id,
            section_name="Methodology",
            content="CONFIDENTIAL_PROJECT_B_PARENT_SECRET reciprocal rank fusion k=60 cross-encoder.",
            start_page=1,
            end_page=1,
        )
        db.add(sec_b)
        db.flush()
        emb_b = embedding_service.embed_documents(["CONFIDENTIAL_PROJECT_B_CHUNK reciprocal rank fusion"])[0]
        db.add(
            DocumentChunk(
                paper_id=paper_b.id,
                project_id=proj_b.id,
                parent_id=sec_b.id,
                chunk_index=0,
                content="CONFIDENTIAL_PROJECT_B_CHUNK reciprocal rank fusion",
                section_name="Methodology",
                page_number=1,
                embedding=emb_b,
            )
        )
        db.commit()

        # Run hierarchical retrieval strictly on Project A
        hier_results = rag_orchestrator.retrieve_context(
            db=db,
            project_id=proj_a.id,
            query="How does Reciprocal Rank Fusion rerank candidates?",
            strategy="hierarchical",
            top_k=3,
            include_parent_context=True,
        )
        assert len(hier_results) >= 1
        top = hier_results[0]
        assert top.get("parent_section_content")
        assert "llm_context_snippet" in top
        assert "[Document Section:" in top["llm_context_snippet"]
        # Ensure strict tenant/project isolation
        serialized = str(hier_results)
        assert "CONFIDENTIAL_PROJECT_B" not in serialized
    finally:
        db.close()


def test_multi_query_dedup_and_reranker_pool_slicing(l2_env):
    _, SessionFactory = l2_env
    db = SessionFactory()
    try:
        user = User(
            email="l2_multi@example.com",
            username="l2_multi",
            hashed_password=get_password_hash("StrongPass!2026"),
            role="researcher",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        proj = Project(title="Multi Query Lab", research_topic="RAG", user_id=user.id)
        db.add(proj)
        db.commit()
        db.refresh(proj)

        paper = Paper(project_id=proj.id, title="RAG Benchmarks", year=2025, ingestion_status="INDEXED")
        db.add(paper)
        db.commit()
        db.refresh(paper)

        texts = [
            "BM25 excels at exact biomedical entity matching and acronym recall.",
            "Dense BGE embeddings capture semantic paraphrases across datasets.",
            "Evaluation metrics include Recall@10, MRR@10, and NDCG@10 on BEIR.",
            "Cross-encoder reranking scores query-passage pairs jointly for precision.",
        ]
        embs = embedding_service.embed_documents(texts)
        for idx, txt in enumerate(texts):
            db.add(
                DocumentChunk(
                    paper_id=paper.id,
                    project_id=proj.id,
                    chunk_index=idx,
                    content=txt,
                    section_name="Results" if idx == 2 else "Methodology",
                    page_number=idx + 1,
                    embedding=embs[idx],
                )
            )
        db.commit()

        results = rag_orchestrator.retrieve_context(
            db=db,
            project_id=proj.id,
            query="Compare BM25 and Recall@10 metrics",
            strategy="multi_query",
            queries=[
                "BM25 exact acronym matching",
                "Recall@10 MRR@10 NDCG@10 evaluation metrics",
            ],
            initial_top_k=6,
            rerank_top_n=4,
            top_k=3,
        )
        assert len(results) == 3
        ids = [r["id"] for r in results]
        assert len(ids) == len(set(ids))
        assert all("matched_sub_queries" in r for r in results)

        # Verify rerank_top_n slices candidate pool cleanly while preserving metadata
        local_reranker = CrossEncoderReranker()
        local_reranker._model = False
        mock_candidates = [
            {"id": f"c{i}", "content": f"passage {i} transformer metric", "page_number": i + 1, "section_name": "Results", "paper": {"title": "P"}}
            for i in range(6)
        ]
        sliced = local_reranker.rerank(
            query="passage 5 transformer",
            chunks=mock_candidates,
            rerank_top_n=2,
            top_k=2,
        )
        assert len(sliced) == 2
        assert {c["id"] for c in sliced} == {"c0", "c1"}
        assert all("page_number" in c and "section_name" in c and "rerank_score" in c for c in sliced)
    finally:
        db.close()


def test_chat_endpoint_executes_phase2_hierarchical_and_multi_query(l2_env):
    client, SessionFactory = l2_env
    db = SessionFactory()
    try:
        user = User(
            email="l2_chat@example.com",
            username="l2_chat",
            hashed_password=get_password_hash("StrongPass!2026"),
            role="researcher",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        proj = Project(title="EndToEnd Phase 2", research_topic="Academic RAG", user_id=user.id)
        db.add(proj)
        db.commit()
        db.refresh(proj)

        paper = Paper(project_id=proj.id, title="Adaptive RAG Paper", year=2025, ingestion_status="PENDING")
        db.add(paper)
        db.commit()
        db.refresh(paper)

        chunk_count = asyncio.run(
            pdf_ingestion_service.process_and_index_document(
                db=db,
                paper=paper,
                file_bytes=_build_academic_pdf_bytes(),
                file_type="pdf",
                auto_extract=False,
            )
        )
        assert chunk_count >= 1
        proj_id = proj.id
        paper_id = paper.id
        token = create_access_token(subject=user.id)
    finally:
        db.close()

    with patch(
        "app.api.routes.chat.llm_service.generate_grounded_answer",
        new=AsyncMock(return_value={"answer": "Reciprocal Rank Fusion combines dense and sparse retrieval.", "provider": "mock"}),
    ):
        resp_summary = client.post(
            "/api/v1/chat",
            json={
                "project_id": proj_id,
                "paper_ids": [paper_id],
                "message": "Summarize the main methodology of this paper.",
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        resp_compare = client.post(
            "/api/v1/chat",
            json={
                "project_id": proj_id,
                "message": "Compare dense vector retrieval versus sparse lexical search.",
            },
            headers={"Authorization": f"Bearer {token}"},
        )

    assert resp_summary.status_code == 200
    assert len(resp_summary.json()["citations"]) >= 1

    assert resp_compare.status_code == 200
    assert len(resp_compare.json()["citations"]) >= 1

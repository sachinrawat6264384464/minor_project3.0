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
from app.rag.answer_verifier import answer_verifier  # noqa: E402
from app.rag.embeddings import embedding_service  # noqa: E402
from app.services.llm_service import LLMService  # noqa: E402


@pytest.fixture()
def l5_env():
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


def test_answer_verifier_detects_hallucinations_numbers_and_bad_citations():
    chunks = [
        {
            "id": "c1",
            "paper_id": "p1",
            "page_number": 4,
            "section_name": "Results",
            "content": "Vision Transformer achieved 88.5% accuracy on PlantVillage using cosine decay.",
            "paper": {"id": "p1", "title": "ViT Plant Study"},
        }
    ]

    # 1. Valid grounded answer passes cleanly
    clean = "Vision Transformer achieved 88.5% accuracy on PlantVillage with cosine decay [Source 1 — Page 4, Section: Results]."
    rep_ok = answer_verifier.verify_answer(clean, "What accuracy did ViT get?", chunks)
    assert rep_ok["passed"] is True
    assert rep_ok["faithfulness_score"] == 1.0
    assert rep_ok["fabricated_sources"] == []

    # 2. Fabricated citation + hallucinated metric + wrong page number fails & gets sanitized
    bad = (
        "Vision Transformer achieved 99.4% accuracy on ImageNet [Source 1 — Page 42]. "
        "QuantumNet outperformed all baselines [Source 99]."
    )
    rep_bad = answer_verifier.verify_answer(bad, "What accuracy did ViT get?", chunks)
    assert rep_bad["passed"] is False
    assert rep_bad["needs_retry"] is True
    assert 99 in rep_bad["fabricated_sources"]
    assert rep_bad["page_mismatches"][0]["actual_page"] == 4
    assert any(u["reason"] == "unsupported_numeric_claim" for u in rep_bad["unsupported_claims"])
    assert any(u["reason"] == "fabricated_citation_reference" for u in rep_bad["unsupported_claims"])

    sanitized = answer_verifier.sanitize_answer(bad, rep_bad, chunks)
    assert "[Source 99]" not in sanitized
    assert "[Unverified Reference Removed]" in sanitized
    assert "Page 4]" in sanitized
    assert "Verification Note:" in sanitized


def test_layer6_structured_prompt_and_strict_retry_flag():
    svc = LLMService()
    svc.cloudflare_account_id = "acct-test"
    svc.cloudflare_api_token = "tok-test"
    captured = {}

    async def fake_cf(system_prompt, user_prompt, max_tokens=1600):
        captured["system_prompt"] = system_prompt
        captured["user_prompt"] = user_prompt
        return "### Direct Answer\nHybrid RAG achieves 88.5% Recall@10 [Source 1]."

    with patch.object(svc, "_call_cloudflare", side_effect=fake_cf):
        res = asyncio.run(
            svc.generate_grounded_answer(
                query="Compare Hybrid RAG vs Dense retrieval on Recall@10.",
                retrieved_passages=[
                    {
                        "id": "c1",
                        "paper_id": "p1",
                        "page_number": 3,
                        "section_name": "Results",
                        "content": "Hybrid RAG achieves 88.5% Recall@10.",
                        "paper": {"title": "Hybrid Benchmark"},
                    }
                ],
                provider_override="cloudflare",
                query_intent="multi_paper_comparison",
                strict_verification_retry=True,
            )
        )
    assert "LAYER 6 STRUCTURED SYNTHESIS" in captured["system_prompt"]
    assert "STRICT VERIFICATION MODE" in captured["system_prompt"]
    assert "Hybrid RAG achieves 88.5%" in res["answer"]


def test_chat_endpoint_layer7_bounded_retry_and_sanitization(l5_env):
    client, SessionFactory = l5_env
    db = SessionFactory()
    try:
        user = User(
            email="l5_verify@example.com",
            username="l5_verify",
            hashed_password=get_password_hash("StrongPass!2026"),
            role="researcher",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        proj = Project(title="Verification Project", research_topic="Faithfulness", user_id=user.id)
        db.add(proj)
        db.commit()
        db.refresh(proj)

        paper = Paper(project_id=proj.id, title="Verified RAG Study", year=2025, ingestion_status="INDEXED")
        db.add(paper)
        db.commit()
        db.refresh(paper)

        txt = "Verified RAG improves citation faithfulness to 92.0% on HotpotQA using Cross-Encoder reranking."
        embs = embedding_service.embed_documents([txt])
        db.add(
            DocumentChunk(
                paper_id=paper.id,
                project_id=proj.id,
                chunk_index=0,
                content=txt,
                section_name="Results",
                page_number=3,
                embedding=embs[0],
            )
        )
        db.commit()
        proj_id = proj.id
        token = create_access_token(subject=user.id)
    finally:
        db.close()

    # Case A: First pass hallucinates [Source 8] and 99.9%; bounded retry fixes it
    side_effects = [
        {"answer": "Verified RAG hits 99.9% faithfulness [Source 8 — Page 12].", "provider": "cloudflare"},
        {"answer": "Verified RAG improves citation faithfulness to 92.0% on HotpotQA [Source 1 — Page 3].", "provider": "cloudflare"},
    ]
    with patch("app.api.routes.chat.llm_service.generate_grounded_answer", new=AsyncMock(side_effect=side_effects)) as mocked_llm:
        resp = client.post(
            "/api/v1/chat",
            json={"project_id": proj_id, "message": "What faithfulness did Verified RAG achieve on HotpotQA?"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 200
    assert mocked_llm.call_count == 2
    assert mocked_llm.call_args_list[1].kwargs["strict_verification_retry"] is True
    body = resp.json()
    assert body["verification"]["passed"] is True
    assert "92.0%" in body["content"]

    # Case B: Both attempts retain fabricated [Source 99] & wrong Page 77 -> bounded at 2 calls and sanitized
    persistent_bad = [
        {"answer": "Verified RAG improves citation faithfulness [Source 1 — Page 77] and cites [Source 99].", "provider": "cloudflare"},
        {"answer": "Verified RAG improves citation faithfulness [Source 1 — Page 77] and cites [Source 99].", "provider": "cloudflare"},
    ]
    with patch("app.api.routes.chat.llm_service.generate_grounded_answer", new=AsyncMock(side_effect=persistent_bad)) as mocked_bad:
        resp_bad = client.post(
            "/api/v1/chat",
            json={"project_id": proj_id, "message": "What does Verified RAG say about faithfulness?"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp_bad.status_code == 200
    assert mocked_bad.call_count == 2
    bad_body = resp_bad.json()
    assert "[Source 99]" not in bad_body["content"]
    assert "Page 3]" in bad_body["content"]
    assert "Verification Note:" in bad_body["content"]
    assert bad_body["verification"]["passed"] is False


def test_hinglish_metadata_page_count_passes_cleanly_without_false_note(l5_env):
    client, SessionFactory = l5_env
    db = SessionFactory()
    try:
        user = User(
            email="l5_hinglish@example.com",
            username="l5_hinglish",
            hashed_password=get_password_hash("StrongPass!2026"),
            role="researcher",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        proj = Project(title="Hinglish Catalog Test", research_topic="Autonomous Agents", user_id=user.id)
        db.add(proj)
        db.commit()
        db.refresh(proj)

        paper = Paper(project_id=proj.id, title="From Zero to Evolved", year=2026, ingestion_status="INDEXED")
        db.add(paper)
        db.commit()
        db.refresh(paper)

        txt = "Future research directions include human-AI collaborative model development and agent scaling."
        embs = embedding_service.embed_documents([txt])
        db.add(
            DocumentChunk(
                paper_id=paper.id,
                project_id=proj.id,
                chunk_index=0,
                content=txt,
                section_name="Discussion",
                page_number=40,
                embedding=embs[0],
            )
        )
        db.commit()
        proj_id = proj.id
        token = create_access_token(subject=user.id)
    finally:
        db.close()

    hinglish_reply = (
        "### Paper ki Future Directions aur Page Count\n\n"
        "- **Page Count:** Is paper mein **40** indexed pages hain.\n"
        "- **Future Directions:** Authors ne human-AI collaborative model development aur agent scaling suggest ki hai [Source 1 — Page 40]."
    )
    mock_gen = AsyncMock(return_value={"answer": hinglish_reply, "provider": "cloudflare"})
    with patch("app.api.routes.chat.llm_service.generate_grounded_answer", new=mock_gen):
        resp = client.post(
            "/api/v1/chat",
            json={"project_id": proj_id, "message": "e paper me kitne pages he aur future directions kya hain?"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert resp.status_code == 200
    assert mock_gen.call_count == 1
    assert "Page Count: 40" in mock_gen.call_args.kwargs.get("workspace_catalog", "")
    body = resp.json()
    assert body["verification"]["passed"] is True
    assert "Verification Note:" not in body["content"]
    assert "40" in body["content"]


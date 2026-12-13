import os
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.db.session import Base, get_db
from app.core.config import Settings, settings
from app.models.user import User
from app.models.project import Project
from app.models.paper import Paper
from app.models.chat import Conversation
from app.models.gap import ResearchGapAnalysis
from app.models.report import Report
from app.services.llm_service import llm_service
from app.rag.embeddings import embedding_service
import app.main as main_module
import app.db.init_db as init_db_module
import app.db.session as db_session_module


@pytest.fixture(scope="module")
def isolated_env():
    """
    Sets up an isolated SQLite in-memory database shared across request and background tasks
    for safe security, IDOR, and background-session testing without modifying Neon production data.
    """
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    # Save originals
    orig_get_db = app.dependency_overrides.get(get_db)
    orig_session_local = db_session_module.SessionLocal
    orig_main_session_local = main_module.SessionLocal
    orig_engine = db_session_module.engine
    orig_init_engine = init_db_module.engine
    orig_demo_mode = settings.DEMO_MODE
    orig_db_url = settings.DATABASE_URL
    orig_emb_model = embedding_service._model
    orig_openai_key = llm_service.openai_api_key

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    db_session_module.SessionLocal = TestingSessionLocal
    main_module.SessionLocal = TestingSessionLocal
    db_session_module.engine = test_engine
    init_db_module.engine = test_engine
    settings.DEMO_MODE = False
    settings.DATABASE_URL = "sqlite://"
    # Keep unit tests fast and deterministic without outbound HF/OpenAI network calls
    embedding_service._model = False
    llm_service.openai_api_key = None

    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, TestingSessionLocal

    # Restore originals
    if orig_get_db is not None:
        app.dependency_overrides[get_db] = orig_get_db
    else:
        app.dependency_overrides.pop(get_db, None)
    db_session_module.SessionLocal = orig_session_local
    main_module.SessionLocal = orig_main_session_local
    db_session_module.engine = orig_engine
    init_db_module.engine = orig_init_engine
    settings.DEMO_MODE = orig_demo_mode
    settings.DATABASE_URL = orig_db_url
    embedding_service._model = orig_emb_model
    llm_service.openai_api_key = orig_openai_key
    Base.metadata.drop_all(bind=test_engine)


def _register_user(client: TestClient, email: str, password: str = "SecurePass!2026"):
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": email.split("@")[0]},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    return data["access_token"], data["user"]["id"]


def test_production_config_rejects_insecure_defaults():
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(ENVIRONMENT="production", SECRET_KEY="default_secret_key_change_in_production_12345")

    with pytest.raises(ValueError, match="DEMO_MODE"):
        Settings(ENVIRONMENT="production", DEMO_MODE=True, SECRET_KEY="a" * 40)

    with pytest.raises(ValueError, match="CORS"):
        Settings(ENVIRONMENT="production", BACKEND_CORS_ORIGINS=["*"], SECRET_KEY="a" * 40)


def test_unauthenticated_access_blocked_by_default(isolated_env):
    client, _ = isolated_env
    protected_calls = [
        ("GET", "/api/v1/auth/me", None),
        ("GET", "/api/v1/projects", None),
        ("POST", "/api/v1/projects", {"title": "P", "research_topic": "T"}),
        ("POST", "/api/v1/chat", {"project_id": "x", "message": "hi"}),
        ("POST", "/api/v1/chat/assistant", {"message": "hi"}),
        ("GET", "/api/v1/chat/providers", None),
        ("GET", "/api/v1/graph/project/x", None),
        ("GET", "/api/v1/reports/project/x", None),
        ("GET", "/api/v1/research-gaps/project/x", None),
        ("POST", "/api/v1/novelty/check", {"project_id": "x", "proposed_title": "t", "proposed_abstract": "a"}),
    ]
    for method, path, payload in protected_calls:
        r = client.request(method, path, json=payload)
        assert r.status_code == 401, f"{method} {path} should return 401 without token, got {r.status_code}"

        # Invalid Bearer token must also fail with 401
        r_bad = client.request(method, path, json=payload, headers={"Authorization": "Bearer invalid.jwt.token"})
        assert r_bad.status_code == 401, f"{method} {path} accepted invalid token!"


def test_explicit_demo_mode_only_allows_no_token_fallback(isolated_env):
    client, _ = isolated_env
    orig = settings.DEMO_MODE
    try:
        settings.DEMO_MODE = True
        r_demo = client.get("/api/v1/auth/me")
        assert r_demo.status_code == 200
        assert r_demo.json()["email"] == "scholar@example.com"

        # Invalid token must still be rejected even when DEMO_MODE is True
        r_bad = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer invalid.token"})
        assert r_bad.status_code == 401
    finally:
        settings.DEMO_MODE = orig


def test_tenant_isolation_and_idor_prevention(isolated_env):
    client, TestingSessionLocal = isolated_env

    token_a, user_a_id = _register_user(client, f"alice_{uuid.uuid4().hex[:6]}@lab.edu")
    token_b, user_b_id = _register_user(client, f"bob_{uuid.uuid4().hex[:6]}@lab.edu")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # User A creates Project A
    proj_a_resp = client.post(
        "/api/v1/projects",
        headers=headers_a,
        json={"title": "Alice Secret Project", "research_topic": "Hybrid RAG", "primary_question": "Q?"},
    )
    assert proj_a_resp.status_code == 200
    proj_a_id = proj_a_resp.json()["id"]

    # User B creates Project B
    proj_b_resp = client.post(
        "/api/v1/projects",
        headers=headers_b,
        json={"title": "Bob Project", "research_topic": "Vision"},
    )
    assert proj_b_resp.status_code == 200
    proj_b_id = proj_b_resp.json()["id"]

    # User A adds Paper A, runs gap analysis, report, and chat conversation
    paper_a_resp = client.post(
        "/api/v1/papers",
        headers=headers_a,
        json={"project_id": proj_a_id, "title": "Alice Confidential Study", "abstract": "Hybrid dense sparse retrieval"},
    )
    assert paper_a_resp.status_code == 200
    paper_a_id = paper_a_resp.json()["id"]

    report_a_resp = client.post(
        "/api/v1/reports",
        headers=headers_a,
        json={"project_id": proj_a_id, "title": "Alice Report"},
    )
    assert report_a_resp.status_code == 200
    report_a_id = report_a_resp.json()["id"]

    gap_a_resp = client.post(
        "/api/v1/research-gaps/analyze",
        headers=headers_a,
        json={"project_id": proj_a_id, "topic": "Hybrid RAG"},
    )
    assert gap_a_resp.status_code == 200
    gap_a_id = gap_a_resp.json()["id"]

    gap_status = client.get(f"/api/v1/research-gaps/{gap_a_id}", headers=headers_a)
    assert gap_status.status_code == 200
    assert gap_status.json()["status"] == "COMPLETED"

    chat_a_resp = client.post(
        "/api/v1/chat",
        headers=headers_a,
        json={"project_id": proj_a_id, "message": "Summarize"},
    )
    assert chat_a_resp.status_code == 200
    conv_a_id = chat_a_resp.json()["conversation_id"]

    # User B tries IDOR access across ALL User A resources -> must be rejected (404)
    idor_checks = [
        ("GET", f"/api/v1/projects/{proj_a_id}", None),
        ("PATCH", f"/api/v1/projects/{proj_a_id}", {"title": "Hacked"}),
        ("DELETE", f"/api/v1/projects/{proj_a_id}", None),
        ("POST", f"/api/v1/projects/{proj_a_id}/share", {}),
        ("GET", f"/api/v1/projects/{proj_a_id}/collaborators", None),
        ("GET", f"/api/v1/papers/project/{proj_a_id}", None),
        ("GET", f"/api/v1/papers/{paper_a_id}/bibtex", None),
        ("POST", "/api/v1/papers/batch-process", {"project_id": proj_a_id, "papers": [{"title": "Injected"}]}),
        ("POST", "/api/v1/papers", {"project_id": proj_a_id, "title": "Injected"}),
        ("POST", "/api/v1/chat", {"project_id": proj_a_id, "message": "Steal context"}),
        ("POST", "/api/v1/chat", {"project_id": proj_b_id, "conversation_id": conv_a_id, "message": "Cross conv"}),
        ("POST", "/api/v1/chat/assistant", {"project_id": proj_a_id, "message": "Steal context"}),
        ("GET", f"/api/v1/chat/conversations/{conv_a_id}", None),
        ("POST", "/api/v1/compare", {"project_id": proj_a_id, "paper_ids": [paper_a_id]}),
        ("POST", "/api/v1/research-gaps/analyze", {"project_id": proj_a_id, "topic": "Leak"}),
        ("GET", f"/api/v1/research-gaps/{gap_a_id}", None),
        ("GET", f"/api/v1/research-gaps/project/{proj_a_id}", None),
        ("GET", f"/api/v1/graph/project/{proj_a_id}", None),
        ("POST", "/api/v1/novelty/check", {"project_id": proj_a_id, "proposed_title": "T", "proposed_abstract": "A"}),
        ("POST", "/api/v1/reports", {"project_id": proj_a_id, "title": "Steal"}),
        ("GET", f"/api/v1/reports/project/{proj_a_id}", None),
        ("GET", f"/api/v1/reports/{report_a_id}", None),
        ("GET", f"/api/v1/reports/{report_a_id}/download", None),
        ("GET", f"/api/v1/reports/project/{proj_a_id}/latex", None),
        ("GET", f"/api/v1/reports/project/{proj_a_id}/download-latex", None),
        ("GET", f"/api/v1/reports/project/{proj_a_id}/podcast-script", None),
        ("GET", f"/api/v1/trends/project/{proj_a_id}", None),
    ]
    for method, path, payload in idor_checks:
        r = client.request(method, path, headers=headers_b, json=payload)
        assert r.status_code == 404, f"IDOR leak! Bob accessed {method} {path} and got {r.status_code}"

    # User B passing Alice's paper_id inside Bob's project /compare must return 0 papers
    cmp_cross = client.post(
        "/api/v1/compare",
        headers=headers_b,
        json={"project_id": proj_b_id, "paper_ids": [paper_a_id]},
    )
    assert cmp_cross.status_code == 200
    assert cmp_cross.json() == []


def test_llm_provider_isolation_across_concurrent_users(isolated_env):
    client, _ = isolated_env
    token_a, _ = _register_user(client, f"prov_a_{uuid.uuid4().hex[:6]}@lab.edu")
    token_b, _ = _register_user(client, f"prov_b_{uuid.uuid4().hex[:6]}@lab.edu")

    default_provider = llm_service.provider

    # User A switches to groq
    r_switch = client.post(
        "/api/v1/chat/provider/switch",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"provider": "groq"},
    )
    assert r_switch.status_code == 200
    assert r_switch.json()["active_provider"] == "groq"

    # Global read-only provider must NOT change
    assert llm_service.provider == default_provider

    # User B's provider must NOT be polluted by User A
    r_b = client.get("/api/v1/chat/providers", headers={"Authorization": f"Bearer {token_b}"})
    assert r_b.status_code == 200
    assert r_b.json()["active_provider"] == default_provider


def test_background_pdf_upload_and_hybrid_rag_chat(isolated_env):
    client, TestingSessionLocal = isolated_env
    token, _ = _register_user(client, f"rag_user_{uuid.uuid4().hex[:6]}@lab.edu")
    headers = {"Authorization": f"Bearer {token}"}

    proj_resp = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"title": "PDF Ingestion Test", "research_topic": "Hybrid RAG"},
    )
    assert proj_resp.status_code == 200
    proj_id = proj_resp.json()["id"]

    # Create a real minimal valid PDF in memory via PyMuPDF
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "Abstract\nThis study evaluates HNSW vector indexing and BM25 fusion.\n\n"
        "Limitations\nMemory consumption increases under high concurrency without connection pooling.",
    )
    pdf_bytes = doc.tobytes()
    doc.close()

    # Uploading without auth must fail with 401
    unauth_up = client.post(
        "/api/v1/papers/upload",
        data={"project_id": proj_id},
        files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
    )
    assert unauth_up.status_code == 401

    # Non-PDF extension must fail with 400
    bad_ext = client.post(
        "/api/v1/papers/upload",
        headers=headers,
        data={"project_id": proj_id},
        files={"file": ("notes.txt", pdf_bytes, "text/plain")},
    )
    assert bad_ext.status_code == 400

    # Spoofed .pdf without %PDF signature must fail with 400
    bad_sig = client.post(
        "/api/v1/papers/upload",
        headers=headers,
        data={"project_id": proj_id},
        files={"file": ("spoofed.pdf", b"NOT_A_PDF_HEADER", "application/pdf")},
    )
    assert bad_sig.status_code == 400

    # Oversized upload exceeding MAX_UPLOAD_SIZE_MB must fail with 413
    orig_max_mb = settings.MAX_UPLOAD_SIZE_MB
    try:
        settings.MAX_UPLOAD_SIZE_MB = 0
        oversized = client.post(
            "/api/v1/papers/upload",
            headers=headers,
            data={"project_id": proj_id},
            files={"file": ("big.pdf", pdf_bytes, "application/pdf")},
        )
        assert oversized.status_code == 413
    finally:
        settings.MAX_UPLOAD_SIZE_MB = orig_max_mb

    # Authenticated upload (BackgroundTasks completes with independent DB session)
    up_resp = client.post(
        "/api/v1/papers/upload",
        headers=headers,
        data={"project_id": proj_id},
        files={"file": ("sample_rag.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_resp.status_code == 200, up_resp.text
    paper_id = up_resp.json()["id"]

    # Verify background task succeeded in fresh session
    local_path = None
    verify_db = TestingSessionLocal()
    try:
        paper_row = verify_db.query(Paper).filter(Paper.id == paper_id).first()
        assert paper_row is not None
        assert paper_row.ingestion_status == "INDEXED"
        local_path = paper_row.local_file_path
    finally:
        verify_db.close()

    try:
        # Verify Hybrid RAG Chat retrieves the uploaded chunk and generates grounded citations
        chat_resp = client.post(
            "/api/v1/chat",
            headers=headers,
            json={
                "project_id": proj_id,
                "message": "What limitations are reported for memory consumption?",
                "strategy": "hybrid",
            },
        )
        assert chat_resp.status_code == 200, chat_resp.text
        chat_data = chat_resp.json()
        assert len(chat_data["citations"]) >= 1
        assert "sample rag" in chat_data["citations"][0]["title"].lower()
    finally:
        if local_path and os.path.exists(local_path):
            os.remove(local_path)

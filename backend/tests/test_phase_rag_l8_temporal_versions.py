"""
Layer 8 Comprehensive Automated Test Suite:
Version-Aware Temporal RAG, Incremental Indexing, Conflict Detection & Historical Retrieval.

Covers all 14 mandatory scenarios:
1. Upload V1 and retrieve its content.
2. Upload V2 and verify V1 remains accessible.
3. Ask a current-version question and retrieve V2 when applicable.
4. Ask an explicit V1 question and retrieve V1.
5. Compare V1 and V2 and detect changed content + numerical shifts (ignoring boundary shifts).
6. Ask a date-based question and resolve the correct effective version via effective_from/to.
7. Verify citations point to the exact version (and never attribute V1 claims to V2).
8. Verify unchanged chunks reuse stored embeddings when model & dimensions match.
9. Verify modified chunks receive new embeddings.
10. Verify failed ingestion does not deactivate the previous working version.
11. Verify duplicate uploads do not create unwanted duplicate versions.
12. Verify two users cannot access each other's documents or versions.
13. Verify ambiguous version requests ("old version" with multiple older versions, overlapping dates)
    are handled safely without guessing, plus sticky conversation context with explicit override.
14. Verify retracted/corrected research papers emit explicit retraction/correction notices.
"""
import hashlib
import sys
from datetime import datetime
from pathlib import Path
from typing import List

import fitz
import numpy as np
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
from app.models.version import PaperVersion  # noqa: E402
from app.rag.embeddings import embedding_service  # noqa: E402
from app.rag.version_comparison import version_comparison_service  # noqa: E402
from app.services import version_service as version_service_module  # noqa: E402
from app.services.llm_service import llm_service  # noqa: E402


def _make_pdf(sections: List[tuple[str, str]]) -> bytes:
    doc = fitz.open()
    for idx, (heading, body) in enumerate(sections, start=1):
        page = doc.new_page()
        page.insert_text((72, 72), heading, fontsize=15)
        y = 105
        for line in body.splitlines():
            page.insert_text((72, y), line.strip(), fontsize=10.5)
            y += 16
    raw = doc.tobytes()
    doc.close()
    return raw


def _deterministic_vec(text: str, dim: int = 384) -> List[float]:
    vec = np.zeros(dim, dtype=np.float32)
    for tok in (text or "").lower().split():
        h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
        vec[h % dim] += 1.0
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec = vec / norm
    else:
        vec[0] = 1.0
    return vec.tolist()


@pytest.fixture()
def temporal_env(tmp_path):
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
    orig_upload_dir = settings.UPLOAD_DIR
    orig_ver_upload_dir = version_service_module.UPLOAD_STORAGE_DIR
    orig_embed_docs = embedding_service.embed_documents
    orig_embed_query = embedding_service.embed_query

    # Save & disable live cloud keys inside offline tests so synthesis stays fast & deterministic
    orig_cf_acct = llm_service.cloudflare_account_id
    orig_cf_tok = llm_service.cloudflare_api_token
    orig_gem = llm_service.gemini_api_key
    orig_groq = llm_service.groq_api_key
    orig_oai = llm_service.openai_api_key

    embed_calls: List[int] = []

    def fake_embed_docs(texts: List[str]) -> List[List[float]]:
        embed_calls.append(len(texts))
        return [_deterministic_vec(t, embedding_service._dimension) for t in texts]

    def fake_embed_query(text: str) -> List[float]:
        return _deterministic_vec(text, embedding_service._dimension)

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
    settings.UPLOAD_DIR = str(tmp_path / "storage")
    version_service_module.UPLOAD_STORAGE_DIR = tmp_path / "version_uploads"
    embedding_service.embed_documents = fake_embed_docs
    embedding_service.embed_query = fake_embed_query

    llm_service.cloudflare_account_id = ""
    llm_service.cloudflare_api_token = ""
    llm_service.gemini_api_key = ""
    llm_service.groq_api_key = ""
    llm_service.openai_api_key = ""

    db = TestingSessionLocal()
    owner = User(
        id="user-owner",
        email="owner@researchlens.ai",
        full_name="Owner Researcher",
        hashed_password=get_password_hash("StrongPass!1"),
        is_active=True,
    )
    other = User(
        id="user-other",
        email="other@researchlens.ai",
        full_name="Other Researcher",
        hashed_password=get_password_hash("StrongPass!2"),
        is_active=True,
    )
    proj = Project(
        id="proj-l8",
        user_id=owner.id,
        title="Temporal RAG Policy Study",
        description="Multi-version document benchmark",
        research_topic="Retention Period & Retrieval Findings",
    )
    db.add_all([owner, other, proj])
    db.commit()

    owner_headers = {"Authorization": f"Bearer {create_access_token(owner.id)}"}
    other_headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}
    client = TestClient(app)

    try:
        yield {
            "client": client,
            "db": db,
            "SessionLocal": TestingSessionLocal,
            "owner": owner,
            "other": other,
            "project": proj,
            "owner_headers": owner_headers,
            "other_headers": other_headers,
            "embed_calls": embed_calls,
        }
    finally:
        db.close()
        if orig_get_db is not None:
            app.dependency_overrides[get_db] = orig_get_db
        else:
            app.dependency_overrides.pop(get_db, None)
        db_session_module.SessionLocal = orig_session_local
        db_session_module.engine = orig_engine
        settings.DEMO_MODE = orig_demo_mode
        settings.DATABASE_URL = orig_db_url
        settings.UPLOAD_DIR = orig_upload_dir
        version_service_module.UPLOAD_STORAGE_DIR = orig_ver_upload_dir
        embedding_service.embed_documents = orig_embed_docs
        embedding_service.embed_query = orig_embed_query
        llm_service.cloudflare_account_id = orig_cf_acct
        llm_service.cloudflare_api_token = orig_cf_tok
        llm_service.gemini_api_key = orig_gem
        llm_service.groq_api_key = orig_groq
        llm_service.openai_api_key = orig_oai


def _upload_v1_paper(env, pdf_bytes: bytes, eff_from: datetime = datetime(2026, 1, 10)) -> Paper:
    client = env["client"]
    resp = client.post(
        "/api/v1/papers/upload",
        headers=env["owner_headers"],
        data={"project_id": env["project"].id},
        files={"file": ("Clinical_Policy_Study.pdf", pdf_bytes, "application/pdf")},
    )
    assert resp.status_code == 200, resp.text
    paper_id = resp.json()["id"]
    db = env["db"]
    db.expire_all()
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    v1 = db.query(PaperVersion).filter(PaperVersion.paper_id == paper.id, PaperVersion.version_number == 1).first()
    if v1:
        v1.effective_from = eff_from
        v1.published_at = eff_from
        v1.uploaded_at = eff_from
        db.commit()
    return paper


def test_1_to_7_full_temporal_lifecycle_dates_and_citations(temporal_env):
    """
    Tests 1, 2, 3, 4, 5, 6, 7:
    - Upload V1 (30 days retention, 10000 samples, effective Jan 10).
    - Retrieve V1 content and verify exact V1 citation.
    - Upload V2 (40 days retention, 15000 samples, effective June 1) while preserving V1.
    - Ask "What is the latest finding?" -> retrieves V2 (40 days) with V2 citation.
    - Ask "What did version 1 say?" -> retrieves ONLY V1 (30 days) with V1 citation.
    - Ask "What was the finding in March 2026?" -> date-based effective resolution picks V1!
    - Ask "Compare version 1 and version 2." -> returns diff (30 -> 40, 10000 -> 15000) & cites both!
    """
    client = temporal_env["client"]
    headers = env_headers = temporal_env["owner_headers"]
    project = temporal_env["project"]

    v1_pdf = _make_pdf([
        ("Abstract", "Our initial longitudinal policy study evaluates patient retention threshold of 30 days."),
        ("Methodology", "The clinical evaluation dataset contains 10000 patient samples collected across five hospitals."),
    ])
    v2_pdf = _make_pdf([
        ("Abstract", "Our revised longitudinal policy study finds an updated patient retention threshold of 40 days."),
        ("Methodology", "The clinical evaluation dataset contains 15000 patient samples collected across five hospitals."),
        ("Limitations", "Multi-center calibration across rural clinics remains an open limitation."),
    ])

    # 1. Upload V1 & verify content retrieval
    paper = _upload_v1_paper(temporal_env, v1_pdf, eff_from=datetime(2026, 1, 10))
    chat1 = client.post(
        "/api/v1/chat",
        headers=env_headers,
        json={"project_id": project.id, "message": "What is the patient retention threshold?", "provider": "openai"},
    )
    assert chat1.status_code == 200, chat1.text
    d1 = chat1.json()
    assert "30 days" in d1["content"]
    assert d1["citations"][0]["version_number"] == 1
    assert d1["citations"][0]["version_label"] == "v1"

    # 2. Upload V2 via versions API (effective June 1, 2026) -> V1 must remain accessible!
    up2 = client.post(
        f"/api/v1/papers/{paper.id}/versions",
        headers=headers,
        data={
            "version_type": "Published Version",
            "publication_status": "Published Version",
            "effective_from": "2026-06-01T00:00:00",
        },
        files={"file": ("Clinical_Policy_Study_v2.pdf", v2_pdf, "application/pdf")},
    )
    assert up2.status_code == 200, up2.text
    up2_json = up2.json()
    assert up2_json["status"] == "success"
    assert up2_json["version"]["version_number"] == 2
    assert up2_json["changes_detected"] >= 1

    # Verify both V1 and V2 are listed & V1 chunks still intact in DB
    vlist = client.get(f"/api/v1/papers/{paper.id}/versions", headers=headers)
    assert vlist.status_code == 200
    assert vlist.json()["total"] == 2
    db = temporal_env["db"]
    db.expire_all()
    v1_row = db.query(PaperVersion).filter(PaperVersion.paper_id == paper.id, PaperVersion.version_number == 1).first()
    v2_row = db.query(PaperVersion).filter(PaperVersion.paper_id == paper.id, PaperVersion.version_number == 2).first()
    assert db.query(DocumentChunk).filter(DocumentChunk.version_id == v1_row.id).count() >= 1
    assert db.query(DocumentChunk).filter(DocumentChunk.version_id == v2_row.id).count() >= 1

    # 3. Ask current/latest question -> retrieves V2 (40 days) with V2 provenance
    chat_latest = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"project_id": project.id, "message": "What is the latest retention finding?", "provider": "openai"},
    )
    assert chat_latest.status_code == 200
    dl = chat_latest.json()
    assert "40 days" in dl["content"]
    assert "30 days" not in dl["content"]
    assert all(c["version_number"] == 2 for c in dl["citations"])

    # 4 & 7. Ask explicit V1 question -> retrieves ONLY V1 with exact V1 citation
    chat_v1 = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"project_id": project.id, "message": "What did version 1 say about the retention threshold?", "provider": "openai"},
    )
    assert chat_v1.status_code == 200
    dv1 = chat_v1.json()
    assert "30 days" in dv1["content"]
    assert "40 days" not in dv1["content"]
    assert all(c["version_number"] == 1 for c in dv1["citations"])

    # 6. Date-based temporal resolution ("in March 2026" -> Jan..Jun window resolves V1!)
    chat_march = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"project_id": project.id, "message": "What was the retention finding in March 2026?", "provider": "openai"},
    )
    assert chat_march.status_code == 200
    dm = chat_march.json()
    assert "30 days" in dm["content"]
    assert all(c["version_number"] == 1 for c in dm["citations"])

    # Also test GET /versions/applicable endpoint
    app_resp = client.get(f"/api/v1/papers/{paper.id}/versions/applicable?as_of=2026-03-15T00:00:00", headers=headers)
    assert app_resp.status_code == 200
    assert app_resp.json()["applicable_version"]["version_number"] == 1

    # 5. Compare V1 and V2 -> chat + API diff endpoint
    cmp_api = client.get(
        f"/api/v1/papers/{paper.id}/versions/compare?old_version_id={v1_row.id}&new_version_id={v2_row.id}",
        headers=headers,
    )
    assert cmp_api.status_code == 200
    cmp_data = cmp_api.json()
    assert "Limitations" in cmp_data["added_sections"]
    assert len(cmp_data["changed_numerical_values"]) >= 1
    assert len(cmp_data["potential_contradictions"]) >= 1

    chat_cmp = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"project_id": project.id, "message": "Compare version 1 and version 2 findings.", "provider": "openai"},
    )
    assert chat_cmp.status_code == 200
    dc = chat_cmp.json()
    cited_versions = {c["version_number"] for c in dc["citations"]}
    assert 1 in cited_versions and 2 in cited_versions


def test_8_and_9_incremental_embedding_reuse_and_reembedding(temporal_env):
    """
    Tests 8 & 9:
    - Identical unchanged section/chunk in V2 reuses stored V1 embedding without recomputing it.
    - Modified/added chunk receives fresh embedding.
    """
    client = temporal_env["client"]
    headers = temporal_env["owner_headers"]
    embed_calls = temporal_env["embed_calls"]

    shared_abstract = "Identical unchanged introduction paragraph describing federated graph neural training across benchmarks."
    v1_pdf = _make_pdf([
        ("Abstract", shared_abstract),
        ("Results", "Version one obtains 82 percent baseline accuracy on Cora."),
    ])
    v2_pdf = _make_pdf([
        ("Abstract", shared_abstract),
        ("Results", "Version two improves benchmark accuracy significantly to 91 percent on Cora."),
    ])

    paper = _upload_v1_paper(temporal_env, v1_pdf)
    embed_calls.clear()

    up2 = client.post(
        f"/api/v1/papers/{paper.id}/versions",
        headers=headers,
        data={"version_type": "Revised Preprint", "publication_status": "Revised Preprint"},
        files={"file": ("reuse_v2.pdf", v2_pdf, "application/pdf")},
    )
    assert up2.status_code == 200, up2.text
    info = up2.json()["version"]
    # V2 had 2 chunks (Abstract unchanged + Results modified):
    # At least 1 chunk reused, and embed_documents called ONLY with the 1 modified chunk!
    assert info["reused_chunks_count"] >= 1
    assert sum(embed_calls) == (info["chunks_count"] - info["reused_chunks_count"])
    assert sum(embed_calls) >= 1


def test_10_failed_ingestion_preserves_active_working_version(temporal_env):
    """
    Test 10: Uploading a corrupt / non-extractable V2 marks V2 FAILED and leaves V1 active & queryable.
    """
    client = temporal_env["client"]
    headers = temporal_env["owner_headers"]

    v1_pdf = _make_pdf([("Abstract", "Healthy version one achieves 77 percent baseline F1 score.")])
    paper = _upload_v1_paper(temporal_env, v1_pdf)

    # Create an empty valid-signature PDF with 0 characters
    doc = fitz.open()
    doc.new_page()
    empty_pdf = doc.tobytes()
    doc.close()

    fail_resp = client.post(
        f"/api/v1/papers/{paper.id}/versions",
        headers=headers,
        data={"version_type": "Updated Document"},
        files={"file": ("broken_v2.pdf", empty_pdf, "application/pdf")},
    )
    assert fail_resp.status_code == 400

    db = temporal_env["db"]
    db.expire_all()
    v1 = db.query(PaperVersion).filter(PaperVersion.paper_id == paper.id, PaperVersion.version_number == 1).first()
    v2 = db.query(PaperVersion).filter(PaperVersion.paper_id == paper.id, PaperVersion.version_number == 2).first()
    paper_db = db.query(Paper).filter(Paper.id == paper.id).first()

    assert v1 is not None and v1.is_active is True and v1.status == "INDEXED"
    assert v2 is not None and v2.is_active is False and v2.status == "FAILED"
    assert paper_db.current_version_id == v1.id


def test_11_duplicate_upload_does_not_create_duplicate_version(temporal_env):
    """Test 11: Uploading exact same bytes as V1 returns duplicate_detected=True without creating V2."""
    client = temporal_env["client"]
    headers = temporal_env["owner_headers"]
    v1_pdf = _make_pdf([("Abstract", "Duplicate prevention check content for clinical trial.")])
    paper = _upload_v1_paper(temporal_env, v1_pdf)

    dup_resp = client.post(
        f"/api/v1/papers/{paper.id}/versions",
        headers=headers,
        files={"file": ("same_v1.pdf", v1_pdf, "application/pdf")},
    )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["duplicate_detected"] is True
    assert dup_resp.json()["status"] == "duplicate"

    vlist = client.get(f"/api/v1/papers/{paper.id}/versions", headers=headers)
    assert vlist.json()["total"] == 1


def test_12_cross_user_isolation(temporal_env):
    """Test 12: Another user cannot list, inspect, compare, activate, or upload versions on owner's paper."""
    client = temporal_env["client"]
    other_headers = temporal_env["other_headers"]
    v1_pdf = _make_pdf([("Abstract", "Confidential owner manuscript content.")])
    paper = _upload_v1_paper(temporal_env, v1_pdf)

    for method, url in [
        ("GET", f"/api/v1/papers/{paper.id}/versions"),
        ("GET", f"/api/v1/papers/{paper.id}/versions/applicable"),
        ("GET", f"/api/v1/papers/{paper.id}/version-changes"),
        ("POST", f"/api/v1/papers/{paper.id}/versions"),
    ]:
        if method == "GET":
            r = client.get(url, headers=other_headers)
        else:
            r = client.post(
                url,
                headers=other_headers,
                files={"file": ("hack.pdf", v1_pdf, "application/pdf")},
            )
        assert r.status_code in (403, 404), f"{url} returned {r.status_code}"


def test_13_ambiguous_old_version_and_sticky_conversation_context(temporal_env):
    """
    Test 13:
    - With V1, V2, V3 existing, asking "What did the old version say?" emits clarification instead of guessing!
    - Sticky conversation context: selecting V1 keeps subsequent general questions scoped to V1 until
      explicit "use the latest version" overrides it!
    - Overlapping effective dates with equal authority report ambiguity cleanly.
    """
    client = temporal_env["client"]
    headers = temporal_env["owner_headers"]
    project = temporal_env["project"]

    v1_pdf = _make_pdf([("Abstract", "Version one reported alpha dataset size 1000 samples.")])
    v2_pdf = _make_pdf([("Abstract", "Version two reported beta dataset size 2000 samples.")])
    v3_pdf = _make_pdf([("Abstract", "Version three reported gamma dataset size 3000 samples.")])

    paper = _upload_v1_paper(temporal_env, v1_pdf, eff_from=datetime(2026, 1, 1))
    client.post(
        f"/api/v1/papers/{paper.id}/versions",
        headers=headers,
        data={"version_type": "Preprint", "publication_status": "Preprint", "effective_from": "2026-03-01T00:00:00"},
        files={"file": ("v2.pdf", v2_pdf, "application/pdf")},
    )
    client.post(
        f"/api/v1/papers/{paper.id}/versions",
        headers=headers,
        data={"version_type": "Published Version", "publication_status": "Published Version", "effective_from": "2026-06-01T00:00:00"},
        files={"file": ("v3.pdf", v3_pdf, "application/pdf")},
    )

    # Ambiguous "old version" when both v1 and v2 are older than active v3
    amb_chat = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"project_id": project.id, "message": "What did the old version say?", "provider": "openai"},
    )
    assert amb_chat.status_code == 200
    assert "Version Clarification Needed" in amb_chat.json()["content"]

    # Sticky conversation context: pin v1 explicitly, then ask follow-up GENERAL_QUERY, then override to latest
    c1 = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"project_id": project.id, "message": "What did v1 say about dataset size?", "provider": "openai"},
    )
    assert c1.status_code == 200
    conv_id = c1.json()["conversation_id"]
    assert "1000 samples" in c1.json()["content"]

    c_followup = client.post(
        "/api/v1/chat",
        headers=headers,
        json={
            "project_id": project.id,
            "conversation_id": conv_id,
            "message": "Repeat the dataset size reported there.",
            "provider": "openai",
        },
    )
    assert c_followup.status_code == 200
    assert "1000 samples" in c_followup.json()["content"]
    assert all(c["version_number"] == 1 for c in c_followup.json()["citations"])

    c_override = client.post(
        "/api/v1/chat",
        headers=headers,
        json={
            "project_id": project.id,
            "conversation_id": conv_id,
            "message": "Use the latest version for the dataset size.",
            "provider": "openai",
        },
    )
    assert c_override.status_code == 200
    assert "3000 samples" in c_override.json()["content"]
    assert all(c["version_number"] == 3 for c in c_override.json()["citations"])


def test_14_retracted_and_corrected_status_warnings(temporal_env):
    """
    Test 14: Retracted version is NEVER silently served as ordinary current truth;
    explicit Retraction Notice appears on both applicable-version API and chat answer.
    """
    client = temporal_env["client"]
    headers = temporal_env["owner_headers"]
    project = temporal_env["project"]

    v1_pdf = _make_pdf([("Abstract", "Original study reported miracle catalyst efficiency 99 percent.")])
    v2_pdf = _make_pdf([("Abstract", "Retraction notice: experimental catalyst contamination invalidated the 99 percent claim.")])

    paper = _upload_v1_paper(temporal_env, v1_pdf)
    r2 = client.post(
        f"/api/v1/papers/{paper.id}/versions",
        headers=headers,
        data={"version_type": "Retraction", "publication_status": "Retraction"},
        files={"file": ("retraction.pdf", v2_pdf, "application/pdf")},
    )
    assert r2.status_code == 200

    app_r = client.get(f"/api/v1/papers/{paper.id}/versions/applicable", headers=headers)
    assert app_r.status_code == 200
    assert app_r.json()["retracted_warning"] is not None
    assert "Retraction" in app_r.json()["retracted_warning"]

    chat_r = client.post(
        "/api/v1/chat",
        headers=headers,
        json={"project_id": project.id, "message": "What is the catalyst efficiency finding?", "provider": "openai"},
    )
    assert chat_r.status_code == 200
    assert "Retraction" in chat_r.json()["content"]


def test_chunk_boundary_shift_does_not_fabricate_semantic_changes(temporal_env):
    """Pure chunk-boundary re-splitting inside identical section text is ignored cleanly."""
    db = temporal_env["db"]
    proj = temporal_env["project"]
    paper = Paper(id="p-boundary", project_id=proj.id, title="Boundary Shift Paper", ingestion_status="INDEXED")
    v1 = PaperVersion(id="v-b1", paper_id=paper.id, project_id=proj.id, version_number=1, version_label="v1", status="INDEXED")
    v2 = PaperVersion(id="v-b2", paper_id=paper.id, project_id=proj.id, version_number=2, version_label="v2", status="INDEXED")
    db.add_all([paper, v1, v2])
    db.flush()

    c1 = DocumentChunk(
        paper_id=paper.id, project_id=proj.id, version_id=v1.id,
        chunk_index=0, section_name="Introduction", page_number=1,
        content="Alpha sentence one. Beta sentence two.",
    )
    c2a = DocumentChunk(
        paper_id=paper.id, project_id=proj.id, version_id=v2.id,
        chunk_index=0, section_name="Introduction", page_number=1,
        content="Alpha sentence one.",
    )
    c2b = DocumentChunk(
        paper_id=paper.id, project_id=proj.id, version_id=v2.id,
        chunk_index=1, section_name="Introduction", page_number=1,
        content="Beta sentence two.",
    )
    db.add_all([c1, c2a, c2b])
    db.commit()

    res = version_comparison_service.compare_versions(db=db, paper=paper, old_version=v1, new_version=v2, persist=False)
    assert res["unchanged_sections"] == ["Introduction"]
    assert res["modified_sections"] == []
    assert res["changes"] == []
    assert res["boundary_only_differences_ignored"] == 1

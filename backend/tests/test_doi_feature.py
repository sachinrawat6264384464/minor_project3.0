import os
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
from app.models.paper import Paper  # noqa: E402
from app.models.project import Project  # noqa: E402
from app.models.user import User  # noqa: E402
from app.rag.embeddings import embedding_service  # noqa: E402
from app.services.doi.doi_resolver import DOIValidationError, extract_and_normalize_doi  # noqa: E402


def _make_sample_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Abstract", fontsize=16)
    page.insert_text((72, 100), "Deep learning improves accuracy on plant disease classification benchmarks.", fontsize=11)
    page.insert_text((72, 140), "Methodology", fontsize=16)
    page.insert_text((72, 168), "We train a convolutional network with cross-validation.", fontsize=11)
    raw = doc.tobytes()
    doc.close()
    return raw


@pytest.fixture()
def doi_env():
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


def _create_user_and_project(SessionFactory, email: str, title: str = "DOI Research Workspace"):
    db = SessionFactory()
    try:
        user = User(
            email=email,
            username=email.split("@")[0],
            hashed_password=get_password_hash("StrongPass!2026"),
            full_name="Test Researcher",
            role="researcher",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        project = Project(
            title=title,
            research_topic="Scientific RAG",
            user_id=user.id,
        )
        db.add(project)
        db.commit()
        db.refresh(project)
        token = create_access_token(subject=user.id)
        return user, project, token
    finally:
        db.close()


def _mock_open_access_payloads(doi: str):
    resolver_res = {
        "doi": doi,
        "doi_url": f"https://doi.org/{doi}",
        "registered": True,
        "landing_page_url": "https://arxiv.org/abs/1706.03762",
        "handle_response_code": 1,
        "http_status": 200,
        "rate_limited": False,
        "checked_at": "2026-12-16T00:00:00+00:00",
        "source": "doi.org",
    }
    crossref_res = {
        "found": True,
        "http_status": 200,
        "rate_limited": False,
        "checked_at": "2026-12-16T00:00:00+00:00",
        "source": "crossref",
        "title": "Attention Is All You Need",
        "authors": ["Ashish Vaswani", "Noam Shazeer"],
        "abstract": "We propose a new simple network architecture, the Transformer.",
        "publisher": "Association for Computing Machinery",
        "journal_name": "NeurIPS Proceedings",
        "publication_date": "2017-06-12",
        "publication_year": 2017,
        "volume": "30",
        "issue": "1",
        "page_numbers": "5998-6008",
        "issn": ["1049-5258"],
        "references_count": 40,
        "references": [{"doi": "10.1000/ref1", "title": "Seq2Seq", "author": "Sutskever", "year": "2014"}],
        "citation_count": 90000,
        "landing_page_url": "https://dl.acm.org/doi/10.5555/3295222.3295349",
        "pdf_url": None,
        "retraction_status": "none_reported",
        "retraction_detail": None,
        "registration_metadata": {"prefix": "10.48550", "member": "320"},
    }
    datacite_res = {
        "found": True,
        "http_status": 200,
        "rate_limited": False,
        "checked_at": "2026-12-16T00:00:00+00:00",
        "source": "datacite",
        "title": "Attention Is All You Need",
        "authors": ["Ashish Vaswani"],
        "abstract": "Transformer sequence transduction model.",
        "publisher": "arXiv",
        "journal_name": None,
        "publication_year": 2017,
        "landing_page_url": "https://arxiv.org/abs/1706.03762",
        "resource_type": "Preprint",
        "registered_at": "2017-06-12T00:00:00Z",
    }
    unpaywall_res = {
        "found": True,
        "http_status": 200,
        "rate_limited": False,
        "checked_at": "2026-12-16T00:00:00+00:00",
        "source": "unpaywall",
        "is_oa": True,
        "open_access_status": "open_access",
        "oa_status": "green",
        "pdf_url": "https://arxiv.org/pdf/1706.03762.pdf",
        "landing_page_url": "https://arxiv.org/abs/1706.03762",
        "host_type": "repository",
        "license": "cc-by-4.0",
        "version": "submittedVersion",
    }
    return resolver_res, crossref_res, datacite_res, unpaywall_res


def test_doi_normalization_variants():
    assert extract_and_normalize_doi("10.1109/5.771073") == "10.1109/5.771073"
    assert extract_and_normalize_doi("https://doi.org/10.1109/TPAMI.2020.2992934.") == "10.1109/tpami.2020.2992934"
    assert extract_and_normalize_doi("http://dx.doi.org/10.1038/nature14539") == "10.1038/nature14539"
    assert extract_and_normalize_doi("DOI: 10.1145/3292500.3330919") == "10.1145/3292500.3330919"

    with pytest.raises(DOIValidationError):
        extract_and_normalize_doi("not-a-doi")
    with pytest.raises(DOIValidationError):
        extract_and_normalize_doi("")


def test_doi_resolve_metadata_and_access_endpoints(doi_env):
    client, SessionFactory = doi_env
    _, _, token = _create_user_and_project(SessionFactory, "alice@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    unauth = client.post("/api/v1/doi/resolve", json={"doi_or_url": "10.48550/arXiv.1706.03762"})
    assert unauth.status_code == 401

    bad = client.post("/api/v1/doi/resolve", json={"doi_or_url": "invalid-doi-text"}, headers=headers)
    assert bad.status_code == 422

    r_res, cr_res, dc_res, up_res = _mock_open_access_payloads("10.48550/arxiv.1706.03762")
    with (
        patch("app.services.doi.paper_access_service.doi_resolver.resolve_doi", new=AsyncMock(return_value=r_res)),
        patch("app.services.doi.paper_access_service.crossref_service.get_work_metadata", new=AsyncMock(return_value=cr_res)),
        patch("app.services.doi.paper_access_service.datacite_service.get_work_metadata", new=AsyncMock(return_value=dc_res)),
        patch("app.services.doi.paper_access_service.unpaywall_service.get_open_access_info", new=AsyncMock(return_value=up_res)),
    ):
        resp = client.post(
            "/api/v1/doi/resolve",
            json={"doi_or_url": "https://doi.org/10.48550/arXiv.1706.03762"},
            headers=headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["doi"] == "10.48550/arxiv.1706.03762"
        assert body["verification_status"] == "verified"
        assert body["doi_registered"] is True
        assert body["publisher"] == "Association for Computing Machinery"
        assert body["access"]["can_read_pdf"] is True
        assert body["access"]["pdf_url"] == "https://arxiv.org/pdf/1706.03762.pdf"
        assert "does not certify peer review" in body["verification_disclaimer"].lower()

        meta_resp = client.get("/api/v1/doi/10.48550/arXiv.1706.03762/metadata", headers=headers)
        assert meta_resp.status_code == 200
        assert meta_resp.json()["title"] == "Attention Is All You Need"

        acc_resp = client.get("/api/v1/doi/10.48550/arXiv.1706.03762/access", headers=headers)
        assert acc_resp.status_code == 200
        assert acc_resp.json()["open_access_status"] == "open_access"


def test_doi_save_rag_integration_dedup_and_ownership(doi_env):
    client, SessionFactory = doi_env
    _, proj_a, token_a = _create_user_and_project(SessionFactory, "owner@example.com", "Owner Project")
    _, _, token_b = _create_user_and_project(SessionFactory, "other@example.com", "Other Project")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    doi = "10.1109/5.771073"
    r_res, cr_res, dc_res, up_res = _mock_open_access_payloads(doi)
    up_closed = dict(up_res, is_oa=False, open_access_status="closed", oa_status="closed", pdf_url=None)

    with (
        patch("app.services.doi.paper_access_service.doi_resolver.resolve_doi", new=AsyncMock(return_value=r_res)),
        patch("app.services.doi.paper_access_service.crossref_service.get_work_metadata", new=AsyncMock(return_value=cr_res)),
        patch("app.services.doi.paper_access_service.datacite_service.get_work_metadata", new=AsyncMock(return_value=dc_res)),
        patch("app.services.doi.paper_access_service.unpaywall_service.get_open_access_info", new=AsyncMock(return_value=up_closed)),
    ):
        cross_resp = client.post(
            f"/api/v1/doi/{doi}/save",
            json={"project_id": proj_a.id, "import_pdf": True},
            headers=headers_b,
        )
        assert cross_resp.status_code == 404

        save1 = client.post(
            f"/api/v1/doi/{doi}/save",
            json={"project_id": proj_a.id, "import_pdf": True},
            headers=headers_a,
        )
        assert save1.status_code == 200
        d1 = save1.json()
        assert d1["already_exists"] is False
        assert d1["pdf_imported"] is False
        assert d1["chunks_created"] >= 1
        assert d1["paper"]["doi"] == doi
        assert d1["paper"]["verification_status"] == "verified"

        save2 = client.post(
            f"/api/v1/doi/{doi}/save",
            json={"project_id": proj_a.id, "import_pdf": True},
            headers=headers_a,
        )
        assert save2.status_code == 200
        assert save2.json()["already_exists"] is True

    db = SessionFactory()
    try:
        papers = db.query(Paper).filter(Paper.project_id == proj_a.id).all()
        assert len(papers) == 1
        chunks = db.query(DocumentChunk).filter(DocumentChunk.paper_id == papers[0].id).all()
        assert len(chunks) >= 1
        assert chunks[0].chunk_metadata.get("doi") == doi
    finally:
        db.close()

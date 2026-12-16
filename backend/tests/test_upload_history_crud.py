import io
import os
import sys
from pathlib import Path

import fitz
import pytest
from docx import Document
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
from app.models.uploaded_file import UploadedFile  # noqa: E402
from app.models.user import User  # noqa: E402
from app.rag.embeddings import embedding_service  # noqa: E402


def _make_pdf_bytes() -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Abstract", fontsize=16)
    page.insert_text((72, 100), "Hybrid RAG improves retrieval precision on academic PDFs.", fontsize=11)
    raw = doc.tobytes()
    doc.close()
    return raw


def _make_docx_bytes() -> bytes:
    doc = Document()
    doc.add_heading("Abstract", level=1)
    doc.add_paragraph("DOCX ingestion preserves headings and grounds RAG question answering.")
    doc.add_heading("Methodology", level=1)
    doc.add_paragraph("We evaluate semantic and lexical retrieval across Word manuscripts.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture()
def upload_env(tmp_path):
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
    settings.UPLOAD_DIR = str(tmp_path / "uploads")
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
        settings.UPLOAD_DIR = orig_upload_dir
        embedding_service._model = orig_emb_model
        Base.metadata.drop_all(bind=test_engine)


def _seed_user_project(SessionFactory, email: str):
    db = SessionFactory()
    try:
        user = User(
            email=email,
            username=email.split("@")[0],
            hashed_password=get_password_hash("StrongPass!2026"),
            role="researcher",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        project = Project(title="Docs Workspace", research_topic="Multi-Format RAG", user_id=user.id)
        db.add(project)
        db.commit()
        db.refresh(project)
        return user, project, create_access_token(subject=user.id)
    finally:
        db.close()


def test_pdf_docx_upload_history_crud_and_rag_cleanup(upload_env):
    client, SessionFactory = upload_env
    _, proj, token = _seed_user_project(SessionFactory, "uploader@example.com")
    _, _, other_token = _seed_user_project(SessionFactory, "intruder@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    other_headers = {"Authorization": f"Bearer {other_token}"}

    pdf_bytes = _make_pdf_bytes()
    docx_bytes = _make_docx_bytes()

    # 1. Invalid file rejected cleanly
    bad_resp = client.post(
        "/api/v1/papers/uploads",
        data={"project_id": proj.id},
        files=[("files", ("fake.docx", b"not-a-zip-docx", "application/octet-stream"))],
        headers=headers,
    )
    assert bad_resp.status_code == 400

    # 2. Stage both PDF & DOCX into Upload History (not indexed into Paper/DocumentChunk yet)
    up_resp = client.post(
        "/api/v1/papers/uploads",
        data={"project_id": proj.id},
        files=[
            ("files", ("survey_paper.pdf", pdf_bytes, "application/pdf")),
            ("files", ("manuscript_notes.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
        ],
        headers=headers,
    )
    assert up_resp.status_code == 200
    staged = up_resp.json()
    assert len(staged) == 2
    assert {s["file_type"] for s in staged} == {"pdf", "docx"}
    assert all(s["status"] == "UPLOADED" for s in staged)

    # Verify DB has UploadedFile rows, 0 Papers yet
    db = SessionFactory()
    try:
        assert db.query(UploadedFile).filter(UploadedFile.project_id == proj.id).count() == 2
        assert db.query(Paper).filter(Paper.project_id == proj.id).count() == 0
    finally:
        db.close()

    # 3. Read list + Update title/notes (and reject other user IDOR)
    list_resp = client.get(f"/api/v1/papers/uploads/project/{proj.id}", headers=headers)
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 2

    docx_item = next(s for s in staged if s["file_type"] == "docx")
    pdf_item = next(s for s in staged if s["file_type"] == "pdf")

    assert client.patch(
        f"/api/v1/papers/uploads/{docx_item['id']}",
        json={"title": "Renamed Word Paper"},
        headers=other_headers,
    ).status_code == 404

    patch_resp = client.patch(
        f"/api/v1/papers/uploads/{docx_item['id']}",
        json={"title": "Renamed Word Paper", "notes": "Chapter 3 draft"},
        headers=headers,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["title"] == "Renamed Word Paper"
    assert patch_resp.json()["notes"] == "Chapter 3 draft"

    # 4. Save ONLY the DOCX item first -> RAG pipeline indexes chunks & vector embeddings
    save_resp = client.post(
        "/api/v1/papers/uploads/save-to-workspace",
        json={"project_id": proj.id, "upload_ids": [docx_item["id"]]},
        headers=headers,
    )
    assert save_resp.status_code == 200
    save_data = save_resp.json()
    assert save_data["saved_count"] == 1
    assert save_data["papers"][0]["title"] == "Renamed Word Paper"
    assert save_data["uploads"][0]["status"] == "SAVED_TO_WORKSPACE"
    assert save_data["uploads"][0]["chunks_count"] >= 2
    saved_paper_id = save_data["papers"][0]["id"]
    stored_path = docx_item["id"]

    # Also save PDF item so both are verified
    save_pdf = client.post(
        "/api/v1/papers/uploads/save-to-workspace",
        json={"project_id": proj.id, "upload_ids": [pdf_item["id"]]},
        headers=headers,
    )
    assert save_pdf.status_code == 200
    assert save_pdf.json()["saved_count"] == 1

    # 5. Delete DOCX item -> must remove UploadedFile, Paper, Sections, Vector Chunks, and file on disk
    del_resp = client.delete(f"/api/v1/papers/uploads/{stored_path}", headers=headers)
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted_chunks"] >= 2

    db = SessionFactory()
    try:
        assert db.query(UploadedFile).filter(UploadedFile.id == stored_path).first() is None
        assert db.query(Paper).filter(Paper.id == saved_paper_id).first() is None
        assert db.query(PaperSection).filter(PaperSection.paper_id == saved_paper_id).count() == 0
        assert db.query(DocumentChunk).filter(DocumentChunk.paper_id == saved_paper_id).count() == 0
    finally:
        db.close()

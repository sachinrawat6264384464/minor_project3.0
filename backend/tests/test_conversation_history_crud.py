"""
Tests for ChatGPT-style Conversation History Management:
- Create, list (with search & archived filters), pin/unpin, rename, lock/unlock,
  move-to-project, load by conversation_id, delete single conversation, and cross-user isolation.
"""
import sys
from pathlib import Path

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
from app.models.project import Project  # noqa: E402
from app.models.user import User  # noqa: E402


@pytest.fixture()
def conv_env():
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

    db = TestingSessionLocal()
    owner = User(
        id="u-chat-owner",
        email="chatowner@researchlens.ai",
        full_name="Owner",
        hashed_password=get_password_hash("StrongPass!1"),
        is_active=True,
    )
    other = User(
        id="u-chat-other",
        email="chatother@researchlens.ai",
        full_name="Other",
        hashed_password=get_password_hash("StrongPass!2"),
        is_active=True,
    )
    proj_a = Project(id="proj-a", user_id=owner.id, title="Project Alpha", research_topic="RAG")
    proj_b = Project(id="proj-b", user_id=owner.id, title="Project Beta", research_topic="LLM")
    proj_other = Project(id="proj-other", user_id=other.id, title="Other Private", research_topic="Secret")
    db.add_all([owner, other, proj_a, proj_b, proj_other])
    db.commit()

    client = TestClient(app)
    owner_headers = {"Authorization": f"Bearer {create_access_token(owner.id)}"}
    other_headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}

    try:
        yield {
            "client": client,
            "owner_headers": owner_headers,
            "other_headers": other_headers,
            "proj_a": proj_a,
            "proj_b": proj_b,
            "proj_other": proj_other,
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


def test_conversation_history_crud_pin_rename_lock_archive_move_and_idor(conv_env):
    client = conv_env["client"]
    oh = conv_env["owner_headers"]
    xh = conv_env["other_headers"]
    pa = conv_env["proj_a"]
    pb = conv_env["proj_b"]
    po = conv_env["proj_other"]

    # 1. Create two conversations
    c1 = client.post("/api/v1/chat/conversations", headers=oh, json={"project_id": pa.id, "title": "First Topic"}).json()
    c2 = client.post("/api/v1/chat/conversations", headers=oh, json={"project_id": pa.id, "title": "Second Topic"}).json()

    # 2. Rename c1 & pin c1 -> c1 comes first
    r_ren = client.patch(
        f"/api/v1/chat/conversations/{c1['id']}",
        headers=oh,
        json={"title": "Research APIs Add (1)", "is_pinned": True},
    )
    assert r_ren.status_code == 200
    assert r_ren.json()["title"] == "Research APIs Add (1)"
    assert r_ren.json()["is_pinned"] is True

    # Search filter works
    r_search = client.get(f"/api/v1/chat/project/{pa.id}/conversations?q=APIs", headers=oh)
    assert r_search.status_code == 200
    assert len(r_search.json()) == 1
    assert r_search.json()[0]["id"] == c1["id"]

    # 3. Lock blocks new messages AND blocks deletion until unlocked
    r_lock = client.patch(f"/api/v1/chat/conversations/{c1['id']}", headers=oh, json={"is_locked": True})
    assert r_lock.status_code == 200 and r_lock.json()["is_locked"] is True

    r_chat_locked = client.post(
        "/api/v1/chat",
        headers=oh,
        json={"project_id": pa.id, "conversation_id": c1["id"], "message": "Hello"},
    )
    assert r_chat_locked.status_code == 423

    r_del_locked = client.delete(f"/api/v1/chat/conversations/{c1['id']}", headers=oh)
    assert r_del_locked.status_code == 423

    # Unlock allows deletion or messaging
    client.patch(f"/api/v1/chat/conversations/{c1['id']}", headers=oh, json={"is_locked": False})

    # 4. Archive hides from default list and moves to include_archived=true
    r_arch = client.patch(f"/api/v1/chat/conversations/{c2['id']}", headers=oh, json={"is_archived": True})
    assert r_arch.status_code == 200 and r_arch.json()["is_archived"] is True

    active_list = client.get(f"/api/v1/chat/project/{pa.id}/conversations?include_archived=false", headers=oh).json()
    archived_list = client.get(f"/api/v1/chat/project/{pa.id}/conversations?include_archived=true", headers=oh).json()
    assert [x["id"] for x in active_list] == [c1["id"]]
    assert [x["id"] for x in archived_list] == [c2["id"]]

    # 5. Load exact conversation via ?conversation_id=
    hist = client.get(f"/api/v1/chat/project/{pa.id}/history?conversation_id={c1['id']}", headers=oh)
    assert hist.status_code == 200
    assert hist.json()["conversation_id"] == c1["id"]
    assert hist.json()["title"] == "Research APIs Add (1)"

    # 6. Cross-user IDOR prevented on PATCH/DELETE/move
    assert client.patch(f"/api/v1/chat/conversations/{c1['id']}", headers=xh, json={"title": "Hacked"}).status_code in (403, 404)
    assert client.delete(f"/api/v1/chat/conversations/{c1['id']}", headers=xh).status_code in (403, 404)
    assert client.patch(f"/api/v1/chat/conversations/{c1['id']}", headers=oh, json={"target_project_id": po.id}).status_code in (403, 404)

    # 7. Move c1 to owner's Project Beta succeeds
    r_move = client.patch(f"/api/v1/chat/conversations/{c1['id']}", headers=oh, json={"target_project_id": pb.id})
    assert r_move.status_code == 200 and r_move.json()["project_id"] == pb.id

    pb_list = client.get(f"/api/v1/chat/project/{pb.id}/conversations", headers=oh).json()
    assert any(x["id"] == c1["id"] for x in pb_list)

    # 8. Delete single conversation cleanly
    r_del = client.delete(f"/api/v1/chat/conversations/{c1['id']}", headers=oh)
    assert r_del.status_code == 200
    assert client.get(f"/api/v1/chat/project/{pb.id}/conversations", headers=oh).json() == []

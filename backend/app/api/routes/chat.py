from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List, Optional
import re
from pydantic import BaseModel

from app.db.session import get_db
from app.models.user import User
from app.models.project import Project
from app.models.chat import Conversation, Message
from app.schemas.chat import ChatRequest, MessageResponse, ConversationResponse
from app.rag.orchestrator import rag_orchestrator
from app.rag.citation_builder import citation_builder
from app.services.llm_service import llm_service, VALID_PROVIDERS
from app.api.routes.auth import get_current_user, verify_project_ownership

router = APIRouter()

class AssistantQueryRequest(BaseModel):
    message: str
    project_id: Optional[str] = None
    provider: Optional[str] = None

@router.post("/assistant")
async def assistant_chat(
    data: AssistantQueryRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Authenticated RAG Assistant endpoint scoped strictly to the user's owned projects.
    """
    msg_clean = data.message.strip().lower()

    password_patterns = [
        r"\bpassword\b",
        r"\bpasswords\b",
        r"\bpassw\b",
        r"\bkisi ka password\b",
        r"\badmin pass\b",
        r"\bsecret key\b",
        r"\bhashed_password\b",
        r"\bcredentials\b",
        r"\bshow password\b",
        r"\btell me password\b"
    ]
    for pattern in password_patterns:
        if re.search(pattern, msg_clean):
            return {
                "id": "sec-guardrail",
                "role": "assistant",
                "content": "Security Protocol Enforced: User passwords and authentication hashes are encrypted (bcrypt) and protected under zero-knowledge system isolation.",
                "citations": []
            }

    if data.project_id:
        project = verify_project_ownership(db, data.project_id, current_user)
    else:
        project = db.query(Project).filter(Project.user_id == current_user.id).first()

    if project:
        chunks = rag_orchestrator.retrieve_context(
            db=db,
            project_id=project.id,
            query=data.message,
            strategy="hybrid",
            top_k=4
        )
        if chunks and len(chunks) > 0:
            citations = citation_builder.build_citations(chunks)
            effective_provider = data.provider or llm_service.get_user_provider(current_user.id)
            llm_res = await llm_service.generate_grounded_answer(
                query=data.message,
                retrieved_passages=chunks,
                provider_override=effective_provider
            )
            return {
                "id": f"asst-{project.id}",
                "role": "assistant",
                "content": llm_res.get("answer", ""),
                "citations": citations
            }

    return {
        "id": "not-in-db",
        "role": "assistant",
        "content": "No indexed passages matched your query in your workspace. Upload or index relevant papers first.",
        "citations": []
    }

@router.post("", response_model=MessageResponse)
async def chat_with_collection(
    chat_in: ChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = verify_project_ownership(db, chat_in.project_id, current_user)

    # Get or create conversation strictly scoped to this project
    if chat_in.conversation_id:
        conversation = db.query(Conversation).filter(
            Conversation.id == chat_in.conversation_id,
            Conversation.project_id == project.id
        ).first()
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
    else:
        conversation = Conversation(project_id=project.id, title=chat_in.message[:40])
        db.add(conversation)
        db.commit()
        db.refresh(conversation)

    # 1. Save User Message
    user_msg = Message(
        conversation_id=conversation.id,
        role="user",
        content=chat_in.message
    )
    db.add(user_msg)
    db.commit()

    # 2. Retrieve Relevant Chunks via RAG Pipeline
    chunks = rag_orchestrator.retrieve_context(
        db=db,
        project_id=project.id,
        query=chat_in.message,
        paper_ids=chat_in.paper_ids,
        strategy=chat_in.strategy or "hybrid",
        top_k=5
    )

    # 3. Build Citations Cards
    citations = citation_builder.build_citations(chunks)

    # 4. Generate Grounded Answer using per-request or per-user LLM provider
    effective_provider = chat_in.provider or llm_service.get_user_provider(current_user.id)
    if effective_provider not in VALID_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Invalid provider. Choose from {sorted(VALID_PROVIDERS)}")

    llm_res = await llm_service.generate_grounded_answer(
        query=chat_in.message,
        retrieved_passages=chunks,
        provider_override=effective_provider
    )

    # 5. Save Assistant Message
    assistant_msg = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=llm_res["answer"],
        citations=citations
    )
    db.add(assistant_msg)
    db.commit()
    db.refresh(assistant_msg)

    return assistant_msg

@router.get("/providers")
def get_llm_providers(current_user: User = Depends(get_current_user)):
    """Return available LLM providers and the current user's active preference."""
    user_provider = llm_service.get_user_provider(current_user.id)
    return {
        "active_provider": user_provider,
        "providers": llm_service.get_available_providers(active_provider=user_provider)
    }

@router.post("/provider/switch")
def switch_llm_provider(
    data: dict,
    current_user: User = Depends(get_current_user)
):
    """Switch active LLM provider for the authenticated user only (no global state mutation)."""
    new_provider = (data.get("provider") or "openai").strip().lower()
    if new_provider not in VALID_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Invalid provider. Choose from {sorted(VALID_PROVIDERS)}")
    llm_service.set_user_provider(current_user.id, new_provider)
    return {
        "status": "success",
        "active_provider": new_provider,
        "message": f"Active AI provider switched to {new_provider.upper()} for your session"
    }

@router.get("/conversations/{conversation_id}", response_model=ConversationResponse)
def get_conversation_history(
    conversation_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    verify_project_ownership(db, conv.project_id, current_user)
    return conv

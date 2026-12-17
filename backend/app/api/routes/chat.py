import asyncio
import os
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from starlette.concurrency import run_in_threadpool
from sqlalchemy import func
from sqlalchemy.orm import Session
from typing import List, Optional
import re
from pydantic import BaseModel

from app.db.session import get_db
from app.models.user import User
from app.models.project import Project
from app.models.paper import Paper, PaperSection, PaperFigure
from app.models.chunk import DocumentChunk
from app.models.chat import Conversation, Message
from app.services.figure_extractor import figure_extractor, bbox_to_location_label
from app.schemas.chat import (
    ChatRequest,
    ConversationCreateRequest,
    ConversationResponse,
    ConversationSummaryResponse,
    ConversationUpdateRequest,
    MessageResponse,
)
from app.rag.orchestrator import rag_orchestrator
from app.rag.citation_builder import citation_builder
from app.rag.query_intelligence import query_planner, QueryPlan
from app.rag.routing import rag_router
from app.rag.evidence_analyzer import evidence_analyzer
from app.rag.context_compressor import context_compressor
from app.rag.answer_verifier import answer_verifier
from app.rag.pipeline_tracer import RAGPipelineTrace, pipeline_tracer
from app.rag.temporal_rag import temporal_rag_resolver
from app.services.figure_extractor import figure_extractor
from app.services.llm_service import llm_service, VALID_PROVIDERS
from app.api.routes.auth import get_current_user, verify_project_ownership

router = APIRouter()

class AssistantQueryRequest(BaseModel):
    message: str
    project_id: Optional[str] = None
    provider: Optional[str] = None

GREETING_PATTERNS = re.compile(
    r"^(hi+|hii+|hello+|hey+|helo+|namaste|hola|good\s+(morning|afternoon|evening)|thanks?|thank\s+you|ok|okay|help|how\s+to\s+use|what\s+can\s+you\s+do)[!.,?\s]*$",
    re.IGNORECASE,
)

WORKSPACE_OVERVIEW_PATTERNS = re.compile(
    r"(?:what\s+(?:papers?|data|files?|documents?)\s+(?:are|do\s+we\s+have|is)|"
    r"list\s+(?:all\s+)?(?:my\s+|the\s+)?papers?|"
    r"which\s+papers?|"
    r"kons[ae]?\s+paper|kaun\s*s[ae]?\s+paper|"
    r"apne\s+pass\s+kons|kya\s+data\s+h[ae]i?|"
    r"(?:usme|isme|esme|ese)\s+kya(?:\s+kya)?\s+h[ae]i?|"
    r"bata(?:o)?\s+(?:ki|kl)?\s*(?:usme|isme|esme|ese)?\s*kya(?:\s+kya)?\s+h[ae]i?|"
    r"workspace\s+(?:summary|overview|contents))",
    re.IGNORECASE,
)

LANGUAGE_SWITCH_PATTERNS = re.compile(
    r"(?:(?:hindi\s*me|hindime|hinglish(?:\s*me)?|hindi)\s+(?:baat|bat|bolo|likho|samjhao|reply|jawab|kr|kar|karo)|"
    r"(?:talk|speak|reply|answer|chat)\s+(?:to\s+me\s+)?in\s+(?:hindi|hinglish))",
    re.IGNORECASE,
)

GRAPH_FIGURE_QUERY_RE = re.compile(
    r"\b(?:graph\w*|garaph\w*|figure\w*|fig\.?\s*\d*|chart\w*|diagram\w*|plot\w*|visual\w*|tasveer|chitra)\b",
    re.IGNORECASE,
)

_PAPER_STOP_TOKENS = {
    "the", "and", "for", "with", "from", "using", "based", "into", "over", "under",
    "paper", "papers", "study", "research", "approach", "method", "methodology",
    "system", "model", "models", "framework", "analysis", "evaluation", "retrieval",
    "generation", "augmented", "documents", "evolving", "version", "aware",
    "show", "give", "what", "which", "graph", "graphs", "figure", "figures",
}


def _resolve_named_papers_from_query(
    db: Session,
    project_id: str,
    query: str,
    explicit_paper_ids: Optional[List[str]] = None,
) -> tuple[List[Paper], Optional[List[str]], bool]:
    """
    Resolve explicit paper_ids OR detect if the user named a specific paper by title,
    arXiv ID, or filename (e.g. 'VersionRAG' or '2510.08109v2') in the prompt.
    Returns (all_or_matched_papers, paper_ids_filter_or_None, was_auto_filtered).
    """
    all_papers = (
        db.query(Paper)
        .filter(Paper.project_id == project_id)
        .order_by(Paper.created_at.desc())
        .all()
    )
    if not all_papers:
        return [], explicit_paper_ids, False

    if explicit_paper_ids:
        explicit_set = set(explicit_paper_ids)
        matched = [p for p in all_papers if p.id in explicit_set]
        return matched or all_papers, explicit_paper_ids, False

    q_lower = (query or "").lower()
    arxiv_mentions = re.findall(r"\b\d{4}\.\d{4,5}(?:v\d+)?\b", q_lower)
    q_tokens = set(re.findall(r"[a-z0-9]{4,}", q_lower)) - _PAPER_STOP_TOKENS

    scored: List[tuple[float, Paper]] = []
    for p in all_papers:
        score = 0.0
        title_lower = (p.title or "").lower()
        file_lower = os.path.basename(p.local_file_path or "").lower()
        url_lower = (p.pdf_url or p.source_url or "").lower()
        doi_lower = (p.doi or "").lower()

        if doi_lower and doi_lower in q_lower:
            score += 10.0

        for ax in arxiv_mentions:
            base_ax = re.sub(r"v\d+$", "", ax)
            if ax in title_lower or ax in file_lower or ax in url_lower or base_ax in title_lower or base_ax in file_lower or base_ax in url_lower:
                score += 8.0

        # Distinctive title lead word / camelCase identifier (e.g. "VersionRAG", "ClinicalBERT")
        lead_word = (p.title or "").split(":")[0].strip().lower()
        if len(lead_word) >= 5 and lead_word not in _PAPER_STOP_TOKENS and lead_word in q_lower:
            score += 6.0

        title_tokens = set(re.findall(r"[a-z0-9]{4,}", title_lower)) - _PAPER_STOP_TOKENS
        file_tokens = set(re.findall(r"[a-z0-9]{4,}", file_lower)) - _PAPER_STOP_TOKENS
        token_hits = len(q_tokens & (title_tokens | file_tokens))
        if token_hits >= 2:
            score += float(token_hits) * 1.8
        elif token_hits == 1:
            hit = next(iter(q_tokens & (title_tokens | file_tokens)))
            if len(hit) >= 7:
                score += 2.5

        if score >= 2.5:
            scored.append((score, p))

    if scored:
        scored.sort(key=lambda item: item[0], reverse=True)
        top_score = scored[0][0]
        matched = [p for sc, p in scored if sc >= max(2.5, top_score * 0.65)]
        return matched, [p.id for p in matched], True

    return all_papers, None, False


def _format_figures_context_block(figures: List[dict]) -> str:
    if not figures:
        return ""
    lines = ["### Extracted Paper Figures & Graphs"]
    for idx, fig in enumerate(figures, 1):
        sec_part = f" | Section: {fig['section_name']}" if fig.get("section_name") else ""
        loc_part = f" | Location: {fig['location_label']}" if fig.get("location_label") else ""
        lines.append(
            f"- Figure #{idx}: {fig['figure_label']} | Paper: {fig['paper_title']} | "
            f"Page {fig['page_number']}{sec_part}{loc_part} | Caption: {fig['caption']}"
        )
    return "\n".join(lines)


def _prioritize_figure_page_chunks(
    db: Session,
    chunks: List[dict],
    extracted_figures: List[dict],
    papers: List[Paper],
) -> List[dict]:
    """
    When the user asks about figures/graphs, anchor retrieval chunks on the ACTUAL PDF pages
    where each extracted figure resides (rather than passing mentions pages away).
    """
    if not extracted_figures:
        return chunks

    paper_map = {p.id: p for p in papers}
    existing_ids = {str(c.get("id")) for c in chunks if c.get("id")}
    anchored: List[dict] = []
    seen_page_keys: set[tuple[str, int]] = set()
    anchor_rank = 0

    for fg in extracted_figures:
        pid = str(fg.get("paper_id") or "")
        pno = int(fg.get("page_number") or 1)
        if not pid or (pid, pno) in seen_page_keys:
            continue
        seen_page_keys.add((pid, pno))
        anchor_score = round(10.0 - anchor_rank * 0.1, 3)
        anchor_rank += 1

        figs_on_page = [
            f for f in extracted_figures
            if str(f.get("paper_id") or "") == pid and int(f.get("page_number") or 1) == pno
        ]
        page_fig_labels = [str(f.get("figure_label") or "") for f in figs_on_page if f.get("figure_label")]

        # 1) Reuse or promote a DB DocumentChunk on the exact figure page
        db_page_chunks = (
            db.query(DocumentChunk)
            .filter(DocumentChunk.paper_id == pid, DocumentChunk.page_number == pno)
            .order_by(DocumentChunk.chunk_index.asc())
            .all()
        )
        matched_db_chunk = None
        if db_page_chunks:
            for dc in db_page_chunks:
                txt_low = (dc.content or "").lower()
                if any(lbl.lower() in txt_low for lbl in page_fig_labels):
                    matched_db_chunk = dc
                    break
            if matched_db_chunk is None:
                matched_db_chunk = db_page_chunks[0]

        paper_obj = paper_map.get(pid)
        if matched_db_chunk is not None:
            c_idx = int(matched_db_chunk.chunk_index or 0)
            meta = dict(matched_db_chunk.chunk_metadata or {})
            fig_note_lines = [
                f"{f.get('figure_label')} (Page {pno}, {f.get('location_label') or 'On Page'}): {f.get('caption') or ''}"
                for f in figs_on_page
            ]
            enriched_content = (matched_db_chunk.content or "").strip()
            if fig_note_lines:
                enriched_content = "\n".join(fig_note_lines) + "\n\n" + enriched_content
            anchored.append({
                "id": str(matched_db_chunk.id),
                "paper_id": pid,
                "parent_id": str(matched_db_chunk.parent_id) if matched_db_chunk.parent_id else None,
                "version_id": str(matched_db_chunk.version_id) if matched_db_chunk.version_id else meta.get("version_id"),
                "version_number": meta.get("version_number") or 1,
                "version_label": meta.get("version_label") or "v1",
                "publication_status": meta.get("publication_status"),
                "content": enriched_content,
                "section_name": matched_db_chunk.section_name or fg.get("section_name") or "Methodology",
                "original_section": meta.get("original_section") or fg.get("section_name"),
                "bbox": fg.get("bbox") or meta.get("bbox"),
                "location_label": fg.get("location_label") or bbox_to_location_label(meta.get("bbox")),
                "figure_labels": page_fig_labels,
                "page_number": pno,
                "chunk_index": c_idx,
                "paragraph_number": c_idx + 1,
                "chunk_metadata": meta,
                "rerank_score": anchor_score,
                "final_score": anchor_score,
                "score": anchor_score,
                "paper": {
                    "id": pid,
                    "title": (paper_obj.title if paper_obj else fg.get("paper_title")) or "Indexed Paper",
                    "doi": paper_obj.doi if paper_obj else None,
                    "year": paper_obj.year if paper_obj else None,
                },
            })
            existing_ids.add(str(matched_db_chunk.id))
        else:
            # 2) Clean figure-grounded synthetic entry backed by real extracted figure caption
            caption_block = "\n".join(
                f"{f.get('figure_label')} (Page {pno}"
                + (f", {f.get('section_name')}" if f.get("section_name") else "")
                + (f", {f.get('location_label')}" if f.get("location_label") else "")
                + f"): {f.get('caption') or ''}"
                for f in figs_on_page
            )
            anchored.append({
                "id": f"fig-{pid}-p{pno}",
                "paper_id": pid,
                "content": caption_block,
                "section_name": fg.get("section_name") or "Methodology",
                "original_section": fg.get("section_name"),
                "bbox": fg.get("bbox"),
                "location_label": fg.get("location_label"),
                "figure_labels": page_fig_labels,
                "page_number": pno,
                "chunk_index": 0,
                "paragraph_number": 1,
                "rerank_score": anchor_score,
                "final_score": anchor_score,
                "score": anchor_score,
                "paper": {
                    "id": pid,
                    "title": (paper_obj.title if paper_obj else fg.get("paper_title")) or "Indexed Paper",
                    "doi": paper_obj.doi if paper_obj else None,
                    "year": paper_obj.year if paper_obj else None,
                },
            })

    merged = list(anchored)
    for ch in chunks:
        cid = str(ch.get("id") or "")
        if cid and cid in existing_ids and any(str(a.get("id")) == cid for a in anchored):
            continue
        merged.append(ch)
    return merged


def _enrich_chunks_with_locations_and_figures(
    db: Session,
    chunks: List[dict],
    extracted_figures: Optional[List[dict]] = None,
) -> List[dict]:
    """Attach DB chunk_metadata (original_section, bbox -> location_label) and exact-page figure_labels."""
    if not chunks:
        return chunks

    missing_meta_ids = [
        str(c["id"])
        for c in chunks
        if c.get("id")
        and not str(c["id"]).startswith("fig-")
        and not (c.get("bbox") or (c.get("chunk_metadata") or {}).get("bbox"))
    ]
    meta_by_id = {}
    if missing_meta_ids:
        rows = (
            db.query(DocumentChunk.id, DocumentChunk.chunk_metadata)
            .filter(DocumentChunk.id.in_(missing_meta_ids))
            .all()
        )
        meta_by_id = {str(cid): (cmeta or {}) for cid, cmeta in rows}

    # Gather figure labels keyed by (paper_id, page_number) from extracted_figures + PaperFigure table
    figs_by_page: dict[tuple[str, int], list[dict]] = {}
    for fg in (extracted_figures or []):
        pid = str(fg.get("paper_id") or "")
        pno = int(fg.get("page_number") or 0)
        if pid and pno:
            figs_by_page.setdefault((pid, pno), []).append(fg)

    paper_ids_needed = list({str(c.get("paper_id")) for c in chunks if c.get("paper_id")})
    if paper_ids_needed:
        db_figs = (
            db.query(PaperFigure)
            .filter(PaperFigure.paper_id.in_(paper_ids_needed))
            .order_by(PaperFigure.page_number.asc())
            .all()
        )
        for df in db_figs:
            key = (str(df.paper_id), int(df.page_number))
            existing_labels = {x.get("figure_label") for x in figs_by_page.get(key, [])}
            if df.figure_label not in existing_labels:
                figs_by_page.setdefault(key, []).append({
                    "figure_label": df.figure_label,
                    "location_label": df.location_label,
                    "section_name": df.section_name,
                    "bbox": df.bbox,
                })

    enriched: List[dict] = []
    for ch in chunks:
        c_copy = dict(ch)
        cid = str(c_copy.get("id") or "")
        meta = dict(c_copy.get("chunk_metadata") or meta_by_id.get(cid) or {})
        if meta and not c_copy.get("chunk_metadata"):
            c_copy["chunk_metadata"] = meta

        if not c_copy.get("original_section") and meta.get("original_section"):
            c_copy["original_section"] = meta.get("original_section")
        if not c_copy.get("bbox") and meta.get("bbox"):
            c_copy["bbox"] = meta.get("bbox")
        if not c_copy.get("location_label"):
            c_copy["location_label"] = meta.get("location_label") or bbox_to_location_label(c_copy.get("bbox"))

        pid = str(c_copy.get("paper_id") or "")
        pno = int(c_copy.get("page_number") or 0)
        page_figs = figs_by_page.get((pid, pno), [])
        if page_figs and not c_copy.get("figure_labels"):
            c_copy["figure_labels"] = [f["figure_label"] for f in page_figs if f.get("figure_label")]
            if not c_copy.get("location_label") and page_figs[0].get("location_label"):
                c_copy["location_label"] = page_figs[0]["location_label"]
            if not c_copy.get("original_section") and page_figs[0].get("section_name"):
                c_copy["original_section"] = page_figs[0]["section_name"]

        enriched.append(c_copy)
    return enriched


def _quick_workspace_reply(db: Session, project: Project, message: str) -> Optional[str]:
    has_chunks = (
        db.query(DocumentChunk.id)
        .filter(DocumentChunk.project_id == project.id)
        .first()
        is not None
    )
    if not has_chunks:
        return (
            "Your workspace does not have any indexed research papers yet.\n\n"
            "How to get started:\n"
            "1. Open 'Global Paper Discovery' in the sidebar to search, select, and save papers.\n"
            "2. Or open 'Workspace & PDF Upload' to upload your PDF documents.\n"
            "3. Once your papers are indexed, come back here and ask questions to get answers with page citations."
        )
    if GREETING_PATTERNS.match(message.strip()):
        return (
            "Hello! Your workspace papers are indexed and ready.\n\n"
            "Try asking questions such as:\n"
            "• What are the main methodologies and models used in these papers?\n"
            "• Which datasets and evaluation metrics are reported?\n"
            "• What limitations or future research directions do the authors state?"
        )
    if LANGUAGE_SWITCH_PATTERNS.search(message.strip()):
        papers = (
            db.query(Paper)
            .filter(Paper.project_id == project.id)
            .order_by(Paper.created_at.desc())
            .all()
        )
        lines = [
            f"Bilkul! Main aapse **Hinglish / Hindi** aur English dono me baat kar sakta hoon.",
            f"Aapke workspace **{project.title}** me abhi **{len(papers)}** saved paper(s) hain:",
        ]
        for idx, p in enumerate(papers[:7], 1):
            lines.append(f"{idx}. **{p.title}**")
        lines.append("\nAap inme se kisi bhi paper ke method, results, ya limitations ke baare me Hindi/Hinglish me pooch sakte ho!")
        return "\n".join(lines)
    if WORKSPACE_OVERVIEW_PATTERNS.search(message.strip()):
        papers = (
            db.query(Paper)
            .filter(Paper.project_id == project.id)
            .order_by(Paper.created_at.desc())
            .all()
        )
        if papers:
            lang_key = llm_service._detect_language_profile(message).get("lang_key", "english")
            if lang_key in ("hindi", "hinglish"):
                lines = [f"Aapke workspace **{project.title}** me abhi **{len(papers)}** saved paper(s) hain:\n"]
            else:
                lines = [f"Your workspace **{project.title}** currently has **{len(papers)}** saved paper(s):\n"]
            for idx, p in enumerate(papers, 1):
                meta_parts = [str(p.year)] if p.year else []
                if p.venue:
                    meta_parts.append(p.venue)
                meta_str = f" ({', '.join(meta_parts)})" if meta_parts else ""
                summary = (p.abstract or "").strip()
                if not summary and isinstance(p.extracted_findings, dict):
                    summary = str(p.extracted_findings.get("objective") or "").strip()
                snippet = f"\n  Summary: {summary[:180]}..." if summary else ""
                lines.append(f"{idx}. **{p.title}**{meta_str} — Status: `{p.ingestion_status}`{snippet}")
            if lang_key in ("hindi", "hinglish"):
                lines.append("\nAap inme se kisi bhi paper ke baare me specific sawal pooch sakte ho.")
            else:
                lines.append("\nYou can ask specific questions about any of these titles, methods, or findings.")
            return "\n".join(lines)
    return None


async def _retrieve_with_query_plan(
    db: Session,
    project_id: str,
    query: str,
    effective_provider: str,
    paper_ids: Optional[List[str]] = None,
    user_strategy: str = "hybrid",
    base_top_k: int = 5,
    trace: Optional[RAGPipelineTrace] = None,
    version_ids: Optional[List[str]] = None,
) -> tuple[QueryPlan, List[dict]]:
    """
    Phase 1 + Phase 2 + Phase 3 Retrieval Execution Helper:
    Runs Query Intelligence planning, selects strategy & budgets via RAGRouter,
    and executes adaptive/multi-query/hierarchical/multi-hop/graph retrieval + reranking.
    """
    if trace:
        trace.start_stage("query_intelligence")
    plan = await query_planner.plan(
        query=query,
        provider_override=effective_provider,
        paper_ids=paper_ids,
        base_top_k=base_top_k,
        user_strategy=user_strategy,
        use_llm_decomposition=False,
    )
    route_cfg = rag_router.select_execution_plan(plan, user_selected_strategy=user_strategy)
    if trace:
        trace.end_stage("query_intelligence")
        trace.metadata["intent"] = plan.intent
        trace.metadata["complexity"] = plan.complexity
        trace.metadata["strategy"] = route_cfg["strategy"]
        trace.metadata["sub_queries"] = list(route_cfg.get("queries") or [])
        trace.metadata["use_graph"] = bool(route_cfg.get("use_graph", False))
        trace.metadata["use_hierarchical_parents"] = bool(route_cfg.get("use_hierarchical_parents", False))
        trace.start_stage("retrieval")

    chunks = await run_in_threadpool(
        rag_orchestrator.retrieve_context,
        db=db,
        project_id=project_id,
        query=plan.normalized_query or query,
        paper_ids=paper_ids,
        strategy=route_cfg["strategy"],
        top_k=route_cfg["final_top_k"],
        queries=route_cfg["queries"],
        initial_top_k=route_cfg["initial_top_k"],
        rerank_top_n=route_cfg["rerank_top_n"],
        include_parent_context=route_cfg["use_hierarchical_parents"],
        use_graph=route_cfg.get("use_graph", False),
        max_hops=route_cfg.get("max_hops", 2),
        version_ids=version_ids,
        target_sections=route_cfg.get("target_sections") or plan.target_sections,
    )
    if trace:
        trace.end_stage("retrieval")
        trace.metadata["retrieved_count"] = len(chunks)
    return plan, chunks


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
        quick_msg = _quick_workspace_reply(db, project, data.message)
        if quick_msg:
            return {
                "id": f"asst-{project.id}",
                "role": "assistant",
                "content": quick_msg,
                "citations": []
            }

        effective_provider = data.provider or llm_service.get_user_provider(current_user.id)
        _, chunks = await _retrieve_with_query_plan(
            db=db,
            project_id=project.id,
            query=data.message,
            effective_provider=effective_provider,
            user_strategy="hybrid",
            base_top_k=3 if effective_provider == "ollama" else 4,
        )
        if chunks and len(chunks) > 0:
            citations = citation_builder.build_citations(chunks)
            llm_res = await llm_service.generate_grounded_answer(
                query=data.message,
                retrieved_passages=chunks,
                provider_override=effective_provider
            )
            return {
                "id": f"asst-{project.id}",
                "role": "assistant",
                "content": llm_res.get("answer", ""),
                "citations": [] if llm_res.get("insufficient_evidence") else citations
            }

    return {
        "id": "not-in-db",
        "role": "assistant",
        "content": "No indexed passages matched your query in your workspace. Upload or save relevant papers first.",
        "citations": []
    }

def _build_workspace_catalog_block(
    db: Session,
    project_id: str,
    paper_ids: Optional[List[str]] = None,
) -> str:
    """
    Build verified DB-grounded paper metadata & structural counts (page count, chunk count,
    sections, authors, year, DOI) so the assistant accurately answers structural questions
    such as 'how many pages are in this paper?' alongside semantic RAG queries.
    """
    pq = db.query(Paper).filter(Paper.project_id == project_id)
    if paper_ids:
        pq = pq.filter(Paper.id.in_(paper_ids))
    papers = pq.order_by(Paper.created_at.desc()).all()
    if not papers:
        return ""

    chunk_stats_rows = (
        db.query(
            DocumentChunk.paper_id,
            func.count(DocumentChunk.id),
            func.max(DocumentChunk.page_number),
        )
        .filter(DocumentChunk.project_id == project_id)
        .group_by(DocumentChunk.paper_id)
        .all()
    )
    chunk_stats = {row[0]: (int(row[1] or 0), int(row[2] or 0)) for row in chunk_stats_rows}

    sec_rows = (
        db.query(PaperSection.paper_id, PaperSection.section_name, PaperSection.end_page)
        .join(Paper, Paper.id == PaperSection.paper_id)
        .filter(Paper.project_id == project_id)
        .all()
    )
    sec_names_by_paper: dict = {}
    sec_max_page_by_paper: dict = {}
    for pid, sname, end_p in sec_rows:
        if sname and sname not in sec_names_by_paper.setdefault(pid, []):
            sec_names_by_paper[pid].append(sname)
        sec_max_page_by_paper[pid] = max(sec_max_page_by_paper.get(pid, 0), int(end_p or 0))

    lines = [
        "### Verified Workspace Paper Catalog & Page/Structure Metadata",
        f"Total Papers in Scope: {len(papers)}",
    ]
    for p in papers[:10]:
        chunk_cnt, max_chunk_p = chunk_stats.get(p.id, (0, 0))
        max_sec_p = sec_max_page_by_paper.get(p.id, 0)
        total_pages = max(max_chunk_p, max_sec_p, 1 if chunk_cnt > 0 else 0)
        authors_list = p.authors if isinstance(p.authors, list) else []
        authors_str = ", ".join(str(a) for a in authors_list[:4]) or "N/A"
        sections = [s for s in sec_names_by_paper.get(p.id, []) if s][:10]
        coverage_label = (
            f"{total_pages} indexed pages"
            if total_pages > 1
            else ("1 page / abstract summary" if chunk_cnt > 0 else "0 indexed pages")
        )
        lines.append(
            f"- Title: {p.title} | Year: {p.year or p.publication_year or 'N/A'} | "
            f"DOI: {p.doi or 'N/A'} | Authors: {authors_str} | "
            f"Page Count: {total_pages} ({coverage_label}) | Chunks: {chunk_cnt} | "
            f"Sections: {', '.join(sections) if sections else 'General'}"
        )
    return "\n".join(lines)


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
        if getattr(conversation, "is_locked", False):
            raise HTTPException(
                status_code=423,
                detail="This conversation is locked. Unlock it from the chat menu to send new messages.",
            )
        if conversation.title in ("New Chat", "Research Conversation", "") and chat_in.message.strip():
            conversation.title = chat_in.message.strip()[:60]
        conversation.updated_at = datetime.now(timezone.utc)
    else:
        conversation = Conversation(
            project_id=project.id,
            title=chat_in.message.strip()[:60] or "New Chat",
            updated_at=datetime.now(timezone.utc),
        )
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

    # 2. Fast-path check for empty workspace or simple conversational greetings
    effective_provider = chat_in.provider or llm_service.get_user_provider(current_user.id)
    if effective_provider not in VALID_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"Invalid provider. Choose from {sorted(VALID_PROVIDERS)}")

    quick_reply = _quick_workspace_reply(db, project, chat_in.message)
    if quick_reply is not None:
        assistant_msg = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=quick_reply,
            citations=[]
        )
        db.add(assistant_msg)
        db.commit()
        db.refresh(assistant_msg)
        return assistant_msg

    # 2.5 Layer 8 Temporal / Version-Aware Intent Resolution
    temporal_res = temporal_rag_resolver.resolve_for_project(
        db=db,
        project_id=project.id,
        query=chat_in.message,
        paper_ids=chat_in.paper_ids,
        conversation_version_context=conversation.version_context,
        explicit_request_context=chat_in.version_context,
    )
    if temporal_res.get("new_conversation_version_context") != conversation.version_context:
        conversation.version_context = temporal_res["new_conversation_version_context"]
        db.commit()

    temporal_info_payload = {
        "intent": temporal_res["intent"],
        "version_ids": temporal_res["version_ids"],
        "versions_used": list(temporal_res["version_meta_by_id"].values()),
        "ambiguous": temporal_res["ambiguous"],
        "retraction_warnings": temporal_res["retraction_warnings"],
        "correction_notices": temporal_res["correction_notices"],
        "comparison_payloads": temporal_res["comparison_payloads"],
        "conversation_version_context": conversation.version_context,
    }

    if temporal_res.get("ambiguous") and temporal_res.get("clarification_message"):
        clarify_msg = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=(
                "### Version Clarification Needed\n\n"
                + temporal_res["clarification_message"]
                + "\n\nPlease specify the exact version (for example, **v1**, **v2**, or select a version in the paper details view)."
            ),
            citations=[],
        )
        db.add(clarify_msg)
        db.commit()
        db.refresh(clarify_msg)
        setattr(clarify_msg, "temporal_info", temporal_info_payload)
        return clarify_msg

    scoped_version_ids: Optional[List[str]] = temporal_res["version_ids"] or None

    # 2.8 Resolve named paper(s) from query + extract real PDF graphs/figures if asked
    target_papers, effective_paper_ids, auto_paper_filtered = _resolve_named_papers_from_query(
        db=db,
        project_id=project.id,
        query=chat_in.message,
        explicit_paper_ids=chat_in.paper_ids,
    )
    wants_graphs = bool(GRAPH_FIGURE_QUERY_RE.search(chat_in.message or ""))
    extracted_figures: List[dict] = []
    if wants_graphs and target_papers:
        extracted_figures = await run_in_threadpool(
            figure_extractor.extract_for_papers,
            papers=target_papers,
            query=chat_in.message,
            max_total_figures=6,
            db=db,
        )
    figures_context_block = _format_figures_context_block(extracted_figures)

    # 3. Phase 1-3 Query Intelligence + Adaptive RAG Retrieval (with timeout & trace isolation)
    trace = RAGPipelineTrace(project_id=project.id, query=chat_in.message)
    trace.metadata["temporal_intent"] = temporal_res["intent"]
    trace.metadata["version_ids"] = temporal_res["version_ids"]
    if auto_paper_filtered:
        trace.metadata["resolved_paper_ids"] = effective_paper_ids
    if extracted_figures:
        trace.metadata["extracted_figures_count"] = len(extracted_figures)
    user_prefs = current_user.preferences if isinstance(current_user.preferences, dict) else {}
    pref_top_k = int(user_prefs.get("top_k", 5) or 5)
    top_k_val = min(pref_top_k, 3) if effective_provider == "ollama" else max(3, min(15, pref_top_k))
    try:
        plan, chunks = await asyncio.wait_for(
            _retrieve_with_query_plan(
                db=db,
                project_id=project.id,
                query=chat_in.message,
                effective_provider=effective_provider,
                paper_ids=effective_paper_ids,
                user_strategy=chat_in.strategy or "hybrid",
                base_top_k=top_k_val,
                trace=trace,
                version_ids=scoped_version_ids,
            ),
            timeout=75.0,
        )
        # If auto paper resolution was too strict and returned zero chunks, fall back to whole workspace
        if not chunks and auto_paper_filtered and effective_paper_ids:
            plan, chunks = await asyncio.wait_for(
                _retrieve_with_query_plan(
                    db=db,
                    project_id=project.id,
                    query=chat_in.message,
                    effective_provider=effective_provider,
                    paper_ids=None,
                    user_strategy=chat_in.strategy or "hybrid",
                    base_top_k=top_k_val,
                    trace=trace,
                    version_ids=scoped_version_ids,
                ),
                timeout=45.0,
            )
    except asyncio.TimeoutError:
        try:
            db.rollback()
        except Exception:
            pass
        trace.record_error("Retrieval stage timed out after 75s", timed_out=True)
        plan = await query_planner.plan(
            query=chat_in.message,
            provider_override=effective_provider,
            paper_ids=chat_in.paper_ids,
            base_top_k=top_k_val,
            user_strategy=chat_in.strategy or "hybrid",
            use_llm_decomposition=False,
        )
        chunks = []
    search_query = plan.normalized_query

    workspace_paper_titles = [
        p.title
        for p in db.query(Paper).filter(Paper.project_id == project.id).order_by(Paper.created_at.desc()).all()
    ]

    if wants_graphs and extracted_figures:
        chunks = _prioritize_figure_page_chunks(
            db=db,
            chunks=chunks,
            extracted_figures=extracted_figures,
            papers=target_papers,
        )
        chunks = _enrich_chunks_with_locations_and_figures(
            db=db,
            chunks=chunks,
            extracted_figures=extracted_figures,
        )

    if not chunks:
        if wants_graphs and extracted_figures:
            lang_key = llm_service._detect_language_profile(chat_in.message).get("lang_key", "english")
            if lang_key in ("hindi", "hinglish"):
                fig_lines = [f"Aapke paper(s) se **{len(extracted_figures)} real graph/figure(s)** fetch kiye gaye hain:\n"]
            else:
                fig_lines = [f"Found **{len(extracted_figures)} figure(s) / graph(s)** directly from your saved PDF paper(s):\n"]
            for idx, fg in enumerate(extracted_figures, 1):
                fig_lines.append(
                    f"{idx}. **{fg['figure_label']}** — *{fg['paper_title']}* (Page {fg['page_number']})\n"
                    f"   {fg['caption']}"
                )
            trace_payload = pipeline_tracer.record(trace.finalize())
            assistant_msg = Message(
                conversation_id=conversation.id,
                role="assistant",
                content="\n".join(fig_lines),
                citations=[],
                figures=extracted_figures,
            )
            db.add(assistant_msg)
            db.commit()
            db.refresh(assistant_msg)
            setattr(assistant_msg, "rag_trace", trace_payload)
            return assistant_msg

        no_match_res = await llm_service.generate_grounded_answer(
            query=chat_in.message,
            retrieved_passages=[],
            provider_override=effective_provider,
            workspace_papers=workspace_paper_titles,
            retrieval_query=search_query,
        )
        trace_payload = pipeline_tracer.record(trace.finalize())
        assistant_msg = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=no_match_res["answer"],
            citations=[],
            figures=[],
        )
        db.add(assistant_msg)
        db.commit()
        db.refresh(assistant_msg)
        setattr(assistant_msg, "rag_trace", trace_payload)
        return assistant_msg

    workspace_catalog_block = _build_workspace_catalog_block(
        db=db,
        project_id=project.id,
        paper_ids=effective_paper_ids,
    )
    if figures_context_block:
        workspace_catalog_block = (
            f"{workspace_catalog_block}\n\n{figures_context_block}"
            if workspace_catalog_block
            else figures_context_block
        )

    # 4. Layer 4 Evidence Analysis & Layer 5 Compression
    trace.start_stage("evidence_analysis")
    evidence_bundle = await run_in_threadpool(
        evidence_analyzer.analyze_and_augment,
        db=db,
        project_id=project.id,
        query=chat_in.message,
        chunks=chunks,
        intent=plan.intent,
        needs_counter_evidence=plan.retrieval_budget.needs_counter_evidence,
        paper_ids=effective_paper_ids,
        retrieve_fn=rag_orchestrator.retrieve_context,
    )
    trace.end_stage("evidence_analysis")

    trace.start_stage("context_compression")
    enriched_evidence_chunks = _enrich_chunks_with_locations_and_figures(
        db=db,
        chunks=evidence_bundle["chunks"],
        extracted_figures=extracted_figures,
    )
    prepared_ctx = context_compressor.prepare_context(
        query=chat_in.message,
        chunks=enriched_evidence_chunks,
        evidence_bundle=evidence_bundle,
        provider=effective_provider,
        workspace_catalog=workspace_catalog_block,
    )
    trace.end_stage("context_compression")
    comp_stats = prepared_ctx.get("stats") or {}
    trace.metadata["deduped_count"] = comp_stats.get("deduped_count", 0)
    trace.metadata["selected_count"] = comp_stats.get("selected_count", 0)
    trace.metadata["estimated_tokens"] = comp_stats.get("estimated_tokens", 0)
    trace.metadata["token_budget"] = comp_stats.get("token_budget", 0)
    trace.metadata["papers_represented"] = comp_stats.get("papers_represented", 0)

    selected_chunks = prepared_ctx["selected_chunks"] or chunks

    # Build strict citation cards synced 1-to-1 with [Source N] in compressed_context
    citations = citation_builder.build_citations(selected_chunks)

    # 5. Layer 6 Grounded Synthesis using per-request or per-user LLM provider (bounded timeout)
    version_guidance_parts: List[str] = []
    if temporal_res.get("retraction_warnings"):
        version_guidance_parts.append(
            "### Publication Status Warning\n" + "\n".join(f"- {w}" for w in temporal_res["retraction_warnings"])
        )
    if temporal_res.get("correction_notices"):
        version_guidance_parts.append(
            "### Correction Notice\n" + "\n".join(f"- {c}" for c in temporal_res["correction_notices"])
        )
    if temporal_res.get("comparison_context_markdown"):
        version_guidance_parts.append(temporal_res["comparison_context_markdown"])
    version_guidance_block = "\n\n".join(version_guidance_parts) if version_guidance_parts else None

    trace.start_stage("llm_synthesis")
    try:
        llm_res = await asyncio.wait_for(
            llm_service.generate_grounded_answer(
                query=chat_in.message,
                retrieved_passages=selected_chunks,
                provider_override=effective_provider,
                workspace_papers=workspace_paper_titles,
                retrieval_query=search_query,
                compressed_context=prepared_ctx["compressed_context"],
                evidence_summary=evidence_bundle["summary"],
                query_intent=plan.intent,
                workspace_catalog=workspace_catalog_block,
                version_guidance=version_guidance_block,
            ),
            timeout=60.0,
        )
    except asyncio.TimeoutError:
        trace.record_error("LLM synthesis timed out after 60s", timed_out=True)
        llm_res = {
            "answer": (
                "The LLM synthesis step timed out while processing your request. "
                "Please review the retrieved source cards below or retry with a more focused query."
            ),
            "provider": effective_provider,
            "insufficient_evidence": False,
        }
    trace.end_stage("llm_synthesis")

    # 6. Layer 7 Answer & Citation Verification (bounded max-1 retry on critical citation/numeric issues)
    trace.start_stage("answer_verification")
    verification_report = answer_verifier.verify_answer(
        answer=llm_res["answer"],
        query=chat_in.message,
        selected_chunks=selected_chunks,
        insufficient_evidence=bool(llm_res.get("insufficient_evidence")),
        extra_context_text=workspace_catalog_block,
    )
    if (
        verification_report.get("needs_retry")
        and not llm_res.get("insufficient_evidence")
        and not trace.metadata.get("timed_out")
        and llm_res.get("provider") != "mock"
    ):
        trace.metadata["retried"] = True
        try:
            retry_res = await asyncio.wait_for(
                llm_service.generate_grounded_answer(
                    query=chat_in.message,
                    retrieved_passages=selected_chunks,
                    provider_override=effective_provider,
                    workspace_papers=workspace_paper_titles,
                    retrieval_query=search_query,
                    compressed_context=prepared_ctx["compressed_context"],
                    evidence_summary=evidence_bundle["summary"],
                    query_intent=plan.intent,
                    strict_verification_retry=True,
                    workspace_catalog=workspace_catalog_block,
                    version_guidance=version_guidance_block,
                ),
                timeout=45.0,
            )
            retry_report = answer_verifier.verify_answer(
                answer=retry_res["answer"],
                query=chat_in.message,
                selected_chunks=selected_chunks,
                insufficient_evidence=bool(retry_res.get("insufficient_evidence")),
                extra_context_text=workspace_catalog_block,
            )
            if retry_report["faithfulness_score"] >= verification_report["faithfulness_score"]:
                llm_res = retry_res
                verification_report = retry_report
        except asyncio.TimeoutError:
            trace.record_error("Verification retry timed out after 45s", timed_out=True)

    trace.end_stage("answer_verification")
    trace.metadata["faithfulness_score"] = verification_report.get("faithfulness_score")
    trace.metadata["verification_passed"] = verification_report.get("passed")
    trace_payload = pipeline_tracer.record(trace.finalize())

    final_answer = (
        llm_res["answer"]
        if llm_res.get("insufficient_evidence")
        else answer_verifier.sanitize_answer(
            answer=llm_res["answer"],
            verification_report=verification_report,
            selected_chunks=selected_chunks,
        )
    )

    # Prepend explicit retraction warning if applicable and not already prominent
    if temporal_res.get("retraction_warnings") and "Retraction" not in final_answer:
        final_answer = (
            "> **Retraction Notice:** " + " ".join(temporal_res["retraction_warnings"]) + "\n\n" + final_answer
        )

    # 7. Save Assistant Message
    assistant_msg = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=final_answer,
        citations=[] if llm_res.get("insufficient_evidence") else citations,
        figures=[] if (llm_res.get("insufficient_evidence") and not extracted_figures) else extracted_figures,
    )
    db.add(assistant_msg)
    db.commit()
    db.refresh(assistant_msg)
    setattr(assistant_msg, "verification", verification_report)
    setattr(assistant_msg, "rag_trace", trace_payload)
    setattr(assistant_msg, "temporal_info", temporal_info_payload)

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

@router.get("/project/{project_id}/traces")
def get_project_rag_traces(
    project_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return recent 7-layer RAG execution traces strictly for the owned project."""
    project = verify_project_ownership(db, project_id, current_user)
    return {
        "project_id": project.id,
        "traces": pipeline_tracer.get_project_traces(project.id, limit=limit),
    }


@router.get("/project/{project_id}/conversations", response_model=List[ConversationSummaryResponse])
def list_project_conversations(
    project_id: str,
    include_archived: bool = Query(default=False),
    q: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List conversations for an owned project, pinned first then newest activity."""
    project = verify_project_ownership(db, project_id, current_user)
    query = db.query(Conversation).filter(Conversation.project_id == project.id)
    if not include_archived:
        query = query.filter(Conversation.is_archived == False)
    else:
        query = query.filter(Conversation.is_archived == True)
    if q and q.strip():
        query = query.filter(Conversation.title.ilike(f"%{q.strip()}%"))

    convs = (
        query.order_by(
            Conversation.is_pinned.desc(),
            Conversation.updated_at.desc(),
            Conversation.created_at.desc(),
        )
        .limit(100)
        .all()
    )
    conv_ids = [c.id for c in convs]
    counts_map = {}
    if conv_ids:
        rows = (
            db.query(Message.conversation_id, func.count(Message.id))
            .filter(Message.conversation_id.in_(conv_ids))
            .group_by(Message.conversation_id)
            .all()
        )
        counts_map = {cid: int(cnt or 0) for cid, cnt in rows}

    return [
        ConversationSummaryResponse(
            id=c.id,
            project_id=c.project_id,
            title=c.title or "New Chat",
            is_pinned=bool(c.is_pinned),
            is_archived=bool(c.is_archived),
            is_locked=bool(c.is_locked),
            message_count=counts_map.get(c.id, 0),
            created_at=c.created_at,
            updated_at=c.updated_at or c.created_at,
        )
        for c in convs
    ]


@router.post("/conversations", response_model=ConversationSummaryResponse)
def create_project_conversation(
    payload: ConversationCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = verify_project_ownership(db, payload.project_id, current_user)
    now = datetime.now(timezone.utc)
    conv = Conversation(
        project_id=project.id,
        title=(payload.title or "New Chat").strip()[:80] or "New Chat",
        created_at=now,
        updated_at=now,
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return ConversationSummaryResponse(
        id=conv.id,
        project_id=conv.project_id,
        title=conv.title,
        is_pinned=False,
        is_archived=False,
        is_locked=False,
        message_count=0,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.patch("/conversations/{conversation_id}", response_model=ConversationSummaryResponse)
def update_conversation(
    conversation_id: str,
    payload: ConversationUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    verify_project_ownership(db, conv.project_id, current_user)

    if payload.title is not None:
        cleaned = payload.title.strip()
        if not cleaned:
            raise HTTPException(status_code=400, detail="Conversation title cannot be empty.")
        conv.title = cleaned[:100]
    if payload.is_pinned is not None:
        conv.is_pinned = bool(payload.is_pinned)
    if payload.is_archived is not None:
        conv.is_archived = bool(payload.is_archived)
        if conv.is_archived:
            conv.is_pinned = False
    if payload.is_locked is not None:
        conv.is_locked = bool(payload.is_locked)
    if payload.target_project_id and payload.target_project_id != conv.project_id:
        target_proj = verify_project_ownership(db, payload.target_project_id, current_user)
        conv.project_id = target_proj.id

    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(conv)
    msg_cnt = db.query(func.count(Message.id)).filter(Message.conversation_id == conv.id).scalar() or 0
    return ConversationSummaryResponse(
        id=conv.id,
        project_id=conv.project_id,
        title=conv.title or "New Chat",
        is_pinned=bool(conv.is_pinned),
        is_archived=bool(conv.is_archived),
        is_locked=bool(conv.is_locked),
        message_count=int(msg_cnt),
        created_at=conv.created_at,
        updated_at=conv.updated_at or conv.created_at,
    )


@router.delete("/conversations/{conversation_id}")
def delete_single_conversation(
    conversation_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    verify_project_ownership(db, conv.project_id, current_user)
    if getattr(conv, "is_locked", False):
        raise HTTPException(
            status_code=423,
            detail="Conversation is locked. Unlock it before deleting.",
        )
    db.delete(conv)
    db.commit()
    return {"status": "deleted", "conversation_id": conversation_id}


@router.get("/project/{project_id}/history")
def get_project_chat_history(
    project_id: str,
    conversation_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = verify_project_ownership(db, project_id, current_user)
    if conversation_id:
        conv = (
            db.query(Conversation)
            .filter(Conversation.id == conversation_id, Conversation.project_id == project.id)
            .first()
        )
    else:
        conv = (
            db.query(Conversation)
            .filter(Conversation.project_id == project.id, Conversation.is_archived == False)
            .order_by(Conversation.updated_at.desc(), Conversation.created_at.desc())
            .first()
        )
    if not conv:
        return {"conversation_id": None, "messages": []}

    msgs = (
        db.query(Message)
        .filter(Message.conversation_id == conv.id)
        .order_by(Message.created_at.asc())
        .all()
    )
    return {
        "conversation_id": conv.id,
        "title": conv.title,
        "is_pinned": bool(conv.is_pinned),
        "is_archived": bool(conv.is_archived),
        "is_locked": bool(conv.is_locked),
        "messages": [
            {
                "id": m.id,
                "conversation_id": m.conversation_id,
                "role": m.role,
                "content": m.content,
                "citations": m.citations or [],
                "figures": getattr(m, "figures", None) or [],
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ],
    }


@router.delete("/project/{project_id}/history")
def clear_project_chat_history(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = verify_project_ownership(db, project_id, current_user)
    convs = db.query(Conversation).filter(Conversation.project_id == project.id).all()
    for c in convs:
        db.delete(c)
    db.commit()
    return {"status": "cleared"}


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

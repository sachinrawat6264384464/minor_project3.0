from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import numpy as np

from app.db.session import get_db
from app.models.user import User
from app.models.paper import Paper
from app.models.chunk import DocumentChunk
from app.rag.embeddings import embedding_service
from app.services.llm_service import llm_service
from app.services.paper_discovery import discovery_service
from app.api.routes.auth import get_current_user, verify_project_ownership

router = APIRouter()


class NoveltyCheckRequest(BaseModel):
    project_id: str
    proposed_title: str
    proposed_abstract: str
    proposed_methodology: Optional[str] = None


class PriorArtMatch(BaseModel):
    paper_title: str
    year: int
    similarity_percent: int
    matched_section: str
    overlapping_excerpt: str
    novelty_threat_level: str


class NoveltyCheckResponse(BaseModel):
    novelty_score: int
    verdict: str
    confidence: float
    closest_prior_art: List[PriorArtMatch]
    synthesized_review: str
    key_differentiators: List[str]
    suggested_refinements: List[str]


def _cosine_sim(a: np.ndarray, vec_raw: Any) -> float:
    if vec_raw is None:
        return 0.0
    try:
        b = np.array(list(vec_raw), dtype=np.float32)
        norm_b = np.linalg.norm(b)
        if norm_b <= 0:
            return 0.0
        return float(np.dot(a, b / norm_b))
    except Exception:
        return 0.0


@router.post("/check", response_model=NoveltyCheckResponse)
async def check_thesis_novelty(
    req: NoveltyCheckRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    verify_project_ownership(db, req.project_id, current_user)

    proposal_text = f"{req.proposed_title}. {req.proposed_abstract}"
    if req.proposed_methodology:
        proposal_text += f" Methodology: {req.proposed_methodology}"

    # 1. Embed proposed idea (384-d BGE-small)
    proposal_vec = embedding_service.embed_query(proposal_text)
    proposal_np = np.array(proposal_vec, dtype=np.float32)
    norm_p = np.linalg.norm(proposal_np)
    if norm_p > 0:
        proposal_np = proposal_np / norm_p

    # 2. Score against indexed chunks strictly scoped to this project
    papers_by_id = {
        p.id: p
        for p in db.query(Paper).filter(Paper.project_id == req.project_id).all()
    }
    chunks = db.query(DocumentChunk).filter(DocumentChunk.project_id == req.project_id).all()
    prior_matches: List[Dict[str, Any]] = []
    max_sim = 0.0

    for c in chunks:
        vec_source = c.embedding if c.embedding else getattr(c, "embedding_vec", None)
        sim = _cosine_sim(proposal_np, vec_source)
        if sim > max_sim:
            max_sim = sim
        if sim > 0.25:
            paper = papers_by_id.get(c.paper_id)
            p_title = paper.title if paper else "Indexed Workspace Paper"
            p_year = paper.year if paper and paper.year else 2024
            sim_pct = max(1, min(99, int(round(sim * 100))))

            threat = "LOW"
            if sim_pct >= 75:
                threat = "CRITICAL OVERLAP"
            elif sim_pct >= 55:
                threat = "MODERATE OVERLAP"

            prior_matches.append({
                "paper_title": p_title,
                "year": p_year,
                "similarity_percent": sim_pct,
                "matched_section": c.section_name or "Indexed Passage",
                "overlapping_excerpt": (c.content[:220] + "...") if len(c.content) > 220 else c.content,
                "novelty_threat_level": threat,
                "raw_sim": sim,
            })

    # 3. Cross-check against global OpenAlex publications (250M+ works)
    try:
        global_papers = await discovery_service.search_openalex(req.proposed_title, limit=4)
        texts_to_embed = [
            f"{gp.get('title', '')}. {gp.get('abstract') or ''}".strip()
            for gp in global_papers
            if gp.get("title")
        ]
        if texts_to_embed:
            global_vecs = embedding_service.embed_documents(texts_to_embed)
            for gp, g_vec in zip(global_papers, global_vecs):
                sim = _cosine_sim(proposal_np, g_vec)
                if sim > max_sim:
                    max_sim = sim
                if sim > 0.30:
                    sim_pct = max(1, min(99, int(round(sim * 100))))
                    threat = "CRITICAL OVERLAP" if sim_pct >= 75 else ("MODERATE OVERLAP" if sim_pct >= 55 else "LOW")
                    excerpt = gp.get("abstract") or f"Global OpenAlex record: {gp.get('title')}"
                    prior_matches.append({
                        "paper_title": gp["title"],
                        "year": gp.get("year") or 2024,
                        "similarity_percent": sim_pct,
                        "matched_section": "Global Literature (OpenAlex)",
                        "overlapping_excerpt": (excerpt[:220] + "...") if len(excerpt) > 220 else excerpt,
                        "novelty_threat_level": threat,
                        "raw_sim": sim,
                    })
    except Exception as exc:
        print(f"Global OpenAlex novelty cross-check note: {exc}")

    # Deduplicate by paper title keeping highest similarity
    prior_matches.sort(key=lambda x: x["raw_sim"], reverse=True)
    seen_titles = set()
    unique_matches: List[Dict[str, Any]] = []
    for m in prior_matches:
        key = m["paper_title"].strip().lower()
        if key not in seen_titles:
            seen_titles.add(key)
            unique_matches.append(m)
        if len(unique_matches) >= 5:
            break

    # Calculate 0-100% Novelty Score transparently from observed max similarity
    novelty_score = max(5, min(95, int(round((1.0 - max_sim) * 100)))) if unique_matches else 92

    if novelty_score >= 70:
        verdict = "High Novelty — Strong Dissertation / Publication Potential"
    elif novelty_score >= 45:
        verdict = "Moderate Novelty — Partial Overlap with Existing Baselines"
    else:
        verdict = "High Risk of Duplication — Substantial Prior-Art Overlap"

    if unique_matches:
        review_context = [
            {
                "paper": {"title": m["paper_title"]},
                "page_number": 1,
                "section_name": m["matched_section"],
                "content": m["overlapping_excerpt"],
                "dense_score": m["raw_sim"],
                "sparse_score": 0.1,
            }
            for m in unique_matches
        ]
        review_query = f"Evaluate the novelty of '{req.proposed_title}' against closest prior-art."
        llm_res = await llm_service.generate_grounded_answer(review_query, review_context)
        synthesized_review = llm_res.get("answer", "")
    else:
        synthesized_review = (
            f"No overlapping prior-art passages exceeded the similarity threshold across the {len(chunks)} indexed "
            f"workspace chunk(s) or global search for '{req.proposed_title}'."
        )

    top_match_title = unique_matches[0]["paper_title"] if unique_matches else "existing literature baselines"
    key_diffs = [
        f"Distinctive framing of '{req.proposed_title[:55]}' compared to {top_match_title[:55]}",
        (
            f"Observed peak semantic overlap is {int(round(max_sim * 100))}% across {len(chunks)} workspace chunks"
            if chunks
            else "No workspace chunks overlapped; evaluated against proposed methodology"
        ),
        (
            f"Explicit methodological differentiation: {req.proposed_methodology[:80]}"
            if req.proposed_methodology
            else "Add explicit experimental methodology details to sharpen prior-art differentiation"
        ),
    ]

    refinements = [
        f"Contrast ablation results directly against {top_match_title[:65]}",
        "Report reproducible evaluation metrics across out-of-distribution test splits",
        "Document limitations, latency, and dataset constraints transparently",
    ]

    confidence = round(min(0.95, 0.65 + (0.25 if chunks else 0.0) + (0.05 if unique_matches else 0.0)), 2)

    return {
        "novelty_score": novelty_score,
        "verdict": verdict,
        "confidence": confidence,
        "closest_prior_art": [
            PriorArtMatch(
                paper_title=m["paper_title"],
                year=m["year"],
                similarity_percent=m["similarity_percent"],
                matched_section=m["matched_section"],
                overlapping_excerpt=m["overlapping_excerpt"],
                novelty_threat_level=m["novelty_threat_level"],
            )
            for m in unique_matches
        ],
        "synthesized_review": synthesized_review,
        "key_differentiators": key_diffs,
        "suggested_refinements": refinements,
    }

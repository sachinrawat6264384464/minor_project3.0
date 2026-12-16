from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone
import math
import re

from app.db.session import get_db
from app.models.user import User
from app.models.project import Project
from app.models.paper import Paper, PaperSection, PaperAnalysis
from app.models.chunk import DocumentChunk
from app.schemas.paper import PaperCompareRequest, PaperComparisonResult
from app.api.routes.auth import get_current_user, verify_project_ownership

router = APIRouter()

FOCUS_WEIGHTS: Dict[str, Dict[str, float]] = {
    "balanced": {
        "methodology": 0.25,
        "relevance": 0.25,
        "impact": 0.20,
        "compliance": 0.20,
        "evidence": 0.10,
    },
    "methodology": {
        "methodology": 0.40,
        "relevance": 0.20,
        "impact": 0.10,
        "compliance": 0.20,
        "evidence": 0.10,
    },
    "impact": {
        "methodology": 0.15,
        "relevance": 0.20,
        "impact": 0.40,
        "compliance": 0.15,
        "evidence": 0.10,
    },
    "recency": {
        "methodology": 0.20,
        "relevance": 0.25,
        "impact": 0.30,
        "compliance": 0.15,
        "evidence": 0.10,
    },
    "reproducibility": {
        "methodology": 0.25,
        "relevance": 0.15,
        "impact": 0.10,
        "compliance": 0.40,
        "evidence": 0.10,
    },
}


class PaperRankRequest(BaseModel):
    project_id: Optional[str] = None  # None or "all" compares all papers across all user workspaces
    top_n: int = Field(default=5, ge=1, le=100)
    research_goal: Optional[str] = None
    focus_mode: str = "balanced"


class ScoreBreakdown(BaseModel):
    methodology: float
    relevance: float
    impact: float
    compliance: float
    evidence: float


class RankedPaperComparisonItem(BaseModel):
    rank: int
    is_top_pick: bool
    paper_id: str
    project_id: str
    project_title: str
    title: str
    authors: List[str]
    year: Optional[int] = None
    venue: Optional[str] = None
    doi: Optional[str] = None
    citation_count: int = 0
    is_open_access: bool = False
    ingestion_status: str = "PENDING"
    composite_score: float
    score_breakdown: ScoreBreakdown
    academic_rules_passed: List[str]
    academic_rules_missing: List[str]
    selection_reason: str
    objective: str
    methodology: str
    dataset: str
    evaluation_metrics: str
    results: str
    limitations: str
    future_work: str


class PaperRankResponse(BaseModel):
    scope_label: str
    focus_mode: str
    research_goal: str
    total_papers_evaluated: int
    top_n_requested: int
    avg_top_score: float
    full_compliance_count: int
    evaluation_criteria: List[str]
    top_papers: List[RankedPaperComparisonItem]
    all_ranked_papers: List[RankedPaperComparisonItem]


def _extract_field_text(findings: Dict[str, Any], analysis_data: Dict[str, Any], *keys: str) -> str:
    """Resolve the richest non-empty text field from structured analysis or paper findings."""
    for src in (analysis_data, findings):
        if not isinstance(src, dict):
            continue
        for key in keys:
            val = src.get(key)
            if isinstance(val, dict):
                text = val.get("summary") or val.get("text") or val.get("value")
                if text and str(text).strip():
                    return str(text).strip()
            elif isinstance(val, list) and val:
                joined = ", ".join(str(v) for v in val if v)
                if joined.strip():
                    return joined.strip()
            elif isinstance(val, str) and val.strip():
                return val.strip()
    return ""


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", (text or "").lower()))


def _score_paper(
    paper: Paper,
    project: Project,
    analysis_data: Dict[str, Any],
    section_names: set[str],
    chunk_count: int,
    goal_text: str,
    focus_mode: str,
    current_year: int,
) -> Dict[str, Any]:
    findings = paper.extracted_findings if isinstance(paper.extracted_findings, dict) else {}

    objective = _extract_field_text(findings, analysis_data, "objective", "research_objective", "problem_statement") or (paper.abstract or "Not reported")
    methodology = _extract_field_text(findings, analysis_data, "methodology", "models", "models_used", "proposed_method") or "Not explicitly extracted"
    dataset = _extract_field_text(findings, analysis_data, "dataset", "datasets", "benchmarks") or "Not explicitly reported"
    evaluation_metrics = _extract_field_text(findings, analysis_data, "evaluation_metrics", "metrics") or "Not explicitly reported"
    results = _extract_field_text(findings, analysis_data, "results", "key_findings") or "Not explicitly reported"
    limitations = _extract_field_text(findings, analysis_data, "limitations", "threats_to_validity") or "Not disclosed in metadata"
    future_work = _extract_field_text(findings, analysis_data, "future_work", "open_challenges") or "Not explicitly reported"

    # 1. Methodology & Architecture Rigor (0-100)
    meth_score = 18.0
    if methodology != "Not explicitly extracted":
        meth_score += 32.0 + min(15.0, len(methodology.split()) * 0.4)
    elif "methodology" in section_names:
        meth_score += 22.0
    if dataset != "Not explicitly reported":
        meth_score += 18.0
    if evaluation_metrics != "Not explicitly reported":
        meth_score += 17.0
    meth_score = min(100.0, meth_score)

    # 2. Topic & Research Goal Alignment (0-100)
    effective_goal = goal_text.strip() or f"{project.research_topic or ''} {project.primary_question or ''}".strip()
    goal_tokens = _tokenize(effective_goal)
    paper_corpus = f"{paper.title} {paper.abstract or ''} {objective} {methodology} {dataset}".lower()
    paper_tokens = _tokenize(paper_corpus)
    if goal_tokens:
        overlap_ratio = len(goal_tokens & paper_tokens) / max(1, len(goal_tokens))
        title_overlap = len(goal_tokens & _tokenize(paper.title)) / max(1, len(goal_tokens))
        phrase_bonus = 18.0 if effective_goal.lower() in paper_corpus else 0.0
        rel_score = min(100.0, 22.0 + overlap_ratio * 58.0 + title_overlap * 28.0 + phrase_bonus)
    else:
        rel_score = 70.0

    # 3. Academic Impact & Recency (0-100)
    citations = max(0, int(paper.citation_count or 0))
    citation_component = min(55.0, math.log1p(citations) * 10.5)
    year_val = paper.year or 0
    if year_val >= current_year - 1:
        recency_component = 35.0
    elif year_val >= current_year - 3:
        recency_component = 28.0
    elif year_val >= current_year - 6:
        recency_component = 20.0
    elif year_val > 0:
        recency_component = 12.0
    else:
        recency_component = 8.0
    venue_component = 10.0 if (paper.venue and paper.venue.strip()) else 0.0
    if focus_mode == "recency":
        impact_score = min(100.0, recency_component * 2.1 + citation_component * 0.4 + venue_component)
    else:
        impact_score = min(100.0, citation_component + recency_component + venue_component)

    # 4. Academic Rules & Reproducibility Compliance (5 concrete rules -> 0-100)
    rules_passed: List[str] = []
    rules_missing: List[str] = []

    if paper.doi and str(paper.doi).strip():
        rules_passed.append("DOI Verified")
    else:
        rules_missing.append("Missing DOI")

    if paper.authors and len(paper.authors) > 0:
        rules_passed.append("Authors Attributed")
    else:
        rules_missing.append("Missing Authors")

    if paper.venue and str(paper.venue).strip():
        rules_passed.append("Peer Venue Cited")
    else:
        rules_missing.append("Missing Venue")

    if limitations != "Not disclosed in metadata" or "limitations" in section_names:
        rules_passed.append("Limitations Disclosed")
    else:
        rules_missing.append("Limitations Not Extracted")

    if paper.ingestion_status == "INDEXED" or paper.is_open_access or chunk_count > 0:
        rules_passed.append("Full-Text / Open Access")
    else:
        rules_missing.append("Abstract Only (Not Indexed)")

    compliance_score = (len(rules_passed) / 5.0) * 100.0

    # 5. Empirical Results & Future Scope Evidence (0-100)
    evidence_score = 20.0
    if paper.abstract and len(paper.abstract.strip()) >= 80:
        evidence_score += 25.0
    if results != "Not explicitly reported":
        evidence_score += 30.0
    if future_work != "Not explicitly reported":
        evidence_score += 15.0
    if chunk_count > 0 or len(section_names) >= 3:
        evidence_score += 10.0
    evidence_score = min(100.0, evidence_score)

    weights = FOCUS_WEIGHTS.get(focus_mode, FOCUS_WEIGHTS["balanced"])
    composite = round(
        weights["methodology"] * meth_score
        + weights["relevance"] * rel_score
        + weights["impact"] * impact_score
        + weights["compliance"] * compliance_score
        + weights["evidence"] * evidence_score,
        1,
    )

    reasons = []
    if meth_score >= 65:
        reasons.append("strong methodology/dataset specification")
    if rel_score >= 70:
        reasons.append("high research goal alignment")
    if citations >= 20:
        reasons.append(f"{citations} scholarly citations")
    if len(rules_passed) >= 4:
        reasons.append(f"{len(rules_passed)}/5 academic compliance rules passed")
    if not reasons:
        reasons.append("matches core project metadata & baseline abstract coverage")

    return {
        "paper_id": paper.id,
        "project_id": project.id,
        "project_title": project.title,
        "title": paper.title,
        "authors": paper.authors or [],
        "year": paper.year,
        "venue": paper.venue,
        "doi": paper.doi,
        "citation_count": citations,
        "is_open_access": bool(paper.is_open_access),
        "ingestion_status": paper.ingestion_status or "PENDING",
        "composite_score": composite,
        "score_breakdown": ScoreBreakdown(
            methodology=round(meth_score, 1),
            relevance=round(rel_score, 1),
            impact=round(impact_score, 1),
            compliance=round(compliance_score, 1),
            evidence=round(evidence_score, 1),
        ),
        "academic_rules_passed": rules_passed,
        "academic_rules_missing": rules_missing,
        "selection_reason": "Selected for " + ", ".join(reasons) + ".",
        "objective": objective,
        "methodology": methodology,
        "dataset": dataset,
        "evaluation_metrics": evaluation_metrics,
        "results": results,
        "limitations": limitations,
        "future_work": future_work,
    }


@router.post("/rank", response_model=PaperRankResponse)
def compare_and_rank_papers(
    req: PaperRankRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Compare all papers in a selected workspace or across the entire user database,
    apply academic rules, methodology rigor, citation impact, and goal alignment,
    and return the Top-N highest-ranked papers alongside the full comparison matrix.
    """
    focus_mode = (req.focus_mode or "balanced").strip().lower()
    if focus_mode not in FOCUS_WEIGHTS:
        focus_mode = "balanced"

    use_all_projects = not req.project_id or req.project_id.strip().lower() == "all"
    if use_all_projects:
        projects = db.query(Project).filter(Project.user_id == current_user.id).all()
        scope_label = f"All Saved Database Papers ({len(projects)} workspaces)"
    else:
        proj = verify_project_ownership(db, req.project_id, current_user)
        projects = [proj]
        scope_label = f"Workspace: {proj.title}"

    project_map = {p.id: p for p in projects}
    if not project_map:
        return PaperRankResponse(
            scope_label=scope_label,
            focus_mode=focus_mode,
            research_goal=req.research_goal or "",
            total_papers_evaluated=0,
            top_n_requested=req.top_n,
            avg_top_score=0.0,
            full_compliance_count=0,
            evaluation_criteria=[
                "Methodology & Dataset Depth",
                "Research Goal Alignment",
                "Citation Impact & Recency",
                "Academic Compliance Rules (DOI, Authors, Venue, Limitations, Full-Text)",
                "Empirical Results & Future Work",
            ],
            top_papers=[],
            all_ranked_papers=[],
        )

    papers = db.query(Paper).filter(Paper.project_id.in_(list(project_map.keys()))).all()
    paper_ids = [p.id for p in papers]

    # Batch-fetch sections, chunk counts, and active structured analyses to avoid N+1 queries
    sections_by_paper: Dict[str, set[str]] = {}
    chunks_by_paper: Dict[str, int] = {}
    analysis_by_paper: Dict[str, Dict[str, Any]] = {}

    if paper_ids:
        for pid, sec_name in db.query(PaperSection.paper_id, PaperSection.section_name).filter(
            PaperSection.paper_id.in_(paper_ids)
        ).all():
            sections_by_paper.setdefault(pid, set()).add((sec_name or "").strip().lower())

        for pid, cnt in (
            db.query(DocumentChunk.paper_id, func.count(DocumentChunk.id))
            .filter(DocumentChunk.paper_id.in_(paper_ids))
            .group_by(DocumentChunk.paper_id)
            .all()
        ):
            chunks_by_paper[pid] = int(cnt or 0)

        for ana in (
            db.query(PaperAnalysis)
            .filter(PaperAnalysis.paper_id.in_(paper_ids), PaperAnalysis.is_active == True)
            .all()
        ):
            if isinstance(ana.extraction_data, dict):
                analysis_by_paper[ana.paper_id] = ana.extraction_data

    current_year = datetime.now(timezone.utc).year
    goal_text = (req.research_goal or "").strip()

    evaluated = [
        _score_paper(
            paper=p,
            project=project_map[p.project_id],
            analysis_data=analysis_by_paper.get(p.id, {}),
            section_names=sections_by_paper.get(p.id, set()),
            chunk_count=chunks_by_paper.get(p.id, 0),
            goal_text=goal_text,
            focus_mode=focus_mode,
            current_year=current_year,
        )
        for p in papers
    ]

    evaluated.sort(
        key=lambda item: (
            item["composite_score"],
            item["citation_count"],
            item["year"] or 0,
            item["title"],
        ),
        reverse=True,
    )

    effective_top_n = min(req.top_n, len(evaluated)) if evaluated else 0
    ranked_items: List[RankedPaperComparisonItem] = []
    for idx, item in enumerate(evaluated, start=1):
        ranked_items.append(
            RankedPaperComparisonItem(
                rank=idx,
                is_top_pick=idx <= effective_top_n,
                **item,
            )
        )

    top_items = ranked_items[:effective_top_n]
    avg_top_score = (
        round(sum(t.composite_score for t in top_items) / len(top_items), 1)
        if top_items
        else 0.0
    )
    full_compliance_count = sum(1 for item in ranked_items if len(item.academic_rules_passed) >= 4)

    return PaperRankResponse(
        scope_label=scope_label,
        focus_mode=focus_mode,
        research_goal=goal_text or "Automatic Workspace Topic Alignment",
        total_papers_evaluated=len(ranked_items),
        top_n_requested=req.top_n,
        avg_top_score=avg_top_score,
        full_compliance_count=full_compliance_count,
        evaluation_criteria=[
            "Methodology, Models & Datasets Rigor",
            "Topical Relevance to Research Goal",
            "Citation Impact, Peer Venue & Recency",
            "5 Academic Rules (DOI, Authors, Venue, Limitations, Full-Text Indexed)",
            "Empirical Results & Future Work Evidence",
        ],
        top_papers=top_items,
        all_ranked_papers=ranked_items,
    )


@router.post("", response_model=List[PaperComparisonResult])
def compare_papers(
    req: PaperCompareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    verify_project_ownership(db, req.project_id, current_user)

    papers = db.query(Paper).filter(
        Paper.id.in_(req.paper_ids),
        Paper.project_id == req.project_id
    ).all()
    results = []

    for p in papers:
        findings = p.extracted_findings or {}
        results.append(PaperComparisonResult(
            paper_id=p.id,
            title=p.title,
            authors=p.authors or [],
            year=p.year,
            objective=findings.get("objective") or p.abstract or "Not reported",
            methodology=findings.get("methodology", "Not reported"),
            dataset=findings.get("dataset", "Not reported"),
            evaluation_metrics=findings.get("evaluation_metrics", "Not reported"),
            results=findings.get("results", "Not reported"),
            limitations=findings.get("limitations", "Not reported"),
            future_work=findings.get("future_work", "Not reported")
        ))
    return results

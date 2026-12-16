import re
from typing import Any, Callable, Dict, List, Optional, Set
from sqlalchemy.orm import Session

from app.models.paper import PaperAnalysis
from app.rag.query_intelligence import entity_extractor

_COUNTER_CUES_RE = re.compile(
    r"\b(?:however|in contrast|conversely|on the contrary|contradict(?:s|ory|ion)?|"
    r"conflict(?:s|ing)?|disagree(?:s|ment)?|unlike|fail(?:s|ed)?\s+to|"
    r"underperform(?:s|ed)?|degrade(?:s|d)?|outperform(?:s|ed)?\s+.*\bbut\b|"
    r"worse\s+than|negative\s+result|inconsistent|no\s+significant\s+improvement)\b",
    re.IGNORECASE,
)

_LIMITATION_CUES_RE = re.compile(
    r"\b(?:limitation(?:s)?|drawback(?:s)?|shortcoming(?:s)?|weakness(?:es)?|"
    r"bottleneck(?:s)?|threat(?:s)?\s+to\s+validity|future\s+work|"
    r"unexplored|remain(?:s)?\s+open|computational\s+overhead|scarce|small\s+sample)\b",
    re.IGNORECASE,
)

_METHOD_CUES_RE = re.compile(
    r"\b(?:propose(?:s|d)?|architecture|pipeline|algorithm|dataset|benchmark|"
    r"trained\s+on|evaluated\s+on|hyperparameter|ablation|metric|accuracy|f1|recall|ndcg)\b",
    re.IGNORECASE,
)

_GAP_INTENTS: Set[str] = {
    "contradiction_analysis",
    "research_gap_identification",
    "research_limitations",
    "multi_paper_comparison",
    "methodology_comparison",
}


class EvidenceAnalyzer:
    """
    Layer 4: Evidence Retrieval & Research Analysis.
    - Classifies chunks into Supporting Evidence, Counter-Evidence / Contradictions,
      Limitations / Future Work, and Methodology Details while preserving provenance.
    - Fetches targeted counter-evidence / limitation passages when needed by query intent.
    - Builds a Cross-Paper Comparison Matrix combining PaperAnalysis (when available)
      and chunk-level EntityExtractor detections.
    - Never treats absence of retrieved evidence as proof that a research gap exists.
    """

    def classify_chunk_stance(self, chunk: Dict[str, Any]) -> str:
        section = (chunk.get("section_name") or "").lower()
        content = chunk.get("content") or ""

        if "limitation" in section or "future" in section:
            return "limitation"
        if _COUNTER_CUES_RE.search(content):
            return "counter_evidence"
        if _LIMITATION_CUES_RE.search(content):
            return "limitation"
        if "method" in section or "experimental" in section or "dataset" in section:
            if _METHOD_CUES_RE.search(content):
                return "methodology"
        return "supporting"

    def analyze_and_augment(
        self,
        db: Session,
        project_id: str,
        query: str,
        chunks: List[Dict[str, Any]],
        intent: str = "factual",
        needs_counter_evidence: bool = False,
        paper_ids: Optional[List[str]] = None,
        retrieve_fn: Optional[Callable[..., List[Dict[str, Any]]]] = None,
    ) -> Dict[str, Any]:
        merged: List[Dict[str, Any]] = [c.copy() for c in chunks]
        existing_ids: Set[str] = {str(c.get("id")) for c in merged if c.get("id")}

        should_fetch_counter = needs_counter_evidence or (intent in _GAP_INTENTS)
        counter_added = 0
        if should_fetch_counter and retrieve_fn is not None:
            counter_query = f"{query} limitations drawbacks contradictory conflicting negative results"
            counter_candidates = retrieve_fn(
                db=db,
                project_id=project_id,
                query=counter_query,
                paper_ids=paper_ids,
                strategy="hybrid",
                top_k=4,
                use_reranker=False,
            )
            for cc in counter_candidates:
                cid = str(cc.get("id"))
                if cid and cid not in existing_ids:
                    stance_guess = self.classify_chunk_stance(cc)
                    if stance_guess in ("counter_evidence", "limitation") or len(merged) < 10:
                        cc_copy = cc.copy()
                        cc_copy["retrieved_as"] = "counter_or_limitation"
                        merged.append(cc_copy)
                        existing_ids.add(cid)
                        counter_added += 1
                        if counter_added >= 3:
                            break

        supporting_evidence: List[Dict[str, Any]] = []
        counter_evidence: List[Dict[str, Any]] = []
        limitations_evidence: List[Dict[str, Any]] = []
        methodology_evidence: List[Dict[str, Any]] = []

        for idx, ch in enumerate(merged):
            stance = self.classify_chunk_stance(ch)
            ch["evidence_stance"] = stance
            if stance == "counter_evidence":
                counter_evidence.append(ch)
            elif stance == "limitation":
                limitations_evidence.append(ch)
            elif stance == "methodology":
                methodology_evidence.append(ch)
            else:
                supporting_evidence.append(ch)

        cross_paper_matrix = self._build_cross_paper_matrix(
            db=db,
            project_id=project_id,
            chunks=merged,
        )

        # Important scientific integrity safeguard: do not confuse absence of evidence with gap proof
        distinct_papers = len({c.get("paper_id") for c in merged if c.get("paper_id")})
        absence_warning: Optional[str] = None
        if intent in ("research_gap_identification", "contradiction_analysis") and distinct_papers < 2:
            absence_warning = (
                "Retrieved evidence currently spans fewer than 2 papers; "
                "do NOT treat missing coverage as proof of an unexplored research gap."
            )

        return {
            "chunks": merged,
            "supporting_evidence": supporting_evidence,
            "counter_evidence": counter_evidence,
            "limitations_evidence": limitations_evidence,
            "methodology_evidence": methodology_evidence,
            "cross_paper_matrix": cross_paper_matrix,
            "absence_warning": absence_warning,
            "summary": {
                "total_chunks": len(merged),
                "distinct_papers": distinct_papers,
                "supporting_count": len(supporting_evidence),
                "counter_evidence_count": len(counter_evidence),
                "limitations_count": len(limitations_evidence),
                "methodology_count": len(methodology_evidence),
                "counter_chunks_fetched": counter_added,
            },
        }

    def _build_cross_paper_matrix(
        self,
        db: Session,
        project_id: str,
        chunks: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        paper_Ids = list(dict.fromkeys(str(c["paper_id"]) for c in chunks if c.get("paper_id")))
        if not paper_Ids:
            return []

        analyses_map: Dict[str, Dict[str, Any]] = {}
        try:
            analyses = (
                db.query(PaperAnalysis)
                .filter(
                    PaperAnalysis.project_id == project_id,
                    PaperAnalysis.paper_id.in_(paper_Ids),
                    PaperAnalysis.is_active.is_(True),
                    PaperAnalysis.status.in_(["COMPLETED", "PARTIAL"]),
                )
                .all()
            )
            for a in analyses:
                if isinstance(a.extraction_data, dict):
                    analyses_map[a.paper_id] = a.extraction_data
        except Exception:
            analyses_map = {}

        chunks_by_paper: Dict[str, List[Dict[str, Any]]] = {}
        for c in chunks:
            pid = str(c.get("paper_id") or "")
            if pid:
                chunks_by_paper.setdefault(pid, []).append(c)

        matrix: List[Dict[str, Any]] = []
        for pid in paper_Ids[:6]:
            p_chunks = chunks_by_paper.get(pid, [])
            paper_meta = p_chunks[0].get("paper", {}) if p_chunks else {}
            combined_txt = "\n".join(c.get("content", "") for c in p_chunks)
            det = entity_extractor.extract(combined_txt)

            methods = list(det.methods_models)
            datasets = list(det.datasets)
            metrics = list(det.metrics)
            limitations: List[str] = []

            ed = analyses_map.get(pid) or {}
            for key, bucket in (
                ("models_algorithms", methods),
                ("methodology", methods),
                ("datasets", datasets),
                ("evaluation_metrics", metrics),
                ("limitations", limitations),
            ):
                field_val = ed.get(key)
                if isinstance(field_val, dict) and field_val.get("status") != "not_found":
                    for item in (field_val.get("items") or [])[:4]:
                        s = str(item).strip()
                        if s and s.lower() not in {x.lower() for x in bucket}:
                            bucket.append(s)

            matrix.append({
                "paper_id": pid,
                "title": paper_meta.get("title") or "Indexed Paper",
                "year": paper_meta.get("year"),
                "methods": methods[:5],
                "datasets": datasets[:4],
                "metrics": metrics[:4],
                "limitations": limitations[:3],
                "pages_cited": sorted({int(c.get("page_number") or 1) for c in p_chunks}),
            })

        return matrix


evidence_analyzer = EvidenceAnalyzer()

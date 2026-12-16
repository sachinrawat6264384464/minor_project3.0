import math
import time
from typing import Any, Dict, Iterable, List, Sequence
from sqlalchemy.orm import Session

from app.rag.orchestrator import rag_orchestrator


def recall_at_k(retrieved_ids: Sequence[str], relevant_ids: Iterable[str], k: int) -> float:
    rel = {str(x) for x in relevant_ids if x}
    if not rel:
        return 0.0
    top_k = [str(x) for x in retrieved_ids[:k]]
    hits = len(rel.intersection(top_k))
    return round(hits / float(len(rel)), 4)


def mrr_at_k(retrieved_ids: Sequence[str], relevant_ids: Iterable[str], k: int) -> float:
    rel = {str(x) for x in relevant_ids if x}
    if not rel:
        return 0.0
    for idx, doc_id in enumerate(retrieved_ids[:k], start=1):
        if str(doc_id) in rel:
            return round(1.0 / float(idx), 4)
    return 0.0


def ndcg_at_k(retrieved_ids: Sequence[str], relevant_ids: Iterable[str], k: int) -> float:
    rel = {str(x) for x in relevant_ids if x}
    if not rel:
        return 0.0
    dcg = 0.0
    for idx, doc_id in enumerate(retrieved_ids[:k], start=1):
        if str(doc_id) in rel:
            dcg += 1.0 / math.log2(idx + 1)
    ideal_hits = min(len(rel), k)
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_hits + 1))
    if idcg == 0.0:
        return 0.0
    return round(dcg / idcg, 4)


def percentile_ms(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


class RetrievalEvaluator:
    """
    Reproducible offline/workspace benchmark harness comparing retrieval strategies:
    dense, bm25, hybrid, hierarchical, multi_hop, and graph.
    """

    def evaluate_strategies(
        self,
        db: Session,
        project_id: str,
        eval_cases: List[Dict[str, Any]],
        strategies: Sequence[str] = ("dense", "bm25", "hybrid", "hierarchical", "multi_hop", "graph"),
        k: int = 5,
        match_by: str = "paper_id",
    ) -> Dict[str, Any]:
        """
        eval_cases items: {"query": str, "relevant_paper_ids": [...]} or {"query": str, "relevant_chunk_ids": [...]}.
        """
        results: Dict[str, Any] = {}
        for strategy in strategies:
            recalls: List[float] = []
            mrrs: List[float] = []
            ndcgs: List[float] = []
            latencies_ms: List[float] = []

            for case in eval_cases:
                query = case["query"]
                relevant = (
                    case.get("relevant_chunk_ids", [])
                    if match_by == "id"
                    else case.get("relevant_paper_ids", [])
                )

                t0 = time.perf_counter()
                chunks = rag_orchestrator.retrieve_context(
                    db=db,
                    project_id=project_id,
                    query=query,
                    strategy=strategy,
                    top_k=k,
                    use_reranker=True,
                    use_graph=(strategy in ("multi_hop", "graph")),
                )
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)

                # Deduplicate ordered retrieved IDs when matching at paper level
                seen = set()
                ordered_ids: List[str] = []
                for ch in chunks:
                    val = str(ch.get("id") if match_by == "id" else ch.get("paper_id") or "")
                    if val and val not in seen:
                        seen.add(val)
                        ordered_ids.append(val)

                recalls.append(recall_at_k(ordered_ids, relevant, k))
                mrrs.append(mrr_at_k(ordered_ids, relevant, k))
                ndcgs.append(ndcg_at_k(ordered_ids, relevant, k))

            n = max(1, len(eval_cases))
            results[strategy] = {
                f"recall@{k}": round(sum(recalls) / n, 4),
                f"mrr@{k}": round(sum(mrrs) / n, 4),
                f"ndcg@{k}": round(sum(ndcgs) / n, 4),
                "p50_latency_ms": percentile_ms(latencies_ms, 50),
                "p95_latency_ms": percentile_ms(latencies_ms, 95),
                "queries_evaluated": len(eval_cases),
            }

        return {
            "project_id": project_id,
            "k": k,
            "match_by": match_by,
            "strategies": results,
        }


retrieval_evaluator = RetrievalEvaluator()

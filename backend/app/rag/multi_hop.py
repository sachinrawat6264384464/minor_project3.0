import re
from typing import Any, Callable, Dict, List, Optional, Set
from sqlalchemy.orm import Session

from app.rag.graph_rag import graph_rag_service
from app.rag.query_intelligence import entity_extractor

_TITLE_STOPWORDS: Set[str] = {
    "The", "This", "That", "These", "Those", "However", "Moreover", "Furthermore",
    "Therefore", "Although", "Because", "Since", "While", "Where", "When",
    "Figure", "Table", "Section", "Paper", "Study", "Authors", "Abstract",
    "Introduction", "Background", "Related", "Methodology", "Methods",
    "Results", "Discussion", "Conclusion", "Limitations", "Future", "Work",
    "Unknown", "General", "Page", "For", "With", "From", "Using", "Based",
    "In", "On", "At", "To", "By", "An", "As", "We", "Our", "They", "It",
}

_QUERY_STOPWORDS: Set[str] = {
    "what", "which", "where", "when", "why", "how", "does", "did", "can", "could",
    "would", "should", "the", "and", "for", "with", "from", "that", "this", "are",
    "was", "were", "have", "has", "had", "into", "between", "across", "about",
    "papers", "paper", "study", "studies", "research", "using", "compare",
}

_CAPITALIZED_TERM_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9\-]{2,}(?:\s+[A-Z][A-Za-z0-9\-]{2,}){0,2})\b"
)


class MultiHopRetriever:
    """
    Phase 3 Iterative Multi-Hop Retriever (Layer 2.F):
    1. Hop 1 retrieves initial candidate passages for user query / sub-queries.
    2. Extracts bridge entities, methods, datasets, metrics, and GraphRAG links from evidence.
    3. Generates non-redundant follow-up queries targeting connected concepts/papers.
    4. Executes follow-up hops up to bounded max_hops / chunk budget and stops early if converged.
    """

    def extract_bridge_concepts(
        self,
        chunks: List[Dict[str, Any]],
        exclude_query_text: str,
        graph_bridges: Optional[List[str]] = None,
        limit: int = 8,
    ) -> List[str]:
        existing_lower = (exclude_query_text or "").lower()
        seen: Set[str] = set()
        bridges: List[str] = []

        def _try_add(term: str) -> None:
            clean = re.sub(r"\s+", " ", (term or "").strip(" .,:;\"'()[]"))
            if len(clean) < 3:
                return
            key = clean.lower()
            if key in seen or key in existing_lower:
                return
            # Avoid pure generic capitalized starters
            parts = clean.split()
            if all(p in _TITLE_STOPWORDS for p in parts):
                return
            if len(parts) > 1 and parts[0] in _TITLE_STOPWORDS:
                clean = " ".join(parts[1:])
                key = clean.lower()
                if len(clean) < 3 or key in seen or key in existing_lower:
                    return
            seen.add(key)
            bridges.append(clean)

        # Prioritize graph-discovered bridge entities first
        for gb in (graph_bridges or []):
            _try_add(gb)

        # Extract academic entities and proper technical concepts from top chunks
        for ch in chunks[:6]:
            content = ch.get("content") or ""
            det = entity_extractor.extract(content)
            for t in det.methods_models + det.datasets + det.metrics + det.dois:
                _try_add(t)

            for match in _CAPITALIZED_TERM_RE.findall(content):
                _try_add(match)

            if len(bridges) >= limit:
                break

        return bridges[:limit]

    def generate_followup_queries(
        self,
        original_query: str,
        bridge_concepts: List[str],
        seen_queries: Set[str],
        max_followups: int = 2,
    ) -> List[str]:
        focus_tokens = [
            tok
            for tok in re.findall(r"[a-zA-Z0-9\-]{3,}", (original_query or "").lower())
            if tok not in _QUERY_STOPWORDS
        ]
        focus_tail = " ".join(focus_tokens[:4])

        followups: List[str] = []
        for concept in bridge_concepts:
            c_lower = concept.lower()
            if c_lower in seen_queries:
                continue
            # Build focused follow-up combining bridge concept with core intent context
            if focus_tail and c_lower not in focus_tail:
                candidate = f"{concept} {focus_tail}".strip()
            else:
                candidate = concept

            norm_cand = re.sub(r"\s+", " ", candidate.lower()).strip()
            if norm_cand in seen_queries:
                continue

            seen_queries.add(norm_cand)
            followups.append(candidate)
            if len(followups) >= max_followups:
                break

        return followups

    def retrieve(
        self,
        db: Session,
        project_id: str,
        query: str,
        single_query_fn: Callable[..., List[Dict[str, Any]]],
        initial_queries: Optional[List[str]] = None,
        paper_ids: Optional[List[str]] = None,
        candidate_k: int = 12,
        max_hops: int = 2,
        use_graph: bool = True,
    ) -> Dict[str, Any]:
        bounded_hops = max(1, min(3, int(max_hops)))
        per_hop_k = max(4, min(candidate_k, 10))
        max_total_chunks = max(candidate_k, 12)

        seed_queries = [q.strip() for q in (initial_queries or [query]) if q and q.strip()]
        if not seed_queries:
            seed_queries = [query]

        seen_queries: Set[str] = {re.sub(r"\s+", " ", q.lower()).strip() for q in seed_queries}
        seen_queries.add(re.sub(r"\s+", " ", (query or "").lower()).strip())

        chunk_map: Dict[str, Dict[str, Any]] = {}
        rrf_scores: Dict[str, float] = {}
        hop_traces: List[Dict[str, Any]] = []
        all_bridge_concepts: List[str] = []
        graph_paths: List[str] = []
        rrf_k = 60

        def _ingest_hop_results(
            results: List[Dict[str, Any]],
            hop_num: int,
            hop_q: str,
            weight: float = 1.0,
        ) -> int:
            added_count = 0
            for rank, ch in enumerate(results):
                cid = str(ch.get("id"))
                rrf_scores[cid] = rrf_scores.get(cid, 0.0) + weight * (1.0 / (rrf_k + rank + 1))
                if cid not in chunk_map:
                    c_copy = ch.copy()
                    c_copy["hop_number"] = hop_num
                    c_copy["hop_query"] = hop_q
                    chunk_map[cid] = c_copy
                    added_count += 1
                else:
                    existing = chunk_map[cid]
                    if ch.get("dense_score", 0.0) > existing.get("dense_score", 0.0):
                        existing["dense_score"] = ch["dense_score"]
                    if ch.get("sparse_score", 0.0) > existing.get("sparse_score", 0.0):
                        existing["sparse_score"] = ch["sparse_score"]
                    if ch.get("graph_score", 0.0) > existing.get("graph_score", 0.0):
                        existing["graph_score"] = ch["graph_score"]
            return added_count

        # HOP 1: Initial hybrid retrieval (bounded to top 2 seed queries for fast WAN latency)
        hop1_new = 0
        for sq in seed_queries[:2]:
            res = single_query_fn(
                db=db,
                project_id=project_id,
                query=sq,
                paper_ids=paper_ids,
                strategy="hybrid",
                candidate_k=per_hop_k,
            )
            hop1_new += _ingest_hop_results(res, hop_num=1, hop_q=sq, weight=1.15)

        distinct_papers = {c.get("paper_id") for c in chunk_map.values() if c.get("paper_id")}
        hop_traces.append({
            "hop": 1,
            "queries": seed_queries[:2],
            "new_chunks": hop1_new,
            "papers_covered": len(distinct_papers),
            "stop_reason": None,
        })

        # Optional GraphRAG bridge discovery between papers/entities
        graph_bridge_names: List[str] = []
        if use_graph:
            hop1_seeds = self.extract_bridge_concepts(
                list(chunk_map.values()),
                exclude_query_text="",
                limit=5,
            )
            g_res = graph_rag_service.retrieve_via_graph(
                db=db,
                project_id=project_id,
                query=query,
                seed_entities=hop1_seeds,
                paper_ids=paper_ids,
                max_hops=2,
                top_k=max(4, per_hop_k // 2),
            )
            graph_bridge_names = g_res.get("bridge_entities") or []
            graph_paths = g_res.get("graph_paths") or []
            if g_res.get("chunks"):
                _ingest_hop_results(g_res["chunks"], hop_num=1, hop_q=f"graph:{query}", weight=0.95)

        # Iterative follow-up hops (2..bounded_hops)
        for hop_num in range(2, bounded_hops + 1):
            current_chunks = sorted(
                chunk_map.values(),
                key=lambda x: rrf_scores.get(str(x.get("id")), 0.0),
                reverse=True,
            )
            bridges = self.extract_bridge_concepts(
                current_chunks,
                exclude_query_text=" ".join(seed_queries),
                graph_bridges=graph_bridge_names if hop_num == 2 else None,
                limit=6,
            )
            for b in bridges:
                if b not in all_bridge_concepts:
                    all_bridge_concepts.append(b)

            followups = self.generate_followup_queries(
                original_query=query,
                bridge_concepts=bridges,
                seen_queries=seen_queries,
                max_followups=2,
            )

            if not followups:
                hop_traces[-1]["stop_reason"] = "no_followup_queries"
                break

            hop_added = 0
            for fq in followups:
                res = single_query_fn(
                    db=db,
                    project_id=project_id,
                    query=fq,
                    paper_ids=paper_ids,
                    strategy="hybrid",
                    candidate_k=per_hop_k,
                )
                hop_added += _ingest_hop_results(res, hop_num=hop_num, hop_q=fq, weight=0.90)

            distinct_papers = {c.get("paper_id") for c in chunk_map.values() if c.get("paper_id")}
            stop_reason: Optional[str] = None
            if hop_added == 0:
                stop_reason = "no_new_evidence"
            elif len(chunk_map) >= max_total_chunks and len(distinct_papers) >= 2:
                stop_reason = "budget_reached"
            elif hop_num == bounded_hops:
                stop_reason = "max_hops_reached"

            hop_traces.append({
                "hop": hop_num,
                "queries": followups,
                "bridge_concepts": bridges[:4],
                "new_chunks": hop_added,
                "papers_covered": len(distinct_papers),
                "stop_reason": stop_reason,
            })

            if stop_reason in ("no_new_evidence", "budget_reached"):
                break

        fused: List[Dict[str, Any]] = []
        for cid, ch in chunk_map.items():
            base_rrf = rrf_scores[cid]
            ch["multi_hop_rrf_score"] = round(base_rrf, 6)
            ch["rrf_score"] = max(float(ch.get("rrf_score") or 0.0), round(base_rrf, 6))
            if all_bridge_concepts and "bridge_entities" not in ch:
                ch["bridge_entities"] = all_bridge_concepts[:5]
            if graph_paths and "graph_paths" not in ch:
                ch["graph_paths"] = graph_paths[:4]
            fused.append(ch)

        fused.sort(key=lambda x: x.get("multi_hop_rrf_score", 0.0), reverse=True)
        return {
            "chunks": fused[:max_total_chunks],
            "hop_traces": hop_traces,
            "bridge_entities": all_bridge_concepts[:8],
            "graph_paths": graph_paths[:6],
        }


multi_hop_retriever = MultiHopRetriever()

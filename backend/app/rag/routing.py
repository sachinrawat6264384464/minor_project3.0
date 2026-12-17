from typing import Any, Dict, List, Optional


class RAGRouter:
    """
    Phase 2 Query-Adaptive Retrieval Router:
    Selects the minimum effective retrieval workflow from QueryPlan / query intent:
    - Simple factual / conceptual -> hybrid (Dense HNSW + Sparse GIN/BM25 + RRF)
    - Exact identifier / DOI / acronym / quote -> bm25 sparse lexical
    - Paper summary / section overview -> hierarchical (PaperSection + parent-child chunks)
    - Multi-paper comparison / limitations / contradiction -> multi_query (sub-query RRF fusion + reranker)
    - Complex multi-hop / research gap -> multi_query + hierarchical parent enrichment (Phase 3 upgrades to iterative multi-hop)
    - Explicit user strategy override -> honored directly
    """

    def route_query(self, query: str, user_selected_strategy: str = "hybrid") -> str:
        if user_selected_strategy and user_selected_strategy != "hybrid":
            return user_selected_strategy

        q_lower = (query or "").lower()
        if any(term in q_lower for term in ["gap", "limitation", "future work", "underexplored"]):
            return "gap_analysis_pipeline"
        elif any(term in q_lower for term in ["compare", "vs", "difference", "benchmark"]):
            return "comparative_pipeline"
        elif any(term in q_lower for term in ["author", "cites", "relationship", "network"]):
            return "graph_pipeline"
        elif any(term in q_lower for term in ["exact", "formula", "acronym", "code"]):
            return "bm25"

        return "hybrid"

    def select_execution_plan(
        self,
        plan: Any,
        user_selected_strategy: Optional[str] = "hybrid",
    ) -> Dict[str, Any]:
        """
        Convert a QueryPlan into concrete orchestrator execution settings without
        running heavy strategies unnecessarily on simple questions.
        """
        override = (user_selected_strategy or "hybrid").strip().lower()
        sub_queries = [sq.query for sq in (getattr(plan, "sub_queries", None) or []) if getattr(sq, "query", "").strip()]
        rewritten = [q for q in (getattr(plan, "rewritten_queries", None) or []) if q.strip()]
        norm_q = getattr(plan, "normalized_query", "") or getattr(plan, "original_query", "")
        intent = getattr(plan, "intent", "factual")
        complexity = getattr(plan, "complexity", "simple")
        target_sections = list(getattr(plan, "target_sections", None) or [])
        budget = getattr(plan, "retrieval_budget", None)
        final_k = getattr(budget, "top_k", 5) if budget else 5

        if override in ("dense", "bm25", "sparse", "hierarchical", "multi_query", "multi_hop", "graph"):
            chosen_strategy = "bm25" if override == "sparse" else override
        else:
            rec = getattr(plan, "recommended_strategy", "hybrid")
            if rec == "hierarchical" or intent == "single_paper_summary":
                chosen_strategy = "hierarchical"
            elif (
                rec == "multi_hop"
                or intent == "multi_hop_reasoning"
                or (intent in ("research_gap_identification", "contradiction_analysis") and complexity == "complex")
            ):
                chosen_strategy = "multi_hop"
            elif rec == "graph":
                chosen_strategy = "graph"
            elif rec == "multi_query" or len(sub_queries) >= 2:
                chosen_strategy = "multi_query"
            elif rec == "bm25":
                chosen_strategy = "bm25"
            elif rec == "dense":
                chosen_strategy = "dense"
            else:
                chosen_strategy = "hybrid"

        if chosen_strategy == "multi_hop":
            queries = sub_queries if sub_queries else (rewritten[:3] or [norm_q])
            use_parents = True
            use_graph = True
            max_hops = 3 if complexity == "complex" else 2
        elif chosen_strategy == "graph":
            queries = [norm_q]
            use_parents = complexity != "simple" or bool(target_sections)
            use_graph = True
            max_hops = 2
        elif chosen_strategy == "multi_query":
            queries = sub_queries if len(sub_queries) >= 2 else (rewritten[:3] or [norm_q])
            use_parents = intent in ("multi_paper_comparison", "methodology_comparison", "research_gap_identification") or bool(target_sections)
            use_graph = False
            max_hops = 1
        elif chosen_strategy == "hierarchical":
            queries = [norm_q]
            use_parents = True
            use_graph = False
            max_hops = 1
        else:
            queries = [norm_q]
            needs_full_section = bool(set(target_sections) & {"Methodology", "Abstract", "Conclusion", "Limitations", "Future Work"})
            use_parents = complexity != "simple" or needs_full_section
            use_graph = False
            max_hops = 1

        initial_top_k = max(final_k * 2, 10)
        rerank_top_n = max(final_k * 2, 12 if complexity == "complex" else 8)

        return {
            "strategy": chosen_strategy,
            "queries": [q for q in queries if q][:4],
            "initial_top_k": initial_top_k,
            "rerank_top_n": rerank_top_n,
            "final_top_k": final_k,
            "use_hierarchical_parents": use_parents,
            "target_sections": target_sections,
            "use_graph": use_graph,
            "max_hops": max_hops,
        }


rag_router = RAGRouter()

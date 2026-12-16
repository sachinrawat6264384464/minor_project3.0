from typing import List, Dict, Any, Optional
import os
import re
import threading


class CrossEncoderReranker:
    """
    Reranking RAG (FR-04):
    Pairwise re-scores candidate passages using BAAI/bge-reranker-base when available,
    with a deterministic lexical + retrieval-score fallback when running offline.
    """
    MODEL_NAME = "BAAI/bge-reranker-base"

    def __init__(self):
        self._model = None
        self._lock = threading.Lock()

    def _get_model(self):
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            offline = os.getenv("HF_HUB_OFFLINE", "").lower() in ("1", "true", "yes")
            try:
                from sentence_transformers import CrossEncoder
                try:
                    self._model = CrossEncoder(self.MODEL_NAME, local_files_only=True)
                except Exception:
                    if offline:
                        raise
                    self._model = CrossEncoder(self.MODEL_NAME)
            except Exception as e:
                print(f"Reranker load note: {e}. Using lexical-hybrid pairwise reranker fallback.")
                self._model = False
        return self._model

    @staticmethod
    def _pairwise_heuristic_score(query: str, chunk: Dict[str, Any]) -> float:
        q_tokens = set(re.findall(r"[a-z0-9]{2,}", (query or "").lower()))
        content_lower = (chunk.get("content") or "").lower()
        c_tokens = set(re.findall(r"[a-z0-9]{2,}", content_lower))

        overlap = (len(q_tokens & c_tokens) / max(1, len(q_tokens))) if q_tokens else 0.0
        phrase_bonus = 0.25 if query and query.strip().lower() in content_lower else 0.0
        dense = float(chunk.get("dense_score") or 0.0)
        sparse = min(1.0, float(chunk.get("sparse_score") or 0.0))
        rrf = float(chunk.get("rrf_score") or 0.0) * 10.0

        return round(0.45 * overlap + phrase_bonus + 0.30 * max(0.0, dense) + 0.15 * sparse + 0.10 * rrf, 6)

    def rerank(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        top_k: int = 5,
        rerank_top_n: Optional[int] = None,
        min_score: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        if not chunks:
            return []

        candidates = chunks[:rerank_top_n] if (rerank_top_n and rerank_top_n > 0) else chunks

        model = self._get_model()
        if model:
            try:
                pairs = [[query, str(c.get("content", ""))[:600]] for c in candidates]
                scores = model.predict(pairs, batch_size=16)

                reranked = []
                for idx, score in enumerate(scores):
                    c = candidates[idx].copy()
                    c["rerank_score"] = float(score)
                    c["reranker_mode"] = "cross_encoder"
                    reranked.append(c)

                reranked.sort(key=lambda x: x["rerank_score"], reverse=True)
                if min_score is not None:
                    filtered = [c for c in reranked if c["rerank_score"] >= min_score]
                    reranked = filtered if filtered else reranked[:1]
                return reranked[:top_k]
            except Exception as e:
                print(f"Reranker predict error: {e}")

        # Deterministic pairwise relevance fallback
        reranked = []
        for chunk in candidates:
            c = chunk.copy()
            c["rerank_score"] = self._pairwise_heuristic_score(query, chunk)
            c["reranker_mode"] = "lexical_hybrid_fallback"
            reranked.append(c)

        reranked.sort(key=lambda x: x["rerank_score"], reverse=True)
        if min_score is not None:
            filtered = [c for c in reranked if c["rerank_score"] >= min_score]
            reranked = filtered if filtered else reranked[:1]
        return reranked[:top_k]


reranker = CrossEncoderReranker()

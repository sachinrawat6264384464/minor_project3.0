from typing import List, Dict, Any, Optional
import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.models.chunk import DocumentChunk
from app.models.paper import Paper
from app.rag.embeddings import embedding_service
from app.rag.bm25_retriever import bm25_retriever
from app.rag.hybrid_retriever import hybrid_retriever
from app.rag.citation_builder import citation_builder
from app.rag.reranker import reranker
from app.rag.parent_child import parent_child_retriever
from app.rag.multi_hop import multi_hop_retriever
from app.rag.graph_rag import graph_rag_service
from app.core.config import settings


class RAGOrchestrator:
    def retrieve_context(
        self,
        db: Session,
        project_id: str,
        query: str,
        paper_ids: Optional[List[str]] = None,
        strategy: str = "hybrid",
        top_k: int = 5,
        use_reranker: bool = True,
        queries: Optional[List[str]] = None,
        initial_top_k: Optional[int] = None,
        rerank_top_n: Optional[int] = None,
        include_parent_context: bool = False,
        use_graph: bool = False,
        max_hops: int = 2,
        version_ids: Optional[List[str]] = None,
        target_sections: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Orchestrates retrieval across Dense, Sparse, Hybrid, Multi-Query, Hierarchical,
        Multi-Hop, and Knowledge Graph RAG pipelines, followed by Reranking and Parent Enrichment.
        Supports PostgreSQL pgvector HNSW + GIN Full Text Search, with SQLite fallback.
        """
        candidate_k = max(initial_top_k, top_k) if initial_top_k else (max(top_k * 2, 8) if use_reranker else top_k)
        use_hierarchical = include_parent_context or strategy == "hierarchical"
        clean_queries = [q.strip() for q in (queries or []) if q and q.strip()]

        if strategy == "multi_hop":
            query_list = clean_queries if clean_queries else [query]
            def _mh_single_query(**kw):
                kw.setdefault("version_ids", version_ids)
                return self._retrieve_single_query(**kw)
            mh_result = multi_hop_retriever.retrieve(
                db=db,
                project_id=project_id,
                query=query,
                single_query_fn=_mh_single_query,
                initial_queries=query_list,
                paper_ids=paper_ids,
                candidate_k=candidate_k,
                max_hops=max_hops,
                use_graph=use_graph,
            )
            candidates = mh_result["chunks"]
            if version_ids:
                vset = set(version_ids)
                candidates = [c for c in candidates if not c.get("version_id") or c.get("version_id") in vset]
        elif strategy == "graph":
            g_res = graph_rag_service.retrieve_via_graph(
                db=db,
                project_id=project_id,
                query=query,
                paper_ids=paper_ids,
                max_hops=max_hops,
                top_k=candidate_k,
            )
            g_chunks = g_res.get("chunks") or []
            if version_ids:
                vset = set(version_ids)
                g_chunks = [c for c in g_chunks if not c.get("version_id") or c.get("version_id") in vset]
            h_chunks = self._retrieve_single_query(
                db=db,
                project_id=project_id,
                query=query,
                paper_ids=paper_ids,
                strategy="hybrid",
                candidate_k=candidate_k,
                version_ids=version_ids,
            )
            seen_ids = {str(c.get("id")) for c in g_chunks}
            candidates = list(g_chunks) + [c for c in h_chunks if str(c.get("id")) not in seen_ids]
        elif strategy == "multi_query" or (len(clean_queries) > 1 and strategy not in ("dense", "bm25", "sparse")):
            query_list = clean_queries if clean_queries else [query]
            base_strategy = "hybrid"
            candidates = self._retrieve_multi_query(
                db=db,
                project_id=project_id,
                queries=query_list,
                paper_ids=paper_ids,
                base_strategy=base_strategy,
                candidate_k=candidate_k,
                version_ids=version_ids,
            )
        else:
            effective_query = clean_queries[0] if clean_queries else query
            base_strategy = "hybrid" if strategy == "hierarchical" else strategy
            candidates = self._retrieve_single_query(
                db=db,
                project_id=project_id,
                query=effective_query,
                paper_ids=paper_ids,
                strategy=base_strategy,
                candidate_k=candidate_k,
                version_ids=version_ids,
            )

        # Section-targeted recall boost: ensure main-body target sections (e.g. Methodology Pages 4-5)
        # are included in the candidate pool even when Appendix tables dominate keyword frequency.
        if target_sections:
            sec_candidates = self._fetch_section_chunks(
                db=db,
                project_id=project_id,
                target_sections=target_sections,
                paper_ids=paper_ids,
                version_ids=version_ids,
                limit=max(4, top_k),
            )
            if sec_candidates:
                by_cid = {str(c.get("id")): c for c in candidates if c.get("id")}
                for sc in sec_candidates:
                    scid = str(sc.get("id"))
                    if scid not in by_cid:
                        candidates.append(sc)
                        by_cid[scid] = sc
                    elif sc.get("main_body_method_boost"):
                        by_cid[scid]["main_body_method_boost"] = True

        if use_reranker and candidates:
            final_chunks = reranker.rerank(
                query=query,
                chunks=candidates,
                top_k=top_k,
                rerank_top_n=max(rerank_top_n or 0, len(candidates)) if target_sections else rerank_top_n,
                target_sections=target_sections,
            )
        else:
            final_chunks = candidates[:top_k]

        if use_hierarchical and final_chunks:
            final_chunks = parent_child_retriever.enrich_with_db_parents(
                db=db,
                project_id=project_id,
                child_chunks=final_chunks,
            )

        return final_chunks

    def _fetch_section_chunks(
        self,
        db: Session,
        project_id: str,
        target_sections: List[str],
        paper_ids: Optional[List[str]] = None,
        version_ids: Optional[List[str]] = None,
        limit: int = 6,
    ) -> List[Dict[str, Any]]:
        """
        Pull ordered main-body chunks whose normalized section matches target_sections
        (or early-body architecture chunks for legacy indexed PDFs lacking Methodology tags).
        """
        q = db.query(DocumentChunk).filter(DocumentChunk.project_id == project_id)
        if paper_ids:
            q = q.filter(DocumentChunk.paper_id.in_(paper_ids))
        if version_ids:
            q = q.filter(DocumentChunk.version_id.in_(version_ids))

        matched = (
            q.filter(DocumentChunk.section_name.in_(target_sections))
            .order_by(DocumentChunk.page_number.asc(), DocumentChunk.chunk_index.asc())
            .limit(limit * 2)
            .all()
        )

        # Legacy fallback: if PDF was ingested before SectionDetector upgrade and "Methodology"
        # is absent, scan early main-body pages (2..10) for genuine methodology/architecture chunks.
        if "Methodology" in target_sections and len(matched) < limit:
            existing_ids = {c.id for c in matched}
            early_rows = (
                q.filter(DocumentChunk.page_number >= 2, DocumentChunk.page_number <= 10)
                .order_by(DocumentChunk.page_number.asc(), DocumentChunk.chunk_index.asc())
                .limit(50)
                .all()
            )
            scored_early = []
            for c in early_rows:
                if c.id in existing_ids:
                    continue
                sec_low = (c.section_name or "").lower()
                if sec_low in ("related work", "references", "conclusion", "limitations"):
                    continue
                txt = (c.content or "").lower()
                # Prefer actual architecture / pipeline / proposed method sections over experimental setup/results
                strong_method_hits = sum(
                    1
                    for kw in (
                        "indexing pipeline", "hybrid retrieval", "graph structure",
                        "proposed method", "proposed approach", "proposed framework",
                        "methodology", "we present", "we propose", "five steps",
                        "consists of three", "retrieval strategy", "generation component",
                    )
                    if kw in txt
                )
                general_hits = sum(
                    1
                    for kw in ("pipeline", "architecture", "framework", "indexing", "retrieval")
                    if kw in txt
                )
                if sec_low in ("experimental setup", "results") and strong_method_hits == 0:
                    continue
                score = strong_method_hits * 3 + general_hits
                if (c.page_number or 1) in (3, 4, 5, 6):
                    score += 1
                if strong_method_hits >= 1 or general_hits >= 3:
                    scored_early.append((score, c))
            scored_early.sort(key=lambda item: (-item[0], item[1].page_number or 1, item[1].chunk_index or 0))
            matched.extend(item[1] for item in scored_early[: max(1, limit - len(matched))])

        if not matched:
            return []

        paper_map: Dict[str, Paper] = {
            p.id: p
            for p in db.query(Paper).filter(Paper.project_id == project_id).all()
        }
        results: List[Dict[str, Any]] = []
        for c in matched[:limit]:
            paper = paper_map.get(c.paper_id)
            c_meta = c.chunk_metadata or {}
            c_idx = c.chunk_index if c.chunk_index is not None else 0
            sec_low = (c.section_name or "").strip().lower()
            is_true_method = (
                sec_low in {s.strip().lower() for s in target_sections}
                or (
                    "Methodology" in target_sections
                    and (c.page_number or 1) <= 8
                    and sec_low not in ("experimental setup", "results", "conclusion", "references", "related work")
                )
            )
            results.append({
                "id": str(c.id),
                "paper_id": str(c.paper_id),
                "parent_id": str(c.parent_id) if c.parent_id else None,
                "version_id": str(c.version_id) if c.version_id else c_meta.get("version_id"),
                "version_number": c_meta.get("version_number"),
                "version_label": c_meta.get("version_label"),
                "publication_status": c_meta.get("publication_status"),
                "chunk_metadata": c_meta,
                "content": c.content,
                "section_name": c.section_name or "General",
                "page_number": c.page_number or 1,
                "chunk_index": c_idx,
                "paragraph_number": c_idx + 1,
                "dense_score": 0.72,
                "rrf_score": 0.03,
                "main_body_method_boost": is_true_method,
                "paper": {
                    "id": paper.id if paper else c.paper_id,
                    "title": paper.title if paper else "Indexed Paper",
                    "doi": paper.doi if paper else None,
                    "year": paper.year if paper else None,
                },
            })
        return results

    def _retrieve_single_query(
        self,
        db: Session,
        project_id: str,
        query: str,
        paper_ids: Optional[List[str]] = None,
        strategy: str = "hybrid",
        candidate_k: int = 10,
        version_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        is_postgres = not settings.DATABASE_URL.startswith("sqlite")
        if is_postgres:
            try:
                return self._retrieve_postgres(
                    db=db,
                    project_id=project_id,
                    query=query,
                    paper_ids=paper_ids,
                    strategy=strategy,
                    top_k=candidate_k,
                    version_ids=version_ids,
                )
            except Exception as e:
                print(f"PostgreSQL native retrieval note: {e}. Falling back to in-memory retrieval.")
        return self._retrieve_fallback(
            db=db,
            project_id=project_id,
            query=query,
            paper_ids=paper_ids,
            strategy=strategy,
            top_k=candidate_k,
            version_ids=version_ids,
        )

    def _retrieve_multi_query(
        self,
        db: Session,
        project_id: str,
        queries: List[str],
        paper_ids: Optional[List[str]] = None,
        base_strategy: str = "hybrid",
        candidate_k: int = 16,
        version_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Executes retrieval across multiple sub-queries and fuses results via Reciprocal Rank Fusion
        while deduplicating by chunk ID and preserving matched sub-query provenance.
        """
        per_query_k = max(4, min(candidate_k, max(6, candidate_k // max(1, len(queries) - 1))))
        rrf_k = 60
        rrf_scores: Dict[str, float] = {}
        chunk_map: Dict[str, Dict[str, Any]] = {}
        matched_queries_map: Dict[str, List[str]] = {}

        for idx, sub_q in enumerate(queries[:4], start=1):
            sub_results = self._retrieve_single_query(
                db=db,
                project_id=project_id,
                query=sub_q,
                paper_ids=paper_ids,
                strategy=base_strategy,
                candidate_k=per_query_k,
                version_ids=version_ids,
            )
            sq_tag = f"sq{idx}"
            for rank, ch in enumerate(sub_results):
                cid = str(ch.get("id"))
                rrf_scores[cid] = rrf_scores.get(cid, 0.0) + (1.0 / (rrf_k + rank + 1))
                matched_queries_map.setdefault(cid, []).append(sq_tag)
                if cid not in chunk_map:
                    c_copy = ch.copy()
                    c_copy["matched_sub_query"] = sq_tag
                    chunk_map[cid] = c_copy
                else:
                    # Preserve max dense/sparse signals across sub-queries
                    existing = chunk_map[cid]
                    if ch.get("dense_score", 0.0) > existing.get("dense_score", 0.0):
                        existing["dense_score"] = ch["dense_score"]
                    if ch.get("sparse_score", 0.0) > existing.get("sparse_score", 0.0):
                        existing["sparse_score"] = ch["sparse_score"]

        fused: List[Dict[str, Any]] = []
        for cid, ch in chunk_map.items():
            ch["multi_query_rrf_score"] = round(rrf_scores[cid], 6)
            ch["rrf_score"] = max(float(ch.get("rrf_score") or 0.0), round(rrf_scores[cid], 6))
            ch["matched_sub_queries"] = matched_queries_map[cid]
            fused.append(ch)

        fused.sort(key=lambda x: x.get("multi_query_rrf_score", 0.0), reverse=True)
        return fused[:candidate_k]

    def _retrieve_postgres(
        self,
        db: Session,
        project_id: str,
        query: str,
        paper_ids: Optional[List[str]] = None,
        strategy: str = "hybrid",
        top_k: int = 5,
        version_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Executes native database-level Dense (HNSW) and Sparse (GIN FTS) retrieval in PostgreSQL.
        """
        paper_filter = ""
        version_filter = ""
        params: Dict[str, Any] = {
            "project_id": project_id,
            "dense_limit": top_k * 2,
            "sparse_limit": top_k * 2
        }

        if paper_ids and len(paper_ids) > 0:
            paper_filter = " AND c.paper_id IN :paper_ids "
            params["paper_ids"] = tuple(paper_ids)

        if version_ids and len(version_ids) > 0:
            version_filter = " AND (c.version_id IN :version_ids) "
            params["version_ids"] = tuple(version_ids)

        dense_results: List[Dict[str, Any]] = []
        sparse_results: List[Dict[str, Any]] = []

        # 1. Native Dense Vector Search (HNSW Cosine Distance)
        if strategy in ("dense", "hybrid"):
            query_vec = embedding_service.embed_query(query)
            qvec_str = "[" + ",".join(str(x) for x in query_vec) + "]"
            params["qvec"] = qvec_str

            dense_sql = text(f"""
                SELECT c.id, c.paper_id, c.content, c.section_name, c.page_number, c.chunk_index,
                       1 - (c.embedding_vec <=> CAST(:qvec AS vector)) as dense_score,
                       p.title as paper_title, p.doi as paper_doi, p.year as paper_year,
                       c.parent_id, c.version_id, pv.version_number, pv.version_label, pv.publication_status
                FROM document_chunks c
                LEFT JOIN papers p ON p.id = c.paper_id
                LEFT JOIN paper_versions pv ON pv.id = c.version_id
                WHERE c.project_id = :project_id
                  AND c.embedding_vec IS NOT NULL
                  {paper_filter}
                  {version_filter}
                ORDER BY c.embedding_vec <=> CAST(:qvec AS vector)
                LIMIT :dense_limit;
            """)

            res = db.execute(dense_sql, params).fetchall()
            for r in res:
                c_idx = int(r[5]) if r[5] is not None else 0
                dense_results.append({
                    "id": str(r[0]),
                    "paper_id": str(r[1]),
                    "parent_id": str(r[10]) if r[10] else None,
                    "version_id": str(r[11]) if r[11] else None,
                    "version_number": int(r[12]) if r[12] is not None else None,
                    "version_label": r[13] or (f"v{r[12]}" if r[12] is not None else None),
                    "publication_status": r[14],
                    "content": r[2] or "",
                    "section_name": r[3] or "General",
                    "page_number": r[4] or 1,
                    "chunk_index": c_idx,
                    "paragraph_number": c_idx + 1,
                    "dense_score": float(r[6]) if r[6] is not None else 0.0,
                    "paper": {
                        "id": str(r[1]),
                        "title": r[7] or "Indexed Paper",
                        "doi": r[8],
                        "year": r[9]
                    }
                })

        # 2. Native Sparse Full-Text Search (GIN Lexical Index)
        if strategy in ("bm25", "sparse", "hybrid"):
            clean_query = query.strip()
            params["query"] = clean_query

            # First try websearch_to_tsquery for natural academic phrases
            sparse_sql = text(f"""
                SELECT c.id, c.paper_id, c.content, c.section_name, c.page_number, c.chunk_index,
                       ts_rank_cd(c.tsv_content, websearch_to_tsquery('english', :query)) as sparse_score,
                       p.title as paper_title, p.doi as paper_doi, p.year as paper_year,
                       c.parent_id, c.version_id, pv.version_number, pv.version_label, pv.publication_status
                FROM document_chunks c
                LEFT JOIN papers p ON p.id = c.paper_id
                LEFT JOIN paper_versions pv ON pv.id = c.version_id
                WHERE c.project_id = :project_id
                  AND c.tsv_content @@ websearch_to_tsquery('english', :query)
                  {paper_filter}
                  {version_filter}
                ORDER BY sparse_score DESC
                LIMIT :sparse_limit;
            """)

            res = db.execute(sparse_sql, params).fetchall()
            if not res:
                # Fallback to plainto_tsquery
                fallback_sparse_sql = text(f"""
                    SELECT c.id, c.paper_id, c.content, c.section_name, c.page_number, c.chunk_index,
                           ts_rank_cd(c.tsv_content, plainto_tsquery('english', :query)) as sparse_score,
                           p.title as paper_title, p.doi as paper_doi, p.year as paper_year,
                           c.parent_id, c.version_id, pv.version_number, pv.version_label, pv.publication_status
                    FROM document_chunks c
                    LEFT JOIN papers p ON p.id = c.paper_id
                    LEFT JOIN paper_versions pv ON pv.id = c.version_id
                    WHERE c.project_id = :project_id
                      AND c.tsv_content @@ plainto_tsquery('english', :query)
                      {paper_filter}
                      {version_filter}
                    ORDER BY sparse_score DESC
                    LIMIT :sparse_limit;
                """)
                res = db.execute(fallback_sparse_sql, params).fetchall()

            for r in res:
                c_idx = int(r[5]) if r[5] is not None else 0
                sparse_results.append({
                    "id": str(r[0]),
                    "paper_id": str(r[1]),
                    "parent_id": str(r[10]) if r[10] else None,
                    "version_id": str(r[11]) if r[11] else None,
                    "version_number": int(r[12]) if r[12] is not None else None,
                    "version_label": r[13] or (f"v{r[12]}" if r[12] is not None else None),
                    "publication_status": r[14],
                    "content": r[2] or "",
                    "section_name": r[3] or "General",
                    "page_number": r[4] or 1,
                    "chunk_index": c_idx,
                    "paragraph_number": c_idx + 1,
                    "sparse_score": float(r[6]) if r[6] is not None else 0.0,
                    "paper": {
                        "id": str(r[1]),
                        "title": r[7] or "Indexed Paper",
                        "doi": r[8],
                        "year": r[9]
                    }
                })

            # If FTS yielded 0 rows (e.g. out-of-vocabulary acronyms), run BM25 on dense results or project chunks
            if not sparse_results and dense_results:
                sparse_results = bm25_retriever.rank_chunks(query, dense_results, top_k=top_k * 2)

        # 3. Strategy Routing
        if strategy in ("bm25", "sparse"):
            if sparse_results:
                return sparse_results[:top_k]
            return self._retrieve_fallback(
                db=db, project_id=project_id, query=query,
                paper_ids=paper_ids, strategy=strategy, top_k=top_k, version_ids=version_ids
            )
        elif strategy == "dense":
            if dense_results:
                return dense_results[:top_k]
            return self._retrieve_fallback(
                db=db, project_id=project_id, query=query,
                paper_ids=paper_ids, strategy=strategy, top_k=top_k, version_ids=version_ids
            )
        else:
            # Hybrid RRF (Default) — if native pgvector returned 0 rows (e.g. embedding_vec NULL),
            # fall back to JSON embedding + BM25Okapi so indexed chunks are never silently skipped.
            if not dense_results:
                return self._retrieve_fallback(
                    db=db, project_id=project_id, query=query,
                    paper_ids=paper_ids, strategy=strategy, top_k=top_k, version_ids=version_ids
                )
            return hybrid_retriever.reciprocal_rank_fusion(
                dense_results=dense_results,
                sparse_results=sparse_results,
                top_k=top_k
            )

    def _retrieve_fallback(
        self,
        db: Session,
        project_id: str,
        query: str,
        paper_ids: Optional[List[str]] = None,
        strategy: str = "hybrid",
        top_k: int = 5,
        version_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        In-memory fallback for SQLite environments.
        """
        from app.models.version import PaperVersion
        query_builder = db.query(DocumentChunk).filter(DocumentChunk.project_id == project_id)
        if paper_ids:
            query_builder = query_builder.filter(DocumentChunk.paper_id.in_(paper_ids))
        if version_ids:
            query_builder = query_builder.filter(DocumentChunk.version_id.in_(version_ids))

        db_chunks = query_builder.all()
        if not db_chunks:
            return []

        version_map: Dict[str, PaperVersion] = {
            v.id: v
            for v in db.query(PaperVersion).filter(PaperVersion.project_id == project_id).all()
        }
        paper_map: Dict[str, Paper] = {
            p.id: p
            for p in db.query(Paper).filter(Paper.project_id == project_id).all()
        }

        chunks_data = []
        for c in db_chunks:
            paper = paper_map.get(c.paper_id)
            ver = version_map.get(c.version_id) if c.version_id else None
            c_meta = c.chunk_metadata or {}
            ver_num = ver.version_number if ver else c_meta.get("version_number")
            ver_lbl = ver.version_label if ver else c_meta.get("version_label")
            pub_stat = ver.publication_status if ver else c_meta.get("publication_status")
            chunks_data.append({
                "id": c.id,
                "paper_id": c.paper_id,
                "parent_id": str(c.parent_id) if c.parent_id else None,
                "version_id": str(c.version_id) if c.version_id else c_meta.get("version_id"),
                "version_number": ver_num,
                "version_label": ver_lbl,
                "publication_status": pub_stat,
                "chunk_metadata": c_meta,
                "content": c.content,
                "section_name": c.section_name or "General",
                "page_number": c.page_number or 1,
                "chunk_index": c.chunk_index if c.chunk_index is not None else 0,
                "paragraph_number": (c.chunk_index if c.chunk_index is not None else 0) + 1,
                "embedding": c.embedding,
                "paper": {
                    "id": paper.id if paper else c.paper_id,
                    "title": paper.title if paper else "Indexed Paper",
                    "doi": paper.doi if paper else None,
                    "year": paper.year if paper else None
                }
            })

        # 1. Sparse BM25 Retrieval
        sparse_results = bm25_retriever.rank_chunks(query, chunks_data, top_k=top_k*2)

        # 2. Dense Vector Retrieval
        query_vec = np.array(embedding_service.embed_query(query))
        dense_scored = []
        for c in chunks_data:
            if c.get("embedding"):
                doc_vec = np.array(c["embedding"])
                norm = np.linalg.norm(query_vec) * np.linalg.norm(doc_vec)
                score = float(np.dot(query_vec, doc_vec) / norm) if norm > 0 else 0.0
                c_copy = c.copy()
                c_copy["dense_score"] = score
                dense_scored.append(c_copy)
        
        dense_scored.sort(key=lambda x: x.get("dense_score", 0), reverse=True)
        dense_results = dense_scored[:top_k*2]

        if strategy in ("bm25", "sparse"):
            return sparse_results[:top_k]
        elif strategy == "dense":
            return dense_results[:top_k]
        else:
            return hybrid_retriever.reciprocal_rank_fusion(
                dense_results=dense_results,
                sparse_results=sparse_results,
                top_k=top_k
            )

rag_orchestrator = RAGOrchestrator()

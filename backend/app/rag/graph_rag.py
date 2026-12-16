import re
import uuid
from collections import deque
from typing import Any, Dict, List, Optional, Set, Tuple
from sqlalchemy.orm import Session

from app.models.chunk import DocumentChunk
from app.models.graph import GraphEntity, GraphRelationship
from app.models.paper import Paper, PaperAnalysis
from app.models.project import Project
from app.rag.query_intelligence import entity_extractor


def _norm_key(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def _tokenize(text: str) -> Set[str]:
    return {t for t in re.findall(r"[a-z0-9][a-z0-9\-_.]{1,}", (text or "").lower()) if len(t) >= 2}


def _clean_label(text: str, max_len: int = 85) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 3].rstrip() + "..."


def _extract_field_items(field_dict: Any, limit: int = 5) -> List[str]:
    if not isinstance(field_dict, dict):
        return []
    status = field_dict.get("status")
    if status == "not_found":
        return []

    out: List[str] = []
    raw_items = field_dict.get("items") or []
    if isinstance(raw_items, list):
        for item in raw_items:
            s = str(item).strip()
            if s and len(s) >= 2:
                out.append(s)

    if not out and field_dict.get("text"):
        txt = str(field_dict["text"]).strip()
        # Split bullet/comma-like clauses into concise graph nodes when items list is absent
        parts = [p.strip(" .;:-") for p in re.split(r"[;\n]+", txt) if p.strip(" .;:-")]
        if parts:
            out.extend(parts[:limit])

    deduped: List[str] = []
    seen: Set[str] = set()
    for val in out:
        k = _norm_key(val)
        if k and k not in seen:
            seen.add(k)
            deduped.append(_clean_label(val))
        if len(deduped) >= limit:
            break
    return deduped


class GraphRAGService:
    """
    Phase 3 Knowledge Graph Builder & Graph-Based Retrieval Engine:
    - Extracts real Paper, Author, Method, Model, Dataset, Metric, Limitation, and FutureWork
      entities & typed relationships from Paper metadata, active PaperAnalysis, and DocumentChunk.
    - Persists deduplicated GraphEntity & GraphRelationship rows strictly scoped to project_id.
    - Supports multi-hop BFS traversal across paper-entity-paper bridges and citation links.
    """

    def build_project_graph(self, db: Session, project_id: str) -> Dict[str, Any]:
        papers = (
            db.query(Paper)
            .filter(Paper.project_id == project_id)
            .order_by(Paper.created_at.asc())
            .all()
        )

        # Clear prior project graph safely respecting FK order (relationships -> entities)
        db.query(GraphRelationship).filter(GraphRelationship.project_id == project_id).delete(
            synchronize_session=False
        )
        db.query(GraphEntity).filter(GraphEntity.project_id == project_id).delete(
            synchronize_session=False
        )
        db.flush()

        if not papers:
            db.commit()
            return {"entity_count": 0, "relationship_count": 0, "paper_count": 0}

        analyses_by_paper: Dict[str, PaperAnalysis] = {}
        active_analyses = (
            db.query(PaperAnalysis)
            .filter(
                PaperAnalysis.project_id == project_id,
                PaperAnalysis.is_active.is_(True),
                PaperAnalysis.status.in_(["COMPLETED", "PARTIAL"]),
            )
            .all()
        )
        for ana in active_analyses:
            analyses_by_paper[ana.paper_id] = ana

        entity_cache: Dict[Tuple[str, str], GraphEntity] = {}
        rel_keys: Set[Tuple[str, str, str]] = set()
        relationships_created: List[GraphRelationship] = []

        def get_or_create_entity(
            entity_type: str,
            name: str,
            paper_id: Optional[str] = None,
            extra_attrs: Optional[Dict[str, Any]] = None,
        ) -> Optional[GraphEntity]:
            clean_name = _clean_label(name, max_len=120)
            if not clean_name:
                return None
            key = (entity_type, _norm_key(clean_name))
            existing = entity_cache.get(key)
            if existing:
                attrs = dict(existing.attributes or {})
                pids = list(attrs.get("paper_ids") or [])
                if paper_id and paper_id not in pids:
                    pids.append(paper_id)
                attrs["paper_ids"] = pids
                if extra_attrs:
                    for ek, ev in extra_attrs.items():
                        if ev is not None and ek not in attrs:
                            attrs[ek] = ev
                existing.attributes = attrs
                return existing

            attrs = dict(extra_attrs or {})
            attrs["paper_ids"] = [paper_id] if paper_id else []
            ent = GraphEntity(
                id=str(uuid.uuid4()),
                project_id=project_id,
                name=clean_name,
                entity_type=entity_type,
                attributes=attrs,
            )
            entity_cache[key] = ent
            return ent

        def add_relationship(
            source: Optional[GraphEntity],
            target: Optional[GraphEntity],
            relation_type: str,
            confidence: str = "HIGH",
        ) -> None:
            if not source or not target or source.id == target.id:
                return
            rkey = (source.id, target.id, relation_type)
            if rkey in rel_keys:
                return
            rel_keys.add(rkey)
            rel = GraphRelationship(
                id=str(uuid.uuid4()),
                project_id=project_id,
                source_id=source.id,
                target_id=target.id,
                relation_type=relation_type,
                confidence=confidence,
            )
            relationships_created.append(rel)

        paper_entities_by_id: Dict[str, GraphEntity] = {}
        chunks_by_paper: Dict[str, List[DocumentChunk]] = {}
        all_chunks = (
            db.query(DocumentChunk)
            .filter(DocumentChunk.project_id == project_id)
            .order_by(DocumentChunk.chunk_index.asc())
            .all()
        )
        for ch in all_chunks:
            chunks_by_paper.setdefault(ch.paper_id, []).append(ch)

        # 1. Create Paper nodes + Author + Analysis + Chunk Entities
        for paper in papers:
            p_ent = get_or_create_entity(
                "Paper",
                paper.title or "Untitled Paper",
                paper_id=paper.id,
                extra_attrs={
                    "paper_id": paper.id,
                    "doi": paper.doi,
                    "year": paper.year or paper.publication_year,
                    "venue": paper.venue or paper.journal_name,
                },
            )
            if not p_ent:
                continue
            paper_entities_by_id[paper.id] = p_ent

            # Authors
            if isinstance(paper.authors, list):
                for author_name in paper.authors[:6]:
                    if isinstance(author_name, str) and author_name.strip():
                        a_ent = get_or_create_entity("Author", author_name.strip(), paper_id=paper.id)
                        add_relationship(p_ent, a_ent, "AUTHORED_BY", confidence="HIGH")

            # Structured PaperAnalysis extraction data
            ana = analyses_by_paper.get(paper.id)
            ed = ana.extraction_data if (ana and isinstance(ana.extraction_data, dict)) else (
                paper.extracted_findings if isinstance(paper.extracted_findings, dict) else {}
            )
            if ed:
                for method_item in _extract_field_items(ed.get("methodology"), limit=4):
                    m_ent = get_or_create_entity("Method", method_item, paper_id=paper.id)
                    add_relationship(p_ent, m_ent, "USES_METHOD", confidence="HIGH")

                for model_item in _extract_field_items(ed.get("models_algorithms"), limit=5):
                    mod_ent = get_or_create_entity("Model", model_item, paper_id=paper.id)
                    add_relationship(p_ent, mod_ent, "USES_MODEL", confidence="HIGH")

                for ds_item in _extract_field_items(ed.get("datasets"), limit=5):
                    ds_ent = get_or_create_entity("Dataset", ds_item, paper_id=paper.id)
                    add_relationship(p_ent, ds_ent, "USES_DATASET", confidence="HIGH")

                for met_item in _extract_field_items(ed.get("evaluation_metrics"), limit=5):
                    met_ent = get_or_create_entity("Metric", met_item, paper_id=paper.id)
                    add_relationship(p_ent, met_ent, "EVALUATES_METRIC", confidence="HIGH")

                for lim_item in _extract_field_items(ed.get("limitations"), limit=4):
                    lim_ent = get_or_create_entity("Limitation", lim_item, paper_id=paper.id)
                    add_relationship(p_ent, lim_ent, "REPORTS_LIMITATION", confidence="HIGH")

                for fw_item in _extract_field_items(ed.get("future_work"), limit=4):
                    fw_ent = get_or_create_entity("FutureWork", fw_item, paper_id=paper.id)
                    add_relationship(p_ent, fw_ent, "PROPOSES_FUTURE_WORK", confidence="MEDIUM")

            # Chunk + Abstract deterministic entity enrichment (captures methods/datasets/metrics even pre-analysis)
            paper_chunks = chunks_by_paper.get(paper.id, [])
            combined_text_parts = [paper.title or "", paper.abstract or ""]
            combined_text_parts.extend(c.content or "" for c in paper_chunks[:12])
            det = entity_extractor.extract("\n".join(combined_text_parts))

            for m_term in det.methods_models[:6]:
                ent = get_or_create_entity("Method", m_term.upper() if len(m_term) <= 4 else m_term.title(), paper_id=paper.id)
                add_relationship(p_ent, ent, "USES_METHOD", confidence="MEDIUM")

            for ds_term in det.datasets[:5]:
                ent = get_or_create_entity("Dataset", ds_term.upper() if len(ds_term) <= 4 else ds_term.title(), paper_id=paper.id)
                add_relationship(p_ent, ent, "USES_DATASET", confidence="MEDIUM")

            for met_term in det.metrics[:5]:
                ent = get_or_create_entity("Metric", met_term.upper() if len(met_term) <= 4 else met_term.title(), paper_id=paper.id)
                add_relationship(p_ent, ent, "EVALUATES_METRIC", confidence="MEDIUM")

        # 2. Paper-to-Paper Citation / Reference Cross-Links inside project
        for src_paper in papers:
            src_ent = paper_entities_by_id.get(src_paper.id)
            if not src_ent:
                continue
            src_chunks = chunks_by_paper.get(src_paper.id, [])
            src_corpus = "\n".join(
                [src_paper.abstract or ""] + [c.content or "" for c in src_chunks]
            ).lower()
            if not src_corpus:
                continue

            for tgt_paper in papers:
                if tgt_paper.id == src_paper.id:
                    continue
                tgt_ent = paper_entities_by_id.get(tgt_paper.id)
                if not tgt_ent:
                    continue
                cited = False
                if tgt_paper.doi and tgt_paper.doi.strip().lower() in src_corpus:
                    cited = True
                elif tgt_paper.title and len(tgt_paper.title.strip()) >= 18 and tgt_paper.title.strip().lower() in src_corpus:
                    cited = True
                if cited:
                    add_relationship(src_ent, tgt_ent, "CITES", confidence="HIGH")

        if entity_cache:
            db.add_all(list(entity_cache.values()))
            db.flush()
        if relationships_created:
            db.add_all(relationships_created)
        db.commit()
        return {
            "entity_count": len(entity_cache),
            "relationship_count": len(relationships_created),
            "paper_count": len(papers),
        }

    def ensure_project_graph(self, db: Session, project_id: str, force_rebuild: bool = False) -> None:
        if force_rebuild:
            self.build_project_graph(db, project_id)
            return

        paper_count = db.query(Paper).filter(Paper.project_id == project_id).count()
        if paper_count == 0:
            return

        stored_paper_nodes = (
            db.query(GraphEntity)
            .filter(GraphEntity.project_id == project_id, GraphEntity.entity_type == "Paper")
            .count()
        )
        if stored_paper_nodes != paper_count:
            self.build_project_graph(db, project_id)

    def get_project_graph_payload(
        self,
        db: Session,
        project: Project,
        force_rebuild: bool = False,
    ) -> Dict[str, Any]:
        self.ensure_project_graph(db, project.id, force_rebuild=force_rebuild)

        entities = (
            db.query(GraphEntity)
            .filter(GraphEntity.project_id == project.id)
            .all()
        )
        relationships = (
            db.query(GraphRelationship)
            .filter(GraphRelationship.project_id == project.id)
            .all()
        )

        root_id = f"project_{project.id}"
        nodes: List[Dict[str, Any]] = [
            {
                "id": root_id,
                "label": project.title,
                "type": "Project",
                "val": 25,
                "attributes": {"project_id": project.id},
            }
        ]
        edges: List[Dict[str, Any]] = []

        size_by_type = {
            "Paper": 16,
            "Method": 11,
            "Model": 11,
            "Dataset": 10,
            "Metric": 9,
            "Limitation": 10,
            "FutureWork": 9,
            "Author": 8,
        }

        for ent in entities:
            label = ent.name if len(ent.name) <= 45 else ent.name[:42].rstrip() + "..."
            nodes.append({
                "id": ent.id,
                "label": label,
                "full_name": ent.name,
                "type": ent.entity_type,
                "val": size_by_type.get(ent.entity_type, 9),
                "attributes": ent.attributes or {},
            })
            if ent.entity_type == "Paper":
                edges.append({
                    "source": root_id,
                    "target": ent.id,
                    "label": "CONTAINS",
                })

        for rel in relationships:
            edges.append({
                "source": rel.source_id,
                "target": rel.target_id,
                "label": rel.relation_type,
                "confidence": rel.confidence,
            })

        return {
            "nodes": nodes,
            "edges": edges,
            "stats": {
                "entity_count": len(entities),
                "relationship_count": len(relationships),
            },
        }

    def retrieve_via_graph(
        self,
        db: Session,
        project_id: str,
        query: str,
        seed_entities: Optional[List[str]] = None,
        paper_ids: Optional[List[str]] = None,
        max_hops: int = 2,
        top_k: int = 6,
    ) -> Dict[str, Any]:
        """
        Matches query terms & seed entities against GraphEntity nodes, performs bounded BFS
        over GraphRelationship edges to discover bridged entities and connected papers,
        and retrieves ranked DocumentChunk passages strictly scoped to project_id.
        """
        self.ensure_project_graph(db, project_id)

        entities = db.query(GraphEntity).filter(GraphEntity.project_id == project_id).all()
        if not entities:
            return {
                "chunks": [],
                "bridge_entities": [],
                "connected_paper_ids": [],
                "graph_paths": [],
            }

        relationships = db.query(GraphRelationship).filter(GraphRelationship.project_id == project_id).all()
        ent_by_id: Dict[str, GraphEntity] = {e.id: e for e in entities}

        # Build bidirectional adjacency for graph-bridge discovery
        adj: Dict[str, List[Tuple[str, str, bool]]] = {}
        for rel in relationships:
            adj.setdefault(rel.source_id, []).append((rel.target_id, rel.relation_type, True))
            adj.setdefault(rel.target_id, []).append((rel.source_id, rel.relation_type, False))

        det = entity_extractor.extract(query or "")
        seed_terms = set(_tokenize(query))
        for term in (
            det.methods_models
            + det.datasets
            + det.metrics
            + det.quoted_terms
            + (seed_entities or [])
        ):
            seed_terms.update(_tokenize(term))
            if term:
                seed_terms.add(_norm_key(term))

        # Match seed graph nodes
        scored_seeds: List[Tuple[float, GraphEntity]] = []
        for ent in entities:
            ent_norm = _norm_key(ent.name)
            ent_tokens = _tokenize(ent.name)
            overlap = len(seed_terms.intersection(ent_tokens))
            exact_hit = 1 if (ent_norm and (ent_norm in _norm_key(query) or ent_norm in seed_terms)) else 0
            paper_match = 1 if (paper_ids and (ent.attributes or {}).get("paper_id") in paper_ids) else 0
            score = exact_hit * 2.0 + overlap * 0.6 + paper_match * 1.5
            if score > 0:
                scored_seeds.append((score, ent))

        scored_seeds.sort(key=lambda x: x[0], reverse=True)
        seed_queue = deque()
        visited_depth: Dict[str, int] = {}
        graph_paths: List[str] = []

        for _, ent in scored_seeds[:8]:
            seed_queue.append((ent.id, 0, ent.name))
            visited_depth[ent.id] = 0

        discovered_paper_scores: Dict[str, float] = {}
        bridge_entities: List[str] = []
        seen_bridges: Set[str] = set()

        bounded_hops = max(1, min(3, int(max_hops)))
        while seed_queue:
            curr_id, depth, path_str = seed_queue.popleft()
            curr_ent = ent_by_id.get(curr_id)
            if not curr_ent:
                continue

            attrs = curr_ent.attributes or {}
            ent_paper_ids = list(attrs.get("paper_ids") or [])
            if curr_ent.entity_type == "Paper" and attrs.get("paper_id"):
                if attrs["paper_id"] not in ent_paper_ids:
                    ent_paper_ids.append(attrs["paper_id"])

            hop_weight = 1.0 / float(depth + 1)
            for pid in ent_paper_ids:
                discovered_paper_scores[pid] = max(discovered_paper_scores.get(pid, 0.0), hop_weight)

            if curr_ent.entity_type != "Paper":
                b_key = _norm_key(curr_ent.name)
                if b_key not in seen_bridges:
                    seen_bridges.add(b_key)
                    bridge_entities.append(curr_ent.name)

            if depth >= bounded_hops:
                continue

            for nbr_id, rel_type, forward in adj.get(curr_id, []):
                nbr_ent = ent_by_id.get(nbr_id)
                if not nbr_ent:
                    continue
                arrow = f"--{rel_type}-->" if forward else f"<--{rel_type}--"
                next_path = f"{path_str} {arrow} {nbr_ent.name}"
                if len(graph_paths) < 12 and depth >= 0:
                    graph_paths.append(next_path)

                if nbr_id not in visited_depth or depth + 1 < visited_depth[nbr_id]:
                    visited_depth[nbr_id] = depth + 1
                    seed_queue.append((nbr_id, depth + 1, next_path))

        target_paper_ids = list(discovered_paper_scores.keys())
        if paper_ids:
            filtered = [pid for pid in target_paper_ids if pid in set(paper_ids)]
            target_paper_ids = filtered if filtered else list(paper_ids)

        if not target_paper_ids:
            return {
                "chunks": [],
                "bridge_entities": bridge_entities[:10],
                "connected_paper_ids": [],
                "graph_paths": graph_paths[:8],
            }

        # Fetch chunks belonging only to discovered papers within this project
        papers_map = {
            p.id: p
            for p in db.query(Paper).filter(Paper.project_id == project_id, Paper.id.in_(target_paper_ids)).all()
        }
        candidate_chunks = (
            db.query(DocumentChunk)
            .filter(
                DocumentChunk.project_id == project_id,
                DocumentChunk.paper_id.in_(target_paper_ids),
            )
            .all()
        )

        scoring_terms = set(seed_terms)
        for b in bridge_entities[:8]:
            scoring_terms.update(_tokenize(b))

        ranked_chunks: List[Dict[str, Any]] = []
        for c in candidate_chunks:
            c_tokens = _tokenize(c.content)
            term_hits = len(scoring_terms.intersection(c_tokens))
            paper_boost = discovered_paper_scores.get(c.paper_id, 0.25)
            # Favor chunks that mention either query terms or bridge entities
            graph_score = round(paper_boost * 0.55 + min(1.0, term_hits / max(1.0, len(scoring_terms) * 0.4)) * 0.45, 6)
            if term_hits == 0 and paper_boost < 0.5:
                continue

            paper_obj = papers_map.get(c.paper_id)
            c_idx = c.chunk_index if c.chunk_index is not None else 0
            ranked_chunks.append({
                "id": str(c.id),
                "paper_id": str(c.paper_id),
                "parent_id": str(c.parent_id) if c.parent_id else None,
                "chunk_metadata": c.chunk_metadata,
                "content": c.content,
                "section_name": c.section_name or "General",
                "page_number": c.page_number or 1,
                "chunk_index": c_idx,
                "paragraph_number": c_idx + 1,
                "graph_score": graph_score,
                "rrf_score": round(graph_score * 0.03, 6),
                "source_strategy": "graph",
                "graph_entities": bridge_entities[:6],
                "graph_paths": graph_paths[:4],
                "paper": {
                    "id": str(c.paper_id),
                    "title": paper_obj.title if paper_obj else "Indexed Paper",
                    "doi": paper_obj.doi if paper_obj else None,
                    "year": paper_obj.year if paper_obj else None,
                },
            })

        ranked_chunks.sort(key=lambda x: x["graph_score"], reverse=True)
        return {
            "chunks": ranked_chunks[:top_k],
            "bridge_entities": bridge_entities[:10],
            "connected_paper_ids": target_paper_ids,
            "graph_paths": graph_paths[:8],
        }


graph_rag_service = GraphRAGService()

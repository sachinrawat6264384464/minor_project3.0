from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session
from app.models.chunk import DocumentChunk
from app.models.paper import Paper, PaperSection


class ParentChildContextRetriever:
    """
    Hierarchical & Parent-Child RAG:
    Matches fine-grained child chunks precisely while enriching them with
    parent PaperSection context and adjacent chunk neighbors scoped strictly to project_id.
    """

    def enrich_child_with_parent_context(
        self,
        child_chunks: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        enriched = []
        for chunk in child_chunks:
            c = chunk.copy()
            section = c.get("section_name", "General Text")
            page_num = c.get("page_number", 1)
            parent_excerpt = c.get("parent_section_content") or ""
            neighbor_txt = c.get("neighbor_context") or ""

            parts = [f"[Document Section: {section} | Page {page_num}]", c.get("content", "")]
            if neighbor_txt:
                parts.append(f"[Adjacent Context]: {neighbor_txt}")
            elif parent_excerpt and parent_excerpt not in (c.get("content") or ""):
                parts.append(f"[Section Overview]: {parent_excerpt[:400]}")

            c["llm_context_snippet"] = "\n".join(parts)
            enriched.append(c)
        return enriched

    def enrich_with_db_parents(
        self,
        db: Session,
        project_id: str,
        child_chunks: List[Dict[str, Any]],
        max_parent_chars: int = 900,
    ) -> List[Dict[str, Any]]:
        """
        Look up parent PaperSection records (via parent_id or paper_id+section_name)
        and adjacent sibling chunks (chunk_index - 1, chunk_index + 1) strictly within project_id.
        """
        if not child_chunks:
            return []

        paper_ids = {c.get("paper_id") for c in child_chunks if c.get("paper_id")}
        parent_ids = {c.get("parent_id") for c in child_chunks if c.get("parent_id")}

        sections_by_id: Dict[str, PaperSection] = {}
        sections_by_key: Dict[Tuple[str, str], PaperSection] = {}
        if paper_ids:
            sec_query = (
                db.query(PaperSection)
                .join(Paper, Paper.id == PaperSection.paper_id)
                .filter(Paper.project_id == project_id, PaperSection.paper_id.in_(paper_ids))
            )
            for sec in sec_query.all():
                sections_by_id[sec.id] = sec
                sections_by_key[(sec.paper_id, (sec.section_name or "").lower())] = sec

        # Collect neighbor chunk indices per paper
        neighbor_indices_needed: Dict[str, set] = {}
        for c in child_chunks:
            pid = c.get("paper_id")
            idx = c.get("chunk_index")
            if pid and idx is not None:
                s = neighbor_indices_needed.setdefault(pid, set())
                if int(idx) > 0:
                    s.add(int(idx) - 1)
                s.add(int(idx) + 1)

        chunks_by_paper_idx: Dict[Tuple[str, int], DocumentChunk] = {}
        if neighbor_indices_needed:
            all_wanted = set().union(*neighbor_indices_needed.values())
            neighbor_rows = (
                db.query(DocumentChunk)
                .filter(
                    DocumentChunk.project_id == project_id,
                    DocumentChunk.paper_id.in_(paper_ids),
                    DocumentChunk.chunk_index.in_(all_wanted),
                )
                .all()
            )
            for nr in neighbor_rows:
                chunks_by_paper_idx[(nr.paper_id, int(nr.chunk_index))] = nr

        enriched: List[Dict[str, Any]] = []
        for chunk in child_chunks:
            c = chunk.copy()
            pid = c.get("paper_id") or ""
            sec_name = c.get("section_name") or ""
            parent_sec: Optional[PaperSection] = None

            if c.get("parent_id") and c["parent_id"] in sections_by_id:
                parent_sec = sections_by_id[c["parent_id"]]
            elif pid and sec_name:
                parent_sec = sections_by_key.get((pid, sec_name.lower()))

            if parent_sec and parent_sec.content:
                c["parent_section_id"] = parent_sec.id
                c["parent_section_content"] = parent_sec.content[:max_parent_chars]

            c_idx = c.get("chunk_index")
            if pid and c_idx is not None:
                neighbor_parts: List[str] = []
                prev_ch = chunks_by_paper_idx.get((pid, int(c_idx) - 1))
                next_ch = chunks_by_paper_idx.get((pid, int(c_idx) + 1))
                if prev_ch and prev_ch.content:
                    neighbor_parts.append(prev_ch.content[-260:].strip())
                if next_ch and next_ch.content:
                    neighbor_parts.append(next_ch.content[:260].strip())
                if neighbor_parts:
                    c["neighbor_context"] = " ... ".join(neighbor_parts)

            enriched.append(c)

        return self.enrich_child_with_parent_context(enriched)


parent_child_retriever = ParentChildContextRetriever()

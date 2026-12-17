import re
from typing import List, Dict, Any

from app.services.figure_extractor import bbox_to_location_label

FIG_MENTION_RE = re.compile(r"\b(?:Figure|Fig\.?)\s+(\d+(?:\.\d+)?[a-z]?)\b", re.IGNORECASE)


class CitationBuilder:
    def build_citations(self, retrieved_chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Build strict, non-fabricated citation cards from retrieved document chunks,
        including subsection heading, page region location, and figure labels.
        """
        citations = []
        seen_keys = set()

        for chunk in retrieved_chunks:
            paper = chunk.get("paper", {})
            paper_id = chunk.get("paper_id") or paper.get("id", "unknown")
            page_num = chunk.get("page_number") or 1
            c_idx = chunk.get("chunk_index")
            para_num = chunk.get("paragraph_number") or ((int(c_idx) + 1) if c_idx is not None else 1)
            section = chunk.get("section_name") or "General Text"
            raw_content = (chunk.get("content") or "").strip()
            excerpt = raw_content[:320] + ("..." if len(raw_content) > 320 else "")

            meta = chunk.get("chunk_metadata") or {}
            orig_section = chunk.get("original_section") or meta.get("original_section")
            raw_bbox = chunk.get("bbox") or meta.get("bbox")
            bbox = (
                [round(float(x), 1) for x in raw_bbox[:4]]
                if isinstance(raw_bbox, (list, tuple)) and len(raw_bbox) >= 4
                else None
            )
            loc_label = (
                chunk.get("location_label")
                or meta.get("location_label")
                or bbox_to_location_label(bbox)
            )

            fig_labels: List[str] = []
            seen_figs = set()
            for lbl in list(chunk.get("figure_labels") or meta.get("figure_labels") or []):
                norm_lbl = str(lbl).strip()
                if norm_lbl and norm_lbl not in seen_figs:
                    seen_figs.add(norm_lbl)
                    fig_labels.append(norm_lbl)
            # Only add regex matches from content if chunk explicitly didn't already carry page-anchored labels
            if not fig_labels:
                for m in FIG_MENTION_RE.finditer(raw_content):
                    norm_lbl = f"Figure {m.group(1)}"
                    if norm_lbl not in seen_figs:
                        seen_figs.add(norm_lbl)
                        fig_labels.append(norm_lbl)
                        if len(fig_labels) >= 4:
                            break

            version_id = chunk.get("version_id") or meta.get("version_id")
            version_number = chunk.get("version_number") or meta.get("version_number")
            version_label = chunk.get("version_label") or meta.get("version_label") or (
                f"v{version_number}" if version_number is not None else None
            )
            pub_status = chunk.get("publication_status") or meta.get("publication_status")

            ver_tag = f"v{version_number}" if version_number is not None else (version_id or "v1")
            key = f"{paper_id}_{ver_tag}_p{page_num}_para{para_num}"
            if key not in seen_keys:
                seen_keys.add(key)
                citations.append({
                    "paper_id": paper_id,
                    "title": paper.get("title", "Indexed Academic Paper"),
                    "year": paper.get("year"),
                    "doi": paper.get("doi"),
                    "page_number": page_num,
                    "paragraph_number": para_num,
                    "section_name": section,
                    "original_section": orig_section,
                    "location_label": loc_label,
                    "bbox": bbox,
                    "figure_labels": fig_labels,
                    "excerpt": excerpt,
                    "version_id": version_id,
                    "version_number": version_number,
                    "version_label": version_label,
                    "publication_status": pub_status,
                })
        return citations

citation_builder = CitationBuilder()

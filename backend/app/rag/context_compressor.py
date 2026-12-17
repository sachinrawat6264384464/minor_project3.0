import re
from typing import Any, Dict, List, Optional, Set


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _word_set(text: str) -> Set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", (text or "").lower()))


def _jaccard_similarity(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    union = len(a | b)
    if union == 0:
        return 0.0
    return len(a & b) / float(union)


class ContextCompressor:
    """
    Layer 5: Context Management & Compression.
    - Deduplicates near-identical or overlapping passages while keeping citation metadata intact.
    - Performs extractive compression preserving verbatim relevant sentences & quantitative claims.
    - Groups evidence by research paper while maintaining 1-to-1 global [Source N] indexing.
    - Enforces provider-aware token budgets without dropping source references.
    """

    def deduplicate_chunks(
        self,
        chunks: List[Dict[str, Any]],
        similarity_threshold: float = 0.78,
    ) -> List[Dict[str, Any]]:
        if not chunks:
            return []

        def _score_of(ch: Dict[str, Any]) -> float:
            return float(
                ch.get("rerank_score")
                or ch.get("multi_hop_rrf_score")
                or ch.get("multi_query_rrf_score")
                or ch.get("rrf_score")
                or ch.get("graph_score")
                or ch.get("dense_score")
                or 0.0
            )

        ranked = sorted(chunks, key=_score_of, reverse=True)
        kept: List[Dict[str, Any]] = []
        kept_ids: Set[str] = set()
        kept_words_by_paper: Dict[str, List[Set[str]]] = {}

        for ch in ranked:
            cid = str(ch.get("id") or "")
            if cid and cid in kept_ids:
                continue

            pid = str(ch.get("paper_id") or "")
            vid = str(ch.get("version_id") or (ch.get("chunk_metadata") or {}).get("version_id") or "v1")
            dedup_scope = f"{pid}:{vid}"
            words = _word_set(ch.get("content") or "")
            if words:
                is_dup = False
                for existing_words in kept_words_by_paper.get(dedup_scope, []):
                    if _jaccard_similarity(words, existing_words) >= similarity_threshold:
                        is_dup = True
                        break
                if is_dup:
                    continue

            if cid:
                kept_ids.add(cid)
            if words:
                kept_words_by_paper.setdefault(dedup_scope, []).append(words)
            kept.append(ch.copy())

        return kept

    def extractive_compress(
        self,
        query: str,
        content: str,
        max_chars: int = 950,
    ) -> str:
        clean = re.sub(r"\s+", " ", (content or "").strip())
        if len(clean) <= max_chars:
            return clean

        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
        if len(sentences) <= 2:
            return clean[:max_chars].rstrip() + "..."

        q_tokens = _word_set(query)
        scored_sents: List[tuple] = []
        for idx, sent in enumerate(sentences):
            s_tokens = _word_set(sent)
            overlap = len(q_tokens & s_tokens)
            has_num = 1.0 if re.search(r"\b\d+(?:\.\d+)?%?\b", sent) else 0.0
            has_cue = 1.0 if re.search(
                r"\b(?:limitation|however|outperform|contradict|propose|dataset|metric|recall|accuracy|f1)\b",
                sent,
                re.IGNORECASE,
            ) else 0.0
            pos_bonus = 0.4 if idx == 0 else 0.0
            score = overlap * 1.5 + has_num * 0.8 + has_cue * 0.9 + pos_bonus
            scored_sents.append((score, idx, sent))

        # Select highest scoring sentences, then re-order by original position
        scored_sents.sort(key=lambda x: x[0], reverse=True)
        chosen: List[tuple] = []
        used_chars = 0
        for _, idx, sent in scored_sents:
            add_len = len(sent) + (1 if chosen else 0)
            if used_chars + add_len <= max_chars or not chosen:
                chosen.append((idx, sent))
                used_chars += add_len
            if used_chars >= max_chars:
                break

        chosen.sort(key=lambda x: x[0])
        compressed = " ".join(s for _, s in chosen)
        if len(compressed) > max_chars:
            return compressed[:max_chars].rstrip() + "..."
        return compressed

    def prepare_context(
        self,
        query: str,
        chunks: List[Dict[str, Any]],
        evidence_bundle: Optional[Dict[str, Any]] = None,
        provider: str = "cloudflare",
        token_budget: Optional[int] = None,
        workspace_catalog: Optional[str] = None,
    ) -> Dict[str, Any]:
        if token_budget is None:
            token_budget = 1400 if (provider or "").lower() == "ollama" else 3000

        deduped = self.deduplicate_chunks(chunks)
        if not deduped:
            return {
                "selected_chunks": [],
                "compressed_context": "",
                "stats": {
                    "original_count": len(chunks),
                    "deduped_count": 0,
                    "selected_count": 0,
                    "estimated_tokens": 0,
                    "token_budget": token_budget,
                    "papers_represented": 0,
                },
            }

        per_chunk_chars = 750 if (provider or "").lower() == "ollama" else 1150

        # Select chunks up to token budget while preserving citation provenance
        selected_chunks: List[Dict[str, Any]] = []
        formatted_entries: Dict[int, str] = {}  # index -> formatted source block
        running_tokens = 0

        # Reserve small budget slice for Cross-Paper Matrix + scientific integrity guardrails
        matrix_block = ""
        if evidence_bundle:
            matrix_lines: List[str] = []
            matrix = evidence_bundle.get("cross_paper_matrix") or []
            if len(matrix) >= 2:
                matrix_lines.append("### Cross-Paper Evidence Summary")
                for row in matrix[:5]:
                    parts = [f"- **{row.get('title', 'Paper')}** (Pages {row.get('pages_cited', [])})"]
                    if row.get("methods"):
                        parts.append(f"Methods/Models: {', '.join(row['methods'][:3])}")
                    if row.get("datasets"):
                        parts.append(f"Datasets: {', '.join(row['datasets'][:3])}")
                    if row.get("metrics"):
                        parts.append(f"Metrics: {', '.join(row['metrics'][:3])}")
                    if row.get("limitations"):
                        parts.append(f"Limitations: {', '.join(row['limitations'][:2])}")
                    matrix_lines.append(" | ".join(parts))
            if evidence_bundle.get("absence_warning"):
                matrix_lines.append(f"NOTE: {evidence_bundle['absence_warning']}")
            if matrix_lines:
                matrix_block = "\n".join(matrix_lines)

        catalog_block = (workspace_catalog or "").strip()
        catalog_tokens = _estimate_tokens(catalog_block)
        matrix_tokens = _estimate_tokens(matrix_block)
        reserved = min(matrix_tokens + catalog_tokens, int(token_budget * 0.35))
        chunk_budget = max(350, token_budget - reserved)

        for chunk in deduped:
            source_num = len(selected_chunks) + 1
            paper = chunk.get("paper", {}) or {}
            p_title = paper.get("title") or "Indexed Paper"
            page_num = chunk.get("page_number") or 1
            section = chunk.get("section_name") or "Text"
            para_num = chunk.get("paragraph_number") or ((chunk.get("chunk_index") or 0) + 1)
            stance = chunk.get("evidence_stance") or "supporting"
            v_num = chunk.get("version_number")
            v_id = chunk.get("version_id")
            v_label = chunk.get("version_label") or (f"v{v_num}" if v_num is not None else None)
            pub_status = chunk.get("publication_status")

            compressed_body = self.extractive_compress(
                query=query,
                content=chunk.get("content") or "",
                max_chars=per_chunk_chars,
            )
            parent_note = ""
            if chunk.get("neighbor_context"):
                parent_note = f"\n[Adjacent Context]: {str(chunk['neighbor_context'])[:260]}"
            elif chunk.get("parent_section_content") and stance in ("methodology", "limitation"):
                parent_note = f"\n[Section Context]: {str(chunk['parent_section_content'])[:260]}"

            meta = chunk.get("chunk_metadata") or {}
            orig_section = chunk.get("original_section") or meta.get("original_section")
            loc_label = chunk.get("location_label") or meta.get("location_label")
            fig_labels = list(chunk.get("figure_labels") or meta.get("figure_labels") or [])

            section_display = (
                f"{section} ({orig_section})"
                if orig_section and orig_section.lower() != section.lower()
                else section
            )
            loc_suffix = f" | Location: {loc_label}" if loc_label else ""
            fig_suffix = f" | Figures: {', '.join(fig_labels)}" if fig_labels else ""

            version_suffix = ""
            if v_id or v_label:
                ver_text = v_label or "v1"
                version_suffix = f" | Version: {ver_text}" + (f" ({pub_status})" if pub_status else "")

            header = (
                f"[Source {source_num} | Paper: {p_title} | Page {page_num} | "
                f"Section: {section_display} | Paragraph #{para_num}{loc_suffix}{fig_suffix} | "
                f"Type: {stance}{version_suffix}]"
            )
            block = f"{header}\n{compressed_body}{parent_note}"
            blk_tokens = _estimate_tokens(block)

            if selected_chunks and (running_tokens + blk_tokens > chunk_budget):
                break

            c_copy = chunk.copy()
            c_copy["source_number"] = source_num
            c_copy["compressed_content"] = compressed_body
            selected_chunks.append(c_copy)
            formatted_entries[source_num - 1] = block
            running_tokens += blk_tokens

        # Group selected entries cleanly by Research Paper for structured reasoning
        grouped_blocks: List[str] = []
        paper_order: List[str] = []
        blocks_by_paper: Dict[str, List[str]] = {}
        titles_by_paper: Dict[str, str] = {}

        for idx, ch in enumerate(selected_chunks):
            pid = str(ch.get("paper_id") or "unknown")
            if pid not in blocks_by_paper:
                paper_order.append(pid)
                blocks_by_paper[pid] = []
                titles_by_paper[pid] = (ch.get("paper") or {}).get("title") or "Indexed Paper"
            blocks_by_paper[pid].append(formatted_entries[idx])

        for pid in paper_order:
            grouped_blocks.append(f"=== Paper: {titles_by_paper[pid]} ===\n" + "\n\n".join(blocks_by_paper[pid]))

        context_sections = []
        if catalog_block:
            context_sections.append(catalog_block)
        context_sections.append("\n\n".join(grouped_blocks))
        if matrix_block and (_estimate_tokens("\n\n".join(context_sections)) + matrix_tokens <= token_budget):
            context_sections.append(matrix_block)

        final_context = "\n\n".join(s for s in context_sections if s)
        return {
            "selected_chunks": selected_chunks,
            "compressed_context": final_context,
            "stats": {
                "original_count": len(chunks),
                "deduped_count": len(deduped),
                "selected_count": len(selected_chunks),
                "estimated_tokens": _estimate_tokens(final_context),
                "token_budget": token_budget,
                "papers_represented": len(paper_order),
            },
        }


context_compressor = ContextCompressor()

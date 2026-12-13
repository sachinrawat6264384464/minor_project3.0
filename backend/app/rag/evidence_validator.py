import re
from typing import Dict, Any, List, Optional, Set, Tuple
from app.schemas.extraction import Evidence, ExtractedField, PaperExtractionData, EXTRACTION_FIELD_NAMES

# Expected primary normalized sections per extracted field (for corroboration confidence scoring)
EXPECTED_SECTIONS_BY_FIELD: Dict[str, Set[str]] = {
    "objective": {"Abstract", "Introduction"},
    "problem_statement": {"Abstract", "Introduction", "Problem Statement", "Background"},
    "methodology": {"Methodology", "Experimental Setup"},
    "models_algorithms": {"Methodology", "Experimental Setup", "Abstract"},
    "datasets": {"Dataset", "Experimental Setup", "Results", "Methodology"},
    "evaluation_metrics": {"Experimental Setup", "Results"},
    "results": {"Results", "Discussion", "Abstract"},
    "limitations": {"Limitations", "Discussion", "Conclusion", "Conclusion & Future Work"},
    "future_work": {"Future Work", "Conclusion", "Conclusion & Future Work", "Discussion"},
}

NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?%?\b")


def normalize_text_for_matching(text: str) -> str:
    """Normalize whitespace, ligatures, unicode quotes/dashes, and casing for safe substring checks."""
    if not text:
        return ""
    cleaned = (
        text.replace("\ufb00", "ff")
        .replace("\ufb01", "fi")
        .replace("\ufb02", "fl")
        .replace("\ufb03", "ffi")
        .replace("\ufb04", "ffl")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2013", "-")
        .replace("\u2014", "-")
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip().lower()
    # Strip trailing punctuation differences
    cleaned = re.sub(r"\s+([.,;:!?])", r"\1", cleaned)
    return cleaned


def _extract_numbers(text: str) -> Set[str]:
    # Strip thousands separators (e.g., 1,000 -> 1000) before matching numeric tokens
    normalized = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text or "")
    return {m.rstrip("%") for m in NUMBER_RE.findall(normalized)}


class EvidenceValidationReport:
    def __init__(self):
        self.valid_evidence_count: int = 0
        self.rejected_evidence_count: int = 0
        self.rejection_reasons: List[str] = []


class EvidenceValidator:
    """
    Validates LLM-extracted fields and citations against persisted paper chunks.
    Rejects fabricated quotes, mismatched page numbers, cross-paper chunk IDs,
    duplicate evidence, and unsupported numerical claims.
    """

    def verify_quote_in_chunk(self, quote: str, chunk_content: str) -> Tuple[bool, float]:
        """
        Verify that the quote exists inside chunk_content after safe normalization.
        Returns (is_valid, match_quality_0_to_1).
        """
        norm_quote = normalize_text_for_matching(quote)
        norm_chunk = normalize_text_for_matching(chunk_content)

        if len(norm_quote) < 5 or not norm_chunk:
            return False, 0.0

        # Reject ellipses-fabricated disjoint jumps unless exact prefix+suffix match
        if norm_quote in norm_chunk:
            return True, 1.0

        # Strip outer punctuation and retry exact substring
        trimmed_quote = norm_quote.strip(" .,:;\"'()")
        if len(trimmed_quote) >= 5 and trimmed_quote in norm_chunk:
            return True, 0.98

        # Check ordered contiguous sliding window for minor OCR hyphenation differences
        quote_no_hyphen = re.sub(r"-\s+", "", trimmed_quote)
        chunk_no_hyphen = re.sub(r"-\s+", "", norm_chunk)
        if len(quote_no_hyphen) >= 5 and quote_no_hyphen in chunk_no_hyphen:
            return True, 0.95

        # Numeric safeguard: any numbers cited in quote must exist in the chunk
        q_nums = _extract_numbers(norm_quote)
        c_nums = _extract_numbers(norm_chunk)
        if q_nums and not q_nums.issubset(c_nums):
            return False, 0.0

        # Strict high-overlap word sequence check (for slight punctuation differences on >= 6 words)
        q_words = re.findall(r"\w+", trimmed_quote)
        c_words = re.findall(r"\w+", norm_chunk)
        if len(q_words) >= 6 and len(c_words) >= len(q_words):
            q_set = set(q_words)
            overlap = sum(1 for w in q_words if w in set(c_words)) / len(q_words)
            if overlap >= 0.92:
                # Verify words appear within a tight localized span inside the chunk
                c_positions = [idx for idx, w in enumerate(c_words) if w in q_set]
                if len(c_positions) >= int(len(q_words) * 0.9):
                    for start_i in range(len(c_positions)):
                        window_end = c_positions[start_i] + int(len(q_words) * 1.4)
                        in_window = sum(1 for p in c_positions[start_i:] if p <= window_end)
                        if in_window >= int(len(q_words) * 0.9):
                            return True, 0.85

        return False, 0.0

    def validate_field(
        self,
        field_name: str,
        raw_field: Dict[str, Any],
        target_paper_id: str,
        chunks_by_id: Dict[str, Dict[str, Any]],
    ) -> Tuple[ExtractedField, EvidenceValidationReport]:
        report = EvidenceValidationReport()
        raw_status = str(raw_field.get("status") or "not_found").strip().lower()
        if raw_status not in ("found", "not_found", "uncertain"):
            raw_status = "uncertain"

        if raw_status == "not_found":
            return ExtractedField(status="not_found", text=None, items=[], evidence=[], confidence=None), report

        raw_text = raw_field.get("text")
        if isinstance(raw_text, str):
            raw_text = raw_text.strip() or None
        else:
            raw_text = None

        raw_items = raw_field.get("items") or []
        clean_items: List[str] = []
        seen_items: Set[str] = set()
        if isinstance(raw_items, list):
            for item in raw_items:
                if isinstance(item, str):
                    s = item.strip()
                    if s and s.lower() not in seen_items:
                        seen_items.add(s.lower())
                        clean_items.append(s)

        raw_evidence_list = raw_field.get("evidence") or []
        if not isinstance(raw_evidence_list, list):
            raw_evidence_list = []

        valid_evidence: List[Evidence] = []
        seen_evidence_keys: Set[Tuple[str, str]] = set()
        match_qualities: List[float] = []
        matched_sections: Set[str] = set()

        for ev in raw_evidence_list:
            if not isinstance(ev, dict):
                report.rejected_evidence_count += 1
                report.rejection_reasons.append("Malformed evidence entry")
                continue

            chunk_id = str(ev.get("chunk_id") or "").strip()
            quote = str(ev.get("quote") or "").strip()
            page_num = ev.get("page_number")

            # 1. Verify chunk exists and belongs strictly to target paper
            chunk = chunks_by_id.get(chunk_id)
            if not chunk or str(chunk.get("paper_id")) != str(target_paper_id):
                report.rejected_evidence_count += 1
                report.rejection_reasons.append(f"Chunk '{chunk_id}' invalid or belongs to another paper")
                continue

            # 2. Verify page number matches stored chunk metadata
            chunk_page = int(chunk.get("page_number") or 1)
            try:
                provided_page = int(page_num)
            except (TypeError, ValueError):
                provided_page = -1

            if provided_page != chunk_page:
                report.rejected_evidence_count += 1
                report.rejection_reasons.append(
                    f"Page mismatch on chunk '{chunk_id}': got {page_num}, actual {chunk_page}"
                )
                continue

            # 3. Verify quote text is grounded in the chunk
            is_valid_quote, quality = self.verify_quote_in_chunk(quote, chunk.get("content", ""))
            if not is_valid_quote:
                report.rejected_evidence_count += 1
                report.rejection_reasons.append(f"Quote not grounded in chunk '{chunk_id}'")
                continue

            # 4. Deduplicate evidence per chunk + normalized quote
            norm_q = normalize_text_for_matching(quote)
            dedup_key = (chunk_id, norm_q)
            if dedup_key in seen_evidence_keys:
                continue
            seen_evidence_keys.add(dedup_key)

            # 5. Bind provenance from persisted chunk metadata
            meta = chunk.get("chunk_metadata") or {}
            norm_sec = chunk.get("section_name") or meta.get("normalized_section") or "Unknown"
            orig_sec = meta.get("original_section") or ev.get("original_section")

            valid_evidence.append(
                Evidence(
                    quote=quote,
                    page_number=chunk_page,
                    original_section=orig_sec,
                    normalized_section=norm_sec,
                    chunk_id=chunk_id,
                )
            )
            match_qualities.append(quality)
            matched_sections.add(norm_sec)
            report.valid_evidence_count += 1

        # Reject claim entirely if no evidence survived validation
        if not valid_evidence or (not raw_text and not clean_items):
            return ExtractedField(status="not_found", text=None, items=[], evidence=[], confidence=None), report

        # Numeric consistency validation for quantitative fields
        has_unverified_numbers = False
        if field_name in ("results", "evaluation_metrics"):
            claim_nums = _extract_numbers(" ".join([raw_text or ""] + clean_items))
            evidence_nums = _extract_numbers(" ".join(e.quote for e in valid_evidence))
            chunk_nums = _extract_numbers(
                " ".join(chunks_by_id[e.chunk_id].get("content", "") for e in valid_evidence)
            )
            allowed_nums = evidence_nums | chunk_nums
            if claim_nums and not claim_nums.issubset(allowed_nums):
                has_unverified_numbers = True
                report.rejection_reasons.append("Numerical value in summary not backed by verified evidence")

        # Determine final status & evidence-derived deterministic confidence
        expected_secs = EXPECTED_SECTIONS_BY_FIELD.get(field_name, set())
        section_aligned = bool(matched_sections & expected_secs)
        avg_quality = sum(match_qualities) / len(match_qualities)

        if raw_status == "uncertain" or report.rejected_evidence_count > 0 or has_unverified_numbers:
            final_status = "uncertain"
            base_conf = 0.45 * avg_quality
            if len(valid_evidence) >= 2:
                base_conf += 0.10
            if section_aligned:
                base_conf += 0.10
            confidence = round(min(0.70, max(0.25, base_conf)), 2)
        else:
            final_status = "found"
            base_conf = 0.72 * avg_quality
            if len(valid_evidence) >= 2:
                base_conf += 0.13
            if section_aligned:
                base_conf += 0.10
            confidence = round(min(0.95, max(0.55, base_conf)), 2)

        return (
            ExtractedField(
                status=final_status,
                text=raw_text or "; ".join(clean_items),
                items=clean_items,
                evidence=valid_evidence,
                confidence=confidence,
            ),
            report,
        )

    def validate_extraction_payload(
        self,
        raw_payload: Dict[str, Any],
        paper_id: str,
        chunks_by_id: Dict[str, Dict[str, Any]],
        provider_used: Optional[str] = None,
        model_used: Optional[str] = None,
        had_batch_failures: bool = False,
    ) -> PaperExtractionData:
        validated_fields: Dict[str, ExtractedField] = {}
        found_count = 0
        uncertain_count = 0

        for field_name in EXTRACTION_FIELD_NAMES:
            raw_field = raw_payload.get(field_name)
            if not isinstance(raw_field, dict):
                validated_fields[field_name] = ExtractedField(
                    status="not_found", text=None, items=[], evidence=[], confidence=None
                )
                continue

            field_obj, _ = self.validate_field(
                field_name=field_name,
                raw_field=raw_field,
                target_paper_id=paper_id,
                chunks_by_id=chunks_by_id,
            )
            validated_fields[field_name] = field_obj
            if field_obj.status == "found":
                found_count += 1
            elif field_obj.status == "uncertain":
                uncertain_count += 1

        if had_batch_failures or found_count == 0 or (found_count < 3 and uncertain_count > 0):
            overall_status = "PARTIAL"
        else:
            overall_status = "COMPLETED"

        return PaperExtractionData(
            paper_id=paper_id,
            extraction_version="1.0",
            extraction_status=overall_status,
            provider_used=provider_used,
            model_used=model_used,
            **validated_fields,
        )


evidence_validator = EvidenceValidator()

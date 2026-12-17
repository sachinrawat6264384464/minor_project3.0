import re
from typing import Any, Dict, List, Set

from app.rag.evidence_validator import _extract_numbers, normalize_text_for_matching

_SOURCE_TAG_RE = re.compile(
    r"[\[\(]Source\s+(\d+)(?:[^\]\)]*?Page\s+(\d+))?[^\]\)]*[\]\)]",
    re.IGNORECASE,
)

_NON_FACTUAL_DISCLOSURE_RE = re.compile(
    r"(?i)(?:not\s+explicitly\s+mentioned|no\s+specific|no\s+contradictory|no\s+information|"
    r"nahi\s+di\s+gayi|nahi\s+hai|nahin\s+hai|direct\s+comparison\s+nahi|does\s+not\s+explicitly)",
)

_GENERIC_WORDS: Set[str] = {
    "paper", "papers", "study", "studies", "research", "researchers", "authors",
    "method", "methods", "methodology", "approach", "approaches", "model", "models",
    "system", "systems", "result", "results", "finding", "findings", "section", "sections",
    "however", "moreover", "furthermore", "therefore", "although", "because",
    "between", "across", "using", "based", "shows", "showed", "reported", "reports",
    "compared", "comparison", "evidence", "workspace", "uploaded", "documents",
    "direct", "answer", "summary", "conclusion", "limitations", "limitation",
    "source", "page", "pages", "paragraph", "supported", "directly", "interpretation",
    "count", "total", "information", "related", "future", "directions", "development",
    # Common Hinglish / Roman Hindi words so cross-lingual paraphrases aren't penalized
    "kya", "hai", "hain", "nahi", "nhi", "diya", "gaya", "gayi", "gaye", "lekin",
    "sakte", "sakta", "sakti", "hum", "aap", "iska", "iske", "iski", "uske", "uski",
    "kuchh", "kuch", "baare", "bare", "jankari", "jaise", "chahiye", "hota", "hoti",
    "hote", "liye", "karne", "karte", "karta", "kiya", "rahi", "rahe", "mein",
    "milega", "bataya", "batao", "samjhao", "kitne", "kitna", "kitni", "kaun",
    "konsa", "konse", "wale", "wala", "wali", "yaha", "waha", "abhi", "isliye",
    "kyunki", "agar", "phir", "pehle", "baad", "isme", "esme", "bhi", "bta",
}

_HINGLISH_DETECT_RE = re.compile(
    r"\b(?:hai|hain|nahi|diya|gaya|lekin|sakte|hum|iske|kuchh|baare|jankari|jaise|chahiye|kitne|mein|aur)\b",
    re.IGNORECASE,
)


class AnswerVerifier:
    """
    Layer 7: Post-Generation Answer & Citation Verification Pipeline.
    Detects fabricated [Source N] references, mismatched page citations,
    unsupported numeric figures, and ungrounded factual claims before returning responses.
    """

    def extract_claims(self, answer: str) -> List[str]:
        if not answer:
            return []

        claims: List[str] = []
        for raw_line in answer.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            # Skip markdown headings, rules, and previous verification notices
            if line.startswith("#") or line.startswith("---") or line.startswith("> **Verification"):
                continue

            # Strip list bullet markers and bold wrappers
            clean_line = re.sub(r"^(?:[-*]|\d+[.)])\s+", "", line).strip()
            clean_line = clean_line.replace("**", "")
            if len(clean_line) < 20:
                continue

            # Split line into sentences
            parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\[])", clean_line) if p.strip()]
            for p in parts:
                if len(p) >= 20:
                    claims.append(p)

        return claims[:25]

    def verify_citations_in_text(
        self,
        answer: str,
        selected_chunks: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        max_idx = len(selected_chunks)
        fabricated_sources: List[int] = []
        page_mismatches: List[Dict[str, Any]] = []
        valid_refs: List[int] = []

        for match in _SOURCE_TAG_RE.finditer(answer or ""):
            src_num = int(match.group(1))
            cited_page = int(match.group(2)) if match.group(2) else None
            if src_num < 1 or src_num > max_idx:
                if src_num not in fabricated_sources:
                    fabricated_sources.append(src_num)
                continue

            if src_num not in valid_refs:
                valid_refs.append(src_num)

            actual_page = int(selected_chunks[src_num - 1].get("page_number") or 1)
            if cited_page is not None and cited_page != actual_page:
                page_mismatches.append({
                    "source_number": src_num,
                    "cited_page": cited_page,
                    "actual_page": actual_page,
                })

        return {
            "valid_source_refs": valid_refs,
            "fabricated_sources": fabricated_sources,
            "page_mismatches": page_mismatches,
        }

    def verify_claim(
        self,
        claim: str,
        selected_chunks: List[Dict[str, Any]],
        extra_context_text: str = "",
    ) -> Dict[str, Any]:
        # Strip inline citation tags before checking numbers and textual overlap
        claim_without_tags = _SOURCE_TAG_RE.sub("", claim).strip()
        cited_nums_in_claim = [int(m.group(1)) for m in _SOURCE_TAG_RE.finditer(claim)]

        # Check explicit fabricated citation inside this claim
        invalid_refs = [n for n in cited_nums_in_claim if n < 1 or n > len(selected_chunks)]
        if invalid_refs:
            return {
                "claim": claim,
                "supported": False,
                "reason": "fabricated_citation_reference",
                "invalid_sources": invalid_refs,
            }

        if cited_nums_in_claim:
            target_chunks = [selected_chunks[n - 1] for n in cited_nums_in_claim]
        else:
            target_chunks = selected_chunks

        combined_evidence = " ".join(
            f"{c.get('content', '')} {c.get('parent_section_content', '')} {c.get('neighbor_context', '')}"
            for c in target_chunks
        )
        if extra_context_text:
            combined_evidence = f"{combined_evidence} {extra_context_text}"
        norm_evidence = normalize_text_for_matching(combined_evidence)

        # 1. Numeric verification: any figures cited in the claim must appear in target chunks or verified catalog
        word_to_digit = {
            "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
            "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
        }
        claim_numbers = _extract_numbers(claim_without_tags)
        evidence_numbers = _extract_numbers(combined_evidence)
        ev_lower = combined_evidence.lower()
        for word_num, dig in word_to_digit.items():
            if re.search(rf"\b{word_num}\b", ev_lower):
                evidence_numbers.add(dig)
        # Allow section/table/figure labels when checking all selected chunks collectively
        if target_chunks is not selected_chunks:
            all_chunks_text = " ".join(
                f"{c.get('content', '')} {c.get('parent_section_content', '')}" for c in selected_chunks
            )
            all_nums = _extract_numbers(all_chunks_text)
            for m_tab in re.finditer(r"\b(?:table|figure|fig\.?|section)\s+(\d+(?:\.\d+)?)\b", claim_without_tags, re.IGNORECASE):
                if m_tab.group(1) in all_nums:
                    evidence_numbers.add(m_tab.group(1))
        significant_claim_nums = {
            num for num in claim_numbers
            if "." in num or len(num) >= 2 or num not in {"1", "2", "3"}
        }
        missing_numbers = sorted(significant_claim_nums - evidence_numbers)
        if missing_numbers:
            return {
                "claim": claim,
                "supported": False,
                "reason": "unsupported_numeric_claim",
                "missing_numbers": missing_numbers,
            }

        # 2. Content word grounding check (cross-lingual safe for Hindi/Hinglish answers over English PDFs)
        is_cross_lingual = bool(re.search(r"[^\x00-\x7F]", claim_without_tags)) or len(
            _HINGLISH_DETECT_RE.findall(claim_without_tags)
        ) >= 1

        claim_words = [
            w for w in re.findall(r"[a-z0-9]{4,}", normalize_text_for_matching(claim_without_tags))
            if w not in _GENERIC_WORDS
        ]
        if not claim_words:
            return {"claim": claim, "supported": True, "reason": "structural_statement"}

        ev_words = set(re.findall(r"[a-z0-9]{4,}", norm_evidence))
        matched = [w for w in set(claim_words) if w in ev_words]
        overlap_ratio = len(matched) / float(len(set(claim_words)))

        if is_cross_lingual:
            if len(matched) >= 1 or cited_nums_in_claim:
                return {"claim": claim, "supported": True, "reason": "cross_lingual_grounded"}
        elif len(matched) >= 2 or overlap_ratio >= 0.30:
            return {"claim": claim, "supported": True, "reason": "grounded_in_evidence"}

        return {
            "claim": claim,
            "supported": False,
            "reason": "insufficient_textual_support",
            "overlap_ratio": round(overlap_ratio, 3),
        }

    def verify_answer(
        self,
        answer: str,
        query: str,
        selected_chunks: List[Dict[str, Any]],
        insufficient_evidence: bool = False,
        extra_context_text: str = "",
    ) -> Dict[str, Any]:
        if insufficient_evidence or not selected_chunks:
            return {
                "passed": True,
                "faithfulness_score": 1.0,
                "total_claims": 0,
                "supported_claims": 0,
                "unsupported_claims": [],
                "fabricated_sources": [],
                "page_mismatches": [],
                "needs_retry": False,
            }

        cit_check = self.verify_citations_in_text(answer, selected_chunks)
        q_norm = normalize_text_for_matching(query)
        claims = [
            c for c in self.extract_claims(answer)
            if normalize_text_for_matching(c) != q_norm and not _NON_FACTUAL_DISCLOSURE_RE.search(c)
        ]

        supported_count = 0
        unsupported_claims: List[Dict[str, Any]] = []
        for cl in claims:
            res = self.verify_claim(cl, selected_chunks, extra_context_text=extra_context_text)
            if res["supported"]:
                supported_count += 1
            else:
                unsupported_claims.append(res)

        total = len(claims)
        base_ratio = (supported_count / float(total)) if total > 0 else 1.0
        penalty = (
            0.15 * len(cit_check["fabricated_sources"])
            + 0.10 * len(cit_check["page_mismatches"])
        )
        faithfulness = max(0.0, min(1.0, round(base_ratio - penalty, 3)))

        has_critical_issue = bool(
            cit_check["fabricated_sources"]
            or cit_check["page_mismatches"]
            or len(unsupported_claims) > max(1, total // 2)
        )
        passed = (
            len(cit_check["fabricated_sources"]) == 0
            and len(cit_check["page_mismatches"]) == 0
            and len(unsupported_claims) == 0
        )

        return {
            "passed": passed,
            "faithfulness_score": faithfulness,
            "total_claims": total,
            "supported_claims": supported_count,
            "unsupported_claims": unsupported_claims,
            "fabricated_sources": cit_check["fabricated_sources"],
            "page_mismatches": cit_check["page_mismatches"],
            "needs_retry": has_critical_issue,
        }

    def sanitize_answer(
        self,
        answer: str,
        verification_report: Dict[str, Any],
        selected_chunks: List[Dict[str, Any]],
    ) -> str:
        text = answer or ""
        max_idx = len(selected_chunks)

        # Repair page mismatches and strip fabricated out-of-range [Source N] references
        def _replace_tag(match: re.Match) -> str:
            src_num = int(match.group(1))
            if src_num < 1 or src_num > max_idx:
                return "[Unverified Reference Removed]"
            full_tag = match.group(0)
            cited_page = match.group(2)
            actual_page = int(selected_chunks[src_num - 1].get("page_number") or 1)
            if cited_page is not None and int(cited_page) != actual_page:
                return re.sub(
                    rf"(Page\s+){cited_page}\b",
                    rf"\g<1>{actual_page}",
                    full_tag,
                    count=1,
                    flags=re.IGNORECASE,
                )
            return full_tag

        text = _SOURCE_TAG_RE.sub(_replace_tag, text)

        if not verification_report.get("passed", True):
            unsupported_list = verification_report.get("unsupported_claims") or []
            has_numeric_issue = any(u.get("reason") == "unsupported_numeric_claim" for u in unsupported_list)
            fab_n = len(verification_report.get("fabricated_sources") or [])
            if has_numeric_issue or fab_n > 0:
                if "**Verification Note:**" not in text:
                    text = (
                        text.rstrip()
                        + "\n\n> **Verification Note:** Some claims or citations could not be strictly matched to a numeric value or valid source index and should be reviewed alongside the source cards."
                    )

        return text


answer_verifier = AnswerVerifier()

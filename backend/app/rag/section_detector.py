import re
from collections import Counter
from typing import List, Dict, Any, Tuple, Optional
import fitz  # PyMuPDF

# Canonical section names ordered by specificity for deterministic heading matching
SECTION_ALIAS_PATTERNS: List[Tuple[str, List[str]]] = [
    ("Conclusion & Future Work", [
        r"\bconclusions?\s*(?:&|and|/)\s*future\s+(?:work|directions?|research|scope)\b",
    ]),
    ("Future Work", [
        r"\bfuture\s+(?:work|directions?|research|scope|perspectives?)\b",
        r"\bopen\s+(?:challenges|questions|problems|issues)\b",
    ]),
    ("Limitations", [
        r"\blimitations?\b",
        r"\bthreats\s+to\s+validity\b",
        r"\blimitations?\s+(?:and|&)\s+future\b",
    ]),
    ("Problem Statement", [
        r"\bproblem\s+(?:statement|formulation|definition)\b",
        r"\bresearch\s+(?:problem|questions?|objectives?)\b",
    ]),
    ("Related Work", [
        r"\brelated\s+(?:work|studies|literature|research)\b",
        r"\bliterature\s+(?:review|survey)\b",
        r"\bprior\s+(?:work|art)\b",
    ]),
    ("Experimental Setup", [
        r"\bexperimental\s+(?:setup|settings?|design|configuration|details|environment)\b",
        r"\bimplementation\s+(?:details|setup)\b",
        r"\btraining\s+(?:details|setup|procedure)\b",
    ]),
    ("Dataset", [
        r"\bdatasets?\b",
        r"\bdata\s+(?:collection|description|preparation|preprocessing|sources?)\b",
        r"\bbenchmark\s+(?:datasets?|corpora|corpus)\b",
    ]),
    ("Methodology", [
        r"\bmaterials?\s*(?:&|and)\s*methods?\b",
        r"\bproposed\s+(?:method(?:ology)?|approach|framework|model|architecture|system|pipeline)\b",
        r"\bresearch\s+(?:design|methodology|methods?)\b",
        r"\bmethodolog(?:y|ies)\b",
        r"\bmethods?\b",
        r"\bsystem\s+(?:architecture|overview|design)\b",
        r"\b(?:indexing|retrieval|training|inference)\s+(?:pipeline|strategy|architecture|framework|module)\b",
        r"\bhybrid\s+retrieval\b",
        r"\bquery\s+(?:parsing|routing)\b",
        r"\bgraph\s+(?:structure|construction|architecture)\b",
        r"\bframework\b",
        r"\barchitecture\b",
        r"\bapproach\b",
        r"\bpipeline\b",
        r"\bmodel\s+(?:architecture|overview|design)\b",
    ]),
    ("Results", [
        r"\bexperimental\s+(?:results?|evaluation|findings)\b",
        r"\bempirical\s+(?:results?|evaluation)\b",
        r"\bresults?\s*(?:&|and)\s*discussion\b",
        r"\bresults?\b",
        r"\bevaluation\b",
        r"\bexperiments?\b",
        r"\bfindings\b",
    ]),
    ("Discussion", [
        r"\bdiscussion\b",
        r"\binterpretations?\b",
    ]),
    ("Conclusion", [
        r"\bconclusions?\b",
        r"\bconcluding\s+remarks\b",
        r"\bsummary\b",
    ]),
    ("Abstract", [
        r"\babstract\b",
    ]),
    ("Introduction", [
        r"\bintroduction\b",
    ]),
    ("Background", [
        r"\bbackground\b",
        r"\bpreliminaries\b",
    ]),
    ("References", [
        r"(?<!-)\breferences?\b",
        r"\bbibliography\b",
        r"\bworks\s+cited\b",
    ]),
]

# Matches standalone split section numbers placed on their own line in ACL/NeurIPS/arXiv LaTeX PDFs
STANDALONE_SECTION_NUM_RE = re.compile(
    r"^\s*(?:(\d+(?:\.\d+)*)|([IVXLCDM]{1,6})|([A-Z](?:\.\d+)*))\.?\s*$"
)

# Matches numbered / Roman / lettered section prefixes:
# e.g., "1. INTRODUCTION", "2.1 Proposed Method", "III. EXPERIMENTAL RESULTS", "A. Setup", "B.8 Prompts"
NUMBERED_HEADING_RE = re.compile(
    r"^\s*(?:section\s+)?(?:(\d+(?:\.\d+)*)|([IVXLCDM]{1,6})|([A-Z](?:\.\d+)*))(?:\.|\)|:|\s-\s|\s+)\s*([A-Za-z].+)$"
)


class SectionDetector:
    """
    Deterministic document-structure section detector using PyMuPDF page.get_text("dict")
    (font sizes, bold flags, span geometry, block layout, and numbering patterns).
    """

    def normalize_heading(self, heading_text: str) -> str:
        """
        Strip numbering prefixes and map heading aliases into canonical section names.
        Returns "Unknown" if classification is ambiguous (never forces weak guesses).
        """
        cleaned = re.sub(r"\s+", " ", (heading_text or "").strip())
        if not cleaned:
            return "Unknown"

        # Strip section prefix if present for alias matching
        match = NUMBERED_HEADING_RE.match(cleaned)
        core = match.group(4).strip() if match else cleaned
        core_lower = re.sub(r"[:\.\-\s]+$", "", core.lower())

        for canonical, patterns in SECTION_ALIAS_PATTERNS:
            for pat in patterns:
                if re.search(pat, core_lower):
                    return canonical

        return "Unknown"

    def _estimate_body_font_size(self, all_lines: List[Dict[str, Any]]) -> float:
        """Estimate typical body text font size weighted by character count."""
        size_weights: Counter = Counter()
        for line in all_lines:
            text_len = len(line["text"])
            if text_len >= 25:  # Body lines are typically longer prose spans
                rounded = round(line["font_size"] * 2.0) / 2.0
                size_weights[rounded] += text_len

        if not size_weights:
            for line in all_lines:
                rounded = round(line["font_size"] * 2.0) / 2.0
                size_weights[rounded] += max(1, len(line["text"]))

        if not size_weights:
            return 10.0

        return float(size_weights.most_common(1)[0][0])

    def _is_bibliography_entry(self, text: str) -> bool:
        """Detect formatted bibliography lines (e.g. '48. Author, J., Title..., 2014.' or '2024) provides...')."""
        lower = text.lower()
        if re.match(r"^(?:19|20)\d{2}(?:\)\s+|\)?\s*[.,])", text):
            return True
        if "et al." in lower or "arxiv:" in lower or "preprint" in lower:
            return True
        if text.count(",") >= 2 and re.search(r"\b[A-Z]\.\s*", text):
            return True
        if re.search(r",\s*(?:19|20)\d{2}\b", text) and len(text.split()) >= 5:
            return True
        return False

    def _is_heading_candidate(
        self,
        line_info: Dict[str, Any],
        body_font_size: float,
        page_height: float,
        in_references: bool = False,
    ) -> Tuple[bool, str]:
        """
        Determine whether a layout line is a reliable academic section heading.
        Returns (is_heading, normalized_section).
        """
        # Ignore vertical/rotated margin text (e.g., rotated arXiv watermarks)
        if not line_info.get("is_horizontal", True):
            return False, "Unknown"

        text = line_info["text"].strip()
        if not text or len(text) < 3 or len(text) > 95:
            return False, "Unknown"

        if text.lower().startswith("arxiv:"):
            return False, "Unknown"

        words = text.split()
        if len(words) > 12:
            return False, "Unknown"

        # Ignore page numbers and standalone numeric strings
        if re.fullmatch(r"[\d\W]+", text):
            return False, "Unknown"

        # Footnotes / captions strictly smaller than body text are not section headings
        if line_info["font_size"] < (body_font_size - 0.5):
            return False, "Unknown"

        # Ignore likely running page headers/footers in top/bottom 4% unless bold+numbered
        y0 = line_info["bbox"][1]
        y1 = line_info["bbox"][3]
        is_edge = page_height > 0 and (y0 < page_height * 0.04 or y1 > page_height * 0.96)

        has_numbering = bool(NUMBERED_HEADING_RE.match(text))
        is_larger_font = line_info["font_size"] >= (body_font_size + 0.7)
        is_bold = line_info["is_bold"]
        is_all_caps = text.isupper() and sum(c.isalpha() for c in text) >= 4
        has_typography_signal = is_larger_font or is_bold or is_all_caps

        if self._is_bibliography_entry(text) and not is_larger_font and not is_bold:
            return False, "Unknown"

        # Once inside References, numbered citation items at body size never re-open paper sections
        if in_references and not is_larger_font and not is_bold:
            return False, "Unknown"

        # Ignore wrap-broken sentence fragments (ending with hyphen or comma, or containing unmatched ')')
        if text.endswith("-") or text.endswith(","):
            return False, "Unknown"
        if ")" in text and "(" not in text:
            return False, "Unknown"
        if text.endswith(".") and not has_numbering and len(words) > 4:
            return False, "Unknown"
        # Bold inline paragraph run-in titles like "Retrieval-Augmented Generation. RAG grounds..." contain a period mid-line
        if "." in text and not has_numbering and not re.match(r"^[A-Z]\.\d+", text):
            return False, "Unknown"

        normalized = self.normalize_heading(text)

        if in_references and normalized in ("Methodology", "Results", "Dataset", "Experimental Setup", "Introduction", "Abstract"):
            return False, "Unknown"

        if is_edge and not (has_numbering and (is_larger_font or is_bold)):
            return False, "Unknown"

        # Require structural/typographic prominence OR strong standalone heading format
        if normalized != "Unknown":
            exact_standalone = (
                len(words) <= 4
                and not text.endswith(".")
                and text[0].isupper()
                and line_info["font_size"] >= (body_font_size - 0.2)
            )
            numbered_heading_ok = has_numbering and (len(words) <= 7 or has_typography_signal)
            if has_typography_signal or numbered_heading_ok or exact_standalone:
                return True, normalized

        # Exact standalone "4.3 Generation" heading (short, numbered/bold)
        num_m = NUMBERED_HEADING_RE.match(text)
        heading_core = (num_m.group(4).strip() if num_m else text).lower()
        if normalized == "Unknown" and has_numbering and re.search(r"^(?:generation|answer\s+generation)$", heading_core):
            normalized = "Methodology"

        # Strong numbered/prominent heading that doesn't match taxonomy -> keep as "Unknown" heading
        if (has_numbering and (is_larger_font or is_bold or is_all_caps)) or (
            line_info["font_size"] >= body_font_size + 1.5 and len(words) <= 7
        ):
            # If this is a numbered main-body framework/system chapter (e.g. "4 VersionRAG") sitting
            # directly after Problem Statement/Related Work/Introduction and before Results/References,
            # classify it as Methodology so system-named papers don't hide their core method under "Unknown".
            num_prefix = (match.group(1) if (match := NUMBERED_HEADING_RE.match(text)) else None) or ""
            if (
                not in_references
                and num_prefix
                and num_prefix.split(".")[0].isdigit()
                and 2 <= int(num_prefix.split(".")[0]) <= 5
                and len(words) <= 6
                and re.match(r"^\d+(?:\.\d+)*\s+[A-Z]", text)
                and "problem" not in text.lower()
                and "data structure" not in text.lower()
            ):
                return True, "Methodology"
            # Preserve the heading event as "Unknown" rather than forcing a weak guess
            return True, "Unknown"

        return False, "Unknown"

    def _merge_split_heading_lines(self, page_lines: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Merge LaTeX/arXiv two-span headings where PyMuPDF splits the section number
        ('4', '4.1', '3.2', 'A', 'B.8') onto its own line right before the heading title.
        """
        merged: List[Dict[str, Any]] = []
        i = 0
        n = len(page_lines)
        while i < n:
            cur = page_lines[i]
            cur_txt = cur["text"].strip()
            if (
                i + 1 < n
                and cur.get("is_horizontal", True)
                and STANDALONE_SECTION_NUM_RE.match(cur_txt)
            ):
                nxt = page_lines[i + 1]
                nxt_txt = nxt["text"].strip()
                same_font_band = abs(float(cur["font_size"]) - float(nxt["font_size"])) <= 1.2
                nxt_looks_like_title = (
                    nxt.get("is_horizontal", True)
                    and (nxt.get("is_bold") or cur.get("is_bold"))
                    and 1 <= len(nxt_txt.split()) <= 10
                    and bool(re.match(r"^[A-Za-z]", nxt_txt))
                    and not nxt_txt.endswith(".")
                )
                if same_font_band and nxt_looks_like_title:
                    cb = cur.get("bbox") or (0.0, 0.0, 0.0, 0.0)
                    nb = nxt.get("bbox") or (0.0, 0.0, 0.0, 0.0)
                    merged.append({
                        "text": f"{cur_txt} {nxt_txt}",
                        "font_size": max(float(cur["font_size"]), float(nxt["font_size"])),
                        "is_bold": bool(cur.get("is_bold") or nxt.get("is_bold")),
                        "bbox": (
                            min(float(cb[0]), float(nb[0])),
                            min(float(cb[1]), float(nb[1])),
                            max(float(cb[2]), float(nb[2])),
                            max(float(cb[3]), float(nb[3])),
                        ),
                        "is_horizontal": True,
                    })
                    i += 2
                    continue
            merged.append(cur)
            i += 1
        return merged

    def parse_pdf(self, pdf_bytes: bytes) -> Dict[str, Any]:
        """
        Parse PDF bytes using PyMuPDF dict extraction.
        Returns:
          - pages: list of {page_number, text, segments: [{text, original_section, normalized_section}]}
          - sections_map: dict of normalized_section -> combined text
          - detected_headings: list of {page_number, original_heading, normalized_section}
        """
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        try:
            raw_pages_lines: List[Tuple[int, float, List[Dict[str, Any]]]] = []
            all_lines_for_stats: List[Dict[str, Any]] = []

            for page_idx in range(len(doc)):
                page = doc[page_idx]
                page_dict = page.get_text("dict")
                page_height = float(page_dict.get("height") or page.rect.height or 792.0)
                page_lines: List[Dict[str, Any]] = []

                for block in page_dict.get("blocks", []):
                    if block.get("type", 0) != 0:
                        continue  # Skip non-text image blocks safely
                    for line in block.get("lines", []):
                        spans = line.get("spans", [])
                        if not spans:
                            continue

                        line_parts: List[str] = []
                        max_size = 0.0
                        bold_chars = 0
                        total_chars = 0

                        for sp in spans:
                            sp_text = sp.get("text", "")
                            if not sp_text:
                                continue
                            line_parts.append(sp_text)
                            sp_len = len(sp_text.strip())
                            sp_size = float(sp.get("size") or 10.0)
                            if sp_len > 0 and sp_size > max_size:
                                max_size = sp_size
                            flags = int(sp.get("flags") or 0)
                            font_name = str(sp.get("font") or "").lower()
                            sp_bold = (
                                bool(flags & 16)
                                or ("bold" in font_name)
                                or ("black" in font_name)
                                or ("heavy" in font_name)
                                or ("medi" in font_name)
                                or ("demi" in font_name)
                                or ("semi" in font_name)
                            )
                            if sp_bold:
                                bold_chars += sp_len
                            total_chars += sp_len

                        full_line = re.sub(r"\s+", " ", "".join(line_parts)).strip()
                        if not full_line:
                            continue

                        dir_vec = line.get("dir", (1.0, 0.0))
                        is_horizontal = abs(float(dir_vec[0])) >= 0.8 if dir_vec else True
                        line_record = {
                            "text": full_line,
                            "font_size": max_size or 10.0,
                            "is_bold": (bold_chars / max(1, total_chars)) >= 0.5,
                            "bbox": line.get("bbox", (0.0, 0.0, 0.0, 0.0)),
                            "is_horizontal": is_horizontal,
                        }
                        page_lines.append(line_record)
                        if is_horizontal:
                            all_lines_for_stats.append(line_record)

                raw_pages_lines.append((page_idx + 1, page_height, self._merge_split_heading_lines(page_lines)))

            body_font_size = self._estimate_body_font_size(all_lines_for_stats)

            # Second pass: state-machine tracking sections across pages
            current_original_heading: Optional[str] = None
            current_normalized_section: str = "Unknown"

            pages_data: List[Dict[str, Any]] = []
            sections_map: Dict[str, List[str]] = {}
            section_page_bounds: Dict[str, Dict[str, Any]] = {}
            detected_headings: List[Dict[str, Any]] = []

            for page_num, page_height, page_lines in raw_pages_lines:
                page_text_lines: List[str] = []
                page_segments: List[Dict[str, Any]] = []
                active_seg_lines: List[str] = []
                active_seg_bboxes: List[Tuple[float, float, float, float]] = []
                seg_orig = current_original_heading
                seg_norm = current_normalized_section

                def flush_segment():
                    if active_seg_lines:
                        bbox_union = None
                        if active_seg_bboxes:
                            bbox_union = [
                                round(min(b[0] for b in active_seg_bboxes), 2),
                                round(min(b[1] for b in active_seg_bboxes), 2),
                                round(max(b[2] for b in active_seg_bboxes), 2),
                                round(max(b[3] for b in active_seg_bboxes), 2),
                            ]
                        page_segments.append({
                            "text": "\n".join(active_seg_lines),
                            "original_section": seg_orig,
                            "normalized_section": seg_norm,
                            "bbox": bbox_union,
                        })
                        active_seg_lines.clear()
                        active_seg_bboxes.clear()

                for line_info in page_lines:
                    txt = line_info["text"]
                    page_text_lines.append(txt)

                    is_heading, norm_sec = self._is_heading_candidate(
                        line_info=line_info,
                        body_font_size=body_font_size,
                        page_height=page_height,
                        in_references=(current_normalized_section == "References"),
                    )

                    if is_heading:
                        # Handle repeated identical running headings gracefully without splitting needlessly
                        is_repeat = (
                            current_original_heading is not None
                            and txt.lower() == current_original_heading.lower()
                            and current_normalized_section == norm_sec
                        )
                        if not is_repeat:
                            flush_segment()
                            current_original_heading = txt
                            current_normalized_section = norm_sec
                            seg_orig = current_original_heading
                            seg_norm = current_normalized_section
                            detected_headings.append({
                                "page_number": page_num,
                                "original_heading": txt,
                                "normalized_section": norm_sec,
                            })

                    active_seg_lines.append(txt)
                    line_bbox = line_info.get("bbox")
                    if line_bbox and len(line_bbox) == 4:
                        active_seg_bboxes.append(tuple(float(v) for v in line_bbox))

                    sec_key = current_normalized_section or "Unknown"
                    if sec_key not in sections_map:
                        sections_map[sec_key] = []
                        section_page_bounds[sec_key] = {
                            "start_page": page_num,
                            "end_page": page_num,
                            "original_heading": current_original_heading,
                        }
                    else:
                        section_page_bounds[sec_key]["end_page"] = page_num
                    sections_map[sec_key].append(txt)

                flush_segment()
                pages_data.append({
                    "page_number": page_num,
                    "text": "\n".join(page_text_lines).strip(),
                    "segments": page_segments,
                })

            merged_sections = {k: "\n".join(v) for k, v in sections_map.items() if v}
            return {
                "pages": pages_data,
                "sections_map": merged_sections,
                "section_bounds": section_page_bounds,
                "detected_headings": detected_headings,
                "body_font_size": body_font_size,
            }
        finally:
            doc.close()


section_detector = SectionDetector()

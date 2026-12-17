import base64
import os
import re
from typing import Any, Dict, List, Optional, Tuple
import pymupdf
import httpx

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.paper import Paper, PaperFigure
from app.services.storage_service import storage_service

FIGURE_CAPTION_RE = re.compile(
    r"^\s*(Figure|Fig\.?)\s+(\d+(?:\.\d+)?[a-zA-Z]?)\s*[:.\-\u2013\u2014]\s*(.+)$",
    re.IGNORECASE,
)
ARXIV_ID_RE = re.compile(r"\b(\d{4}\.\d{4,5}(?:v\d+)?)\b", re.IGNORECASE)


def bbox_to_location_label(
    bbox: Optional[Any],
    page_w: float = 612.0,
    page_h: float = 792.0,
) -> Optional[str]:
    """Convert normalized/PDF coordinates [x0, y0, x1, y1] into a readable page region label."""
    if not bbox or not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
        return None
    try:
        x0, y0, x1, y1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    except (TypeError, ValueError):
        return None

    pw = max(1.0, float(page_w or 612.0))
    ph = max(1.0, float(page_h or 792.0))
    xc = ((x0 + x1) / 2.0) / pw
    yc = ((y0 + y1) / 2.0) / ph
    width_ratio = abs(x1 - x0) / pw

    if yc < 0.34:
        v_label = "Top"
    elif yc <= 0.67:
        v_label = "Middle"
    else:
        v_label = "Bottom"

    if width_ratio >= 0.62:
        h_label = "Full-Width"
    elif xc < 0.42:
        h_label = "Left"
    elif xc > 0.58:
        h_label = "Right"
    else:
        h_label = "Center"

    return f"{v_label} • {h_label}"


class PDFFigureExtractor:
    """
    Extracts actual figures, charts, plots, architectures, and diagrams directly from
    indexed PDF files as crisp base64-encoded PNG clips paired with Paper Title,
    Page Number, Section/Subsection, Page Location, Figure Label, and verbatim Caption.
    """

    @staticmethod
    def _extract_arxiv_id(paper: Paper) -> Optional[str]:
        for candidate in (
            paper.pdf_url,
            paper.landing_page_url,
            paper.source_url,
            paper.local_file_path,
            paper.title,
            paper.doi,
        ):
            if not candidate:
                continue
            m = ARXIV_ID_RE.search(str(candidate))
            if m:
                return m.group(1).lower()
        return None

    def _load_paper_pdf_bytes(self, paper: Paper) -> Optional[bytes]:
        if paper.local_file_path:
            raw = storage_service.read_file(paper.local_file_path)
            if raw:
                return raw

            # Safe basename lookup inside configured UPLOAD_DIR or bundled docs/ if environments changed
            base = os.path.basename(paper.local_file_path)
            if base:
                alt_path = os.path.join(settings.UPLOAD_DIR, base)
                raw_alt = storage_service.read_file(alt_path)
                if raw_alt:
                    return raw_alt

                repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
                docs_path = os.path.join(repo_root, "docs", base)
                if os.path.isfile(docs_path):
                    try:
                        with open(docs_path, "rb") as f:
                            return f.read()
                    except Exception:
                        pass

        # Optional open-access PDF download fallback when ephemeral local disk was wiped
        candidate_urls: List[str] = []
        pdf_url = (paper.pdf_url or "").strip()
        if pdf_url.startswith("http://") or pdf_url.startswith("https://"):
            candidate_urls.append(pdf_url)

        arxiv_id = self._extract_arxiv_id(paper)
        if arxiv_id:
            repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
            local_arxiv = os.path.join(repo_root, "docs", f"{arxiv_id}.pdf")
            if os.path.isfile(local_arxiv):
                try:
                    with open(local_arxiv, "rb") as f:
                        return f.read()
                except Exception:
                    pass
            candidate_urls.append(f"https://arxiv.org/pdf/{arxiv_id}.pdf")

        for url in candidate_urls:
            try:
                with httpx.Client(timeout=15.0, follow_redirects=True) as client:
                    resp = client.get(url, headers={"User-Agent": "ResearchLens.ai/1.0"})
                    if resp.status_code == 200 and resp.content[:4] == b"%PDF":
                        return resp.content
            except Exception:
                continue
        return None

    @staticmethod
    def _rect_area(r: Tuple[float, float, float, float]) -> float:
        return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])

    @staticmethod
    def _horiz_overlap_ratio(
        a: Tuple[float, float, float, float],
        b: Tuple[float, float, float, float],
    ) -> float:
        inter = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
        min_w = max(1.0, min(a[2] - a[0], b[2] - b[0]))
        return inter / min_w

    def _collect_visual_boxes(self, page: pymupdf.Page) -> List[Tuple[float, float, float, float]]:
        page_w = float(page.rect.width or 595.0)
        page_h = float(page.rect.height or 842.0)
        boxes: List[Tuple[float, float, float, float]] = []

        # 1. Embedded raster images
        for img in page.get_images(full=True):
            xref = img[0]
            try:
                for rect in page.get_image_rects(xref):
                    r = (float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1))
                    if (r[2] - r[0]) >= 28 and (r[3] - r[1]) >= 24:
                        boxes.append(r)
            except Exception:
                continue

        # 2. Vector graphics / plots / boxes (ignore tiny hairline ticks or full-page borders)
        raw_draw_rects: List[Tuple[float, float, float, float]] = []
        for d in page.get_drawings():
            rect = d.get("rect")
            if not rect:
                continue
            r = (float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1))
            w = r[2] - r[0]
            h = r[3] - r[1]
            if w < 12 and h < 12:
                continue
            if w > page_w * 0.96 and h > page_h * 0.92:
                continue
            raw_draw_rects.append(r)

        # Cluster nearby drawing rectangles into cohesive diagram/chart bounding boxes
        clusters: List[Tuple[float, float, float, float]] = []
        for r in raw_draw_rects:
            merged_idx: Optional[int] = None
            for idx, c in enumerate(clusters):
                if (
                    r[0] <= c[2] + 24
                    and r[2] >= c[0] - 24
                    and r[1] <= c[3] + 24
                    and r[3] >= c[1] - 24
                ):
                    clusters[idx] = (
                        min(c[0], r[0]),
                        min(c[1], r[1]),
                        max(c[2], r[2]),
                        max(c[3], r[3]),
                    )
                    merged_idx = idx
                    break
            if merged_idx is None:
                clusters.append(r)

        for c in clusters:
            if (c[2] - c[0]) >= 45 and (c[3] - c[1]) >= 30:
                boxes.append(c)

        return boxes

    def _find_clip_for_caption(
        self,
        page: pymupdf.Page,
        cap_rect: Tuple[float, float, float, float],
        visual_boxes: List[Tuple[float, float, float, float]],
        other_caption_rects: List[Tuple[float, float, float, float]],
    ) -> pymupdf.Rect:
        page_w = float(page.rect.width or 595.0)
        page_h = float(page.rect.height or 842.0)
        cx0, cy0, cx1, cy1 = cap_rect
        is_full_width_cap = (cx1 - cx0) >= page_w * 0.52

        # Bound upward search so stacked figures on the same page don't bleed into the figure above
        upper_limit = 22.0
        for oc in other_caption_rects:
            if oc[3] < cy0 and self._horiz_overlap_ratio(cap_rect, oc) >= 0.35:
                upper_limit = max(upper_limit, oc[3] + 8.0)

        matched: List[Tuple[float, float, float, float]] = []
        for vb in visual_boxes:
            vx0, vy0, vx1, vy1 = vb
            h_ok = is_full_width_cap or self._horiz_overlap_ratio(cap_rect, vb) >= 0.25 or (
                vx0 <= cx1 + 25 and vx1 >= cx0 - 25
            )
            above_cap = vy1 <= cy0 + 10.0 and vy0 >= max(upper_limit - 8.0, cy0 - 470.0)
            if h_ok and above_cap:
                matched.append(vb)

        if matched:
            x0 = min(cx0, min(b[0] for b in matched))
            y0 = min(b[1] for b in matched)
            x1 = max(cx1, max(b[2] for b in matched))
            y1 = cy1
        else:
            # Fallback window above caption (also catches framed/text-only figures like prompt/pipeline boxes)
            text_boxes: List[Tuple[float, float, float, float]] = []
            for blk in page.get_text("blocks"):
                bx0, by0, bx1, by1 = float(blk[0]), float(blk[1]), float(blk[2]), float(blk[3])
                if (
                    by1 <= cy0 + 2
                    and by0 >= max(upper_limit, cy0 - 260.0)
                    and (is_full_width_cap or self._horiz_overlap_ratio(cap_rect, (bx0, by0, bx1, by1)) >= 0.35)
                ):
                    text_boxes.append((bx0, by0, bx1, by1))
            if text_boxes:
                x0 = min(cx0, min(b[0] for b in text_boxes))
                y0 = min(b[1] for b in text_boxes)
                x1 = max(cx1, max(b[2] for b in text_boxes))
                y1 = cy1
            else:
                x0 = cx0
                y0 = max(upper_limit, cy0 - 220.0)
                x1 = cx1
                y1 = cy1

        pad_x = 10.0
        pad_y = 8.0
        return pymupdf.Rect(
            max(8.0, x0 - pad_x),
            max(8.0, y0 - pad_y),
            min(page_w - 8.0, x1 + pad_x),
            min(page_h - 8.0, y1 + 6.0),
        )

    @staticmethod
    def _resolve_section_for_caption(
        page_num: int,
        cap_y0: float,
        section_segments_by_page: Optional[Dict[int, List[Dict[str, Any]]]] = None,
        section_by_page: Optional[Dict[int, str]] = None,
    ) -> Optional[str]:
        if section_segments_by_page:
            segs = section_segments_by_page.get(page_num) or []
            best_sec: Optional[str] = None
            for seg in segs:
                sec_name = seg.get("original_section") or seg.get("normalized_section")
                if not sec_name or sec_name == "Unknown":
                    continue
                sb = seg.get("bbox")
                if isinstance(sb, (list, tuple)) and len(sb) >= 4:
                    sy0, sy1 = float(sb[1]), float(sb[3])
                    if sy0 <= cap_y0 + 25.0:
                        best_sec = str(sec_name)
                elif best_sec is None:
                    best_sec = str(sec_name)
            if best_sec:
                return best_sec

            # Fall back to most recent prior page's trailing section
            for prev_p in range(page_num - 1, 0, -1):
                prev_segs = section_segments_by_page.get(prev_p) or []
                for seg in reversed(prev_segs):
                    sec_name = seg.get("original_section") or seg.get("normalized_section")
                    if sec_name and sec_name != "Unknown":
                        return str(sec_name)

        if section_by_page:
            if page_num in section_by_page:
                return section_by_page[page_num]
            for prev_p in range(page_num - 1, 0, -1):
                if prev_p in section_by_page:
                    return section_by_page[prev_p]
        return None

    def extract_figures_from_bytes(
        self,
        pdf_bytes: bytes,
        paper_id: str,
        paper_title: str,
        query: Optional[str] = None,
        max_figures: int = 8,
        render_images: bool = True,
        section_segments_by_page: Optional[Dict[int, List[Dict[str, Any]]]] = None,
        section_by_page: Optional[Dict[int, str]] = None,
    ) -> List[Dict[str, Any]]:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            q_lower = (query or "").lower()
            requested_nums = set(
                re.findall(r"\b(?:figure|fig\.?)\s*(\d+(?:\.\d+)?[a-z]?)\b", q_lower)
            )
            q_tokens = set(re.findall(r"[a-z0-9]{3,}", q_lower)) - {
                "graph", "graphs", "garaph", "figure", "figures", "fig", "chart", "charts",
                "diagram", "diagrams", "plot", "plots", "show", "dikhao", "batao", "paper",
                "papers", "isme", "esme", "koi", "hai", "kya",
            }

            extracted: List[Dict[str, Any]] = []
            seen_labels: set[str] = set()

            for page_idx in range(len(doc)):
                page = doc[page_idx]
                page_num = page_idx + 1
                blocks = page.get_text("blocks")

                captions: List[Tuple[str, str, str, Tuple[float, float, float, float]]] = []
                for blk in blocks:
                    if len(blk) < 5 or blk[6] != 0:
                        continue
                    txt = re.sub(r"\s+", " ", str(blk[4])).strip()
                    m = FIGURE_CAPTION_RE.match(txt)
                    if not m:
                        continue
                    fig_num = m.group(2)
                    label = f"Figure {fig_num}"
                    if label in seen_labels:
                        continue
                    seen_labels.add(label)
                    cap_rect = (float(blk[0]), float(blk[1]), float(blk[2]), float(blk[3]))
                    captions.append((fig_num, label, txt, cap_rect))

                if not captions:
                    continue

                visual_boxes = self._collect_visual_boxes(page)
                all_cap_rects = [c[3] for c in captions]

                for idx, (fig_num, label, caption_text, cap_rect) in enumerate(captions):
                    other_caps = [r for j, r in enumerate(all_cap_rects) if j != idx]
                    clip_rect = self._find_clip_for_caption(page, cap_rect, visual_boxes, other_caps)

                    relevance = 0.0
                    if requested_nums:
                        relevance += 10.0 if fig_num.lower() in requested_nums else 0.0
                    if q_tokens:
                        cap_tokens = set(re.findall(r"[a-z0-9]{3,}", caption_text.lower()))
                        relevance += float(len(q_tokens & cap_tokens))
                    if page_num <= 10:
                        relevance += 0.5  # Slightly favor main-body figures ahead of late appendix templates

                    img_data_url: Optional[str] = None
                    img_w = 0
                    img_h = 0
                    if render_images:
                        # Crisp ~2x zoom while keeping width <= 1000px for lightweight chat rendering
                        zoom = min(2.0, 1000.0 / max(1.0, clip_rect.width))
                        zoom = max(1.2, zoom)
                        pix = page.get_pixmap(
                            clip=clip_rect,
                            matrix=pymupdf.Matrix(zoom, zoom),
                            alpha=False,
                        )
                        img_w = int(pix.width)
                        img_h = int(pix.height)
                        png_bytes = pix.tobytes("png")
                        img_data_url = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")

                    try:
                        order_num = float(re.sub(r"[^0-9.]", "", fig_num) or 999)
                    except ValueError:
                        order_num = 999.0

                    clip_bbox = [
                        round(float(clip_rect.x0), 1),
                        round(float(clip_rect.y0), 1),
                        round(float(clip_rect.x1), 1),
                        round(float(clip_rect.y1), 1),
                    ]
                    loc_label = bbox_to_location_label(clip_bbox, page.rect.width, page.rect.height)
                    sec_name = self._resolve_section_for_caption(
                        page_num=page_num,
                        cap_y0=cap_rect[1],
                        section_segments_by_page=section_segments_by_page,
                        section_by_page=section_by_page,
                    )

                    extracted.append({
                        "paper_id": paper_id,
                        "paper_title": paper_title,
                        "page_number": page_num,
                        "figure_number": fig_num,
                        "figure_label": label,
                        "section_name": sec_name,
                        "location_label": loc_label,
                        "bbox": clip_bbox,
                        "caption": caption_text,
                        "image_data_url": img_data_url,
                        "width": img_w,
                        "height": img_h,
                        "_relevance": relevance,
                        "_order": order_num,
                    })

            if requested_nums:
                exact_matches = [f for f in extracted if f["figure_number"].lower() in requested_nums]
                if exact_matches:
                    extracted = exact_matches
            elif q_tokens:
                extracted.sort(key=lambda f: (-f["_relevance"], f["_order"], f["page_number"]))
            else:
                extracted.sort(key=lambda f: (f["_order"], f["page_number"]))

            cleaned: List[Dict[str, Any]] = []
            for item in extracted[:max_figures]:
                item.pop("_relevance", None)
                item.pop("_order", None)
                cleaned.append(item)
            return cleaned
        finally:
            doc.close()

    def _build_section_lookup_from_db(self, db: Session, paper_id: str) -> Dict[int, str]:
        from app.models.chunk import DocumentChunk
        from app.models.paper import PaperSection

        by_page: Dict[int, str] = {}
        chunks = (
            db.query(DocumentChunk.page_number, DocumentChunk.section_name, DocumentChunk.chunk_metadata)
            .filter(DocumentChunk.paper_id == paper_id)
            .order_by(DocumentChunk.page_number.asc(), DocumentChunk.chunk_index.asc())
            .all()
        )
        for pno, sec_name, meta in chunks:
            if not pno:
                continue
            orig = (meta or {}).get("original_section") if isinstance(meta, dict) else None
            chosen = orig or sec_name
            if chosen and chosen != "Unknown" and int(pno) not in by_page:
                by_page[int(pno)] = str(chosen)

        if not by_page:
            secs = db.query(PaperSection).filter(PaperSection.paper_id == paper_id).all()
            for s in secs:
                for pno in range(int(s.start_page or 1), int(s.end_page or s.start_page or 1) + 1):
                    by_page.setdefault(pno, s.section_name)
        return by_page

    def save_figures_to_db(self, db: Session, paper: Paper, figures: List[Dict[str, Any]]) -> None:
        db.query(PaperFigure).filter(PaperFigure.paper_id == paper.id).delete(synchronize_session=False)
        for fg in figures:
            db.add(
                PaperFigure(
                    paper_id=paper.id,
                    project_id=paper.project_id,
                    page_number=int(fg.get("page_number") or 1),
                    figure_number=fg.get("figure_number"),
                    figure_label=fg.get("figure_label") or "Figure",
                    section_name=fg.get("section_name"),
                    location_label=fg.get("location_label"),
                    bbox=fg.get("bbox"),
                    caption=fg.get("caption") or "",
                    image_data_url=fg.get("image_data_url"),
                    width=fg.get("width"),
                    height=fg.get("height"),
                )
            )
        db.flush()

    def _score_and_limit_figures(
        self,
        items: List[Dict[str, Any]],
        query: Optional[str],
        max_total_figures: int,
    ) -> List[Dict[str, Any]]:
        q_lower = (query or "").lower()
        requested_nums = set(re.findall(r"\b(?:figure|fig\.?)\s*(\d+(?:\.\d+)?[a-z]?)\b", q_lower))
        q_tokens = set(re.findall(r"[a-z0-9]{3,}", q_lower)) - {
            "graph", "graphs", "garaph", "figure", "figures", "fig", "chart", "charts",
            "diagram", "diagrams", "plot", "plots", "show", "dikhao", "batao", "paper",
            "papers", "isme", "esme", "koi", "hai", "kya",
        }

        scored: List[Tuple[Tuple[float, float, int], Dict[str, Any]]] = []
        for fg in items:
            fig_num = str(fg.get("figure_number") or "")
            caption_text = str(fg.get("caption") or "")
            page_num = int(fg.get("page_number") or 1)
            rel = 0.0
            if requested_nums:
                rel += 10.0 if fig_num.lower() in requested_nums else 0.0
            if q_tokens:
                cap_tokens = set(re.findall(r"[a-z0-9]{3,}", caption_text.lower()))
                rel += float(len(q_tokens & cap_tokens))
            if page_num <= 10:
                rel += 0.5
            try:
                order_num = float(re.sub(r"[^0-9.]", "", fig_num) or 999)
            except ValueError:
                order_num = 999.0
            scored.append(((-rel if (requested_nums or q_tokens) else 0.0, order_num, page_num), fg))

        if requested_nums:
            exact = [fg for _, fg in scored if str(fg.get("figure_number") or "").lower() in requested_nums]
            if exact:
                return exact[:max_total_figures]

        scored.sort(key=lambda pair: pair[0])
        return [fg for _, fg in scored[:max_total_figures]]

    def extract_for_papers(
        self,
        papers: List[Paper],
        query: Optional[str] = None,
        max_total_figures: int = 6,
        db: Optional[Session] = None,
    ) -> List[Dict[str, Any]]:
        """
        Return real figures/graphs across one or more workspace Paper records.
        Reads cached figures from PostgreSQL/SQLite first so deployments with ephemeral
        filesystem storage retain visual figures reliably; lazily extracts and persists
        figures from local disk, docs/, pdf_url, or arXiv when not yet cached in DB.
        """
        all_figs: List[Dict[str, Any]] = []
        per_paper_limit = max(
            2,
            max_total_figures if len(papers) == 1 else max(2, max_total_figures // max(1, len(papers))),
        )

        for p in papers:
            if db is not None:
                db_rows = (
                    db.query(PaperFigure)
                    .filter(PaperFigure.paper_id == p.id)
                    .order_by(PaperFigure.page_number.asc(), PaperFigure.figure_label.asc())
                    .all()
                )
                if db_rows:
                    paper_figs = [
                        {
                            "paper_id": p.id,
                            "paper_title": p.title,
                            "page_number": row.page_number,
                            "figure_number": row.figure_number,
                            "figure_label": row.figure_label,
                            "section_name": row.section_name,
                            "location_label": row.location_label,
                            "bbox": row.bbox,
                            "caption": row.caption,
                            "image_data_url": row.image_data_url,
                            "width": row.width,
                            "height": row.height,
                        }
                        for row in db_rows
                    ]
                    all_figs.extend(self._score_and_limit_figures(paper_figs, query, per_paper_limit))
                    continue

            pdf_bytes = self._load_paper_pdf_bytes(p)
            if not pdf_bytes:
                continue
            try:
                sec_by_page = self._build_section_lookup_from_db(db, p.id) if db is not None else None
                # Cache up to 16 figures in DB when lazily extracting so future figure queries have full coverage
                extract_cap = 16 if db is not None else per_paper_limit
                figs = self.extract_figures_from_bytes(
                    pdf_bytes=pdf_bytes,
                    paper_id=p.id,
                    paper_title=p.title,
                    query=None if db is not None else query,
                    max_figures=extract_cap,
                    render_images=True,
                    section_by_page=sec_by_page,
                )
                if db is not None and figs:
                    try:
                        self.save_figures_to_db(db, p, figs)
                        db.commit()
                    except Exception:
                        db.rollback()
                all_figs.extend(self._score_and_limit_figures(figs, query, per_paper_limit) if db is not None else figs[:per_paper_limit])
            except Exception as e:
                print(f"Figure extraction note for paper {p.id}: {e}")

        return self._score_and_limit_figures(all_figs, query, max_total_figures)


figure_extractor = PDFFigureExtractor()

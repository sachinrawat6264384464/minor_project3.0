import re
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.services.doi.doi_resolver import _TTLCache, request_json_with_retry


def _clean_abstract(raw_abs: Optional[str]) -> Optional[str]:
    if not raw_abs:
        return None
    cleaned = re.sub(r"<[^>]+>", " ", raw_abs)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or None


def _extract_date_parts(msg: Dict[str, Any]) -> Tuple[Optional[str], Optional[int]]:
    for key in ("published-print", "published-online", "published", "issued", "created"):
        obj = msg.get(key)
        if isinstance(obj, dict) and isinstance(obj.get("date-parts"), list) and obj["date-parts"]:
            parts = obj["date-parts"][0]
            if isinstance(parts, list) and parts:
                try:
                    year = int(parts[0])
                except (TypeError, ValueError):
                    continue
                date_str = "-".join(str(p).zfill(2) for p in parts[:3])
                return date_str, year
    return None, None


class CrossrefService:
    BASE_URL = "https://api.crossref.org/works"

    def __init__(self):
        self._cache = _TTLCache(ttl_seconds=1800.0)
        self.headers = {"User-Agent": "ResearchLens.ai/1.0 (mailto:research-doi@researchlens.ai)"}

    async def get_work_metadata(self, doi: str) -> Dict[str, Any]:
        cached = self._cache.get(doi)
        if cached is not None:
            return cached

        checked_at = datetime.now(timezone.utc).isoformat()
        url = f"{self.BASE_URL}/{urllib.parse.quote(doi, safe='')}"
        status_code, payload = await request_json_with_retry(url, headers=self.headers, timeout=10.0)

        if status_code != 200 or not isinstance(payload, dict) or not isinstance(payload.get("message"), dict):
            res = {
                "found": False,
                "http_status": status_code,
                "rate_limited": status_code == 429,
                "checked_at": checked_at,
                "source": "crossref",
            }
            if status_code == 404:
                self._cache.set(doi, res)
            return res

        msg = payload["message"]
        titles = msg.get("title") or []
        title = str(titles[0]).strip() if titles else None

        authors: List[str] = []
        for a in msg.get("author") or []:
            if not isinstance(a, dict):
                continue
            full = " ".join(part for part in [str(a.get("given") or "").strip(), str(a.get("family") or "").strip()] if part).strip()
            if not full and a.get("name"):
                full = str(a.get("name")).strip()
            if full:
                authors.append(full)

        container = msg.get("container-title") or []
        journal_name = str(container[0]).strip() if container else None
        pub_date, pub_year = _extract_date_parts(msg)

        # Detect verifiable retraction / correction metadata from Crossref update-to / relation / title
        retraction_status = "none_reported"
        retraction_detail = None
        for upd in msg.get("update-to") or []:
            if not isinstance(upd, dict):
                continue
            upd_type = str(upd.get("type") or upd.get("label") or "").lower()
            if "retract" in upd_type or "withdraw" in upd_type:
                retraction_status = "retracted"
                retraction_detail = upd.get("label") or upd.get("type") or "Crossref update-to retraction notice"
                break
            if "correct" in upd_type or "errat" in upd_type:
                retraction_status = "corrected"
                retraction_detail = upd.get("label") or upd.get("type") or "Crossref correction/erratum notice"

        relation = msg.get("relation") or {}
        if retraction_status == "none_reported" and isinstance(relation, dict):
            if relation.get("is-retracted-by"):
                retraction_status = "retracted"
                retraction_detail = "Crossref relation: is-retracted-by"

        if retraction_status == "none_reported" and title and re.match(r"^(?:retracted|retraction\s*:|withdrawn\s*:)", title, re.IGNORECASE):
            retraction_status = "retracted"
            retraction_detail = "Title begins with Retracted/Withdrawn notice"

        references_raw = msg.get("reference") or []
        references: List[Dict[str, Optional[str]]] = []
        for ref in references_raw[:15]:
            if not isinstance(ref, dict):
                continue
            references.append({
                "doi": ref.get("DOI"),
                "title": ref.get("article-title") or ref.get("volume-title") or ref.get("unstructured"),
                "author": ref.get("author"),
                "year": str(ref.get("year")) if ref.get("year") else None,
            })

        # Legal OA pdf link only if explicitly tagged application/pdf AND open license exists
        has_open_license = bool(msg.get("license"))
        pdf_url = None
        if has_open_license:
            for lnk in msg.get("link") or []:
                if isinstance(lnk, dict) and str(lnk.get("content-type", "")).lower() == "application/pdf":
                    candidate = lnk.get("URL")
                    if isinstance(candidate, str) and candidate.startswith("http") and "xplorestaging" not in candidate:
                        pdf_url = candidate
                        break

        res = {
            "found": True,
            "http_status": 200,
            "rate_limited": False,
            "checked_at": checked_at,
            "source": "crossref",
            "title": title,
            "authors": authors,
            "abstract": _clean_abstract(msg.get("abstract")),
            "publisher": (msg.get("publisher") or "").strip() or None,
            "journal_name": journal_name,
            "publication_date": pub_date,
            "publication_year": pub_year,
            "volume": msg.get("volume"),
            "issue": msg.get("issue"),
            "page_numbers": msg.get("page"),
            "issn": msg.get("ISSN") or [],
            "references_count": int(msg.get("references-count") or msg.get("reference-count") or len(references_raw)),
            "references": references,
            "citation_count": int(msg.get("is-referenced-by-count") or 0),
            "landing_page_url": msg.get("URL"),
            "pdf_url": pdf_url,
            "retraction_status": retraction_status,
            "retraction_detail": retraction_detail,
            "registration_metadata": {
                "prefix": msg.get("prefix"),
                "member": msg.get("member"),
                "type": msg.get("type"),
                "created_at": (msg.get("created") or {}).get("date-time"),
                "deposited_at": (msg.get("deposited") or {}).get("date-time"),
                "indexed_at": (msg.get("indexed") or {}).get("date-time"),
            },
        }
        self._cache.set(doi, res)
        return res


crossref_service = CrossrefService()

import urllib.parse
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.core.config import settings
from app.services.doi.doi_resolver import _TTLCache, request_json_with_retry


class UnpaywallService:
    BASE_URL = "https://api.unpaywall.org/v2"

    def __init__(self):
        self._cache = _TTLCache(ttl_seconds=1800.0)
        self.headers = {"User-Agent": "ResearchLens.ai/1.0"}

    async def get_open_access_info(self, doi: str) -> Dict[str, Any]:
        cached = self._cache.get(doi)
        if cached is not None:
            return cached

        checked_at = datetime.now(timezone.utc).isoformat()
        email = (settings.UNPAYWALL_EMAIL or "research-doi@researchlens.ai").strip()
        url = f"{self.BASE_URL}/{urllib.parse.quote(doi, safe='')}"
        status_code, payload = await request_json_with_retry(
            url,
            headers=self.headers,
            params={"email": email},
            timeout=10.0,
        )

        if status_code != 200 or not isinstance(payload, dict):
            res = {
                "found": False,
                "http_status": status_code,
                "rate_limited": status_code == 429,
                "checked_at": checked_at,
                "source": "unpaywall",
                "is_oa": False,
                "open_access_status": "unknown",
                "oa_status": None,
                "pdf_url": None,
                "landing_page_url": None,
                "host_type": None,
                "license": None,
            }
            if status_code == 404:
                self._cache.set(doi, res)
            return res

        is_oa = bool(payload.get("is_oa"))
        oa_status_raw = str(payload.get("oa_status") or ("open" if is_oa else "closed")).lower()
        best_loc = payload.get("best_oa_location") or {}
        if not isinstance(best_loc, dict):
            best_loc = {}

        # Legal OA PDF only when Unpaywall explicitly identifies an OA PDF URL
        pdf_url: Optional[str] = best_loc.get("url_for_pdf") if is_oa else None
        oa_landing: Optional[str] = best_loc.get("url_for_landing_page") or best_loc.get("url")
        if not pdf_url and is_oa:
            for loc in payload.get("oa_locations") or []:
                if isinstance(loc, dict) and loc.get("url_for_pdf"):
                    pdf_url = loc.get("url_for_pdf")
                    break

        res = {
            "found": True,
            "http_status": 200,
            "rate_limited": False,
            "checked_at": checked_at,
            "source": "unpaywall",
            "is_oa": is_oa,
            "open_access_status": "open_access" if is_oa else "closed",
            "oa_status": oa_status_raw,
            "pdf_url": pdf_url,
            "landing_page_url": oa_landing or payload.get("doi_url"),
            "host_type": best_loc.get("host_type"),
            "license": best_loc.get("license"),
            "version": best_loc.get("version"),
            "title": payload.get("title"),
            "publisher": payload.get("publisher"),
            "journal_name": payload.get("journal_name"),
            "publication_year": payload.get("year"),
        }
        self._cache.set(doi, res)
        return res


unpaywall_service = UnpaywallService()

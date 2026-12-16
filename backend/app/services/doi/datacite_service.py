import urllib.parse
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.services.doi.doi_resolver import _TTLCache, request_json_with_retry


class DataCiteService:
    BASE_URL = "https://api.datacite.org/dois"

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

        if status_code != 200 or not isinstance(payload, dict):
            res = {
                "found": False,
                "http_status": status_code,
                "rate_limited": status_code == 429,
                "checked_at": checked_at,
                "source": "datacite",
            }
            if status_code == 404:
                self._cache.set(doi, res)
            return res

        attrs = ((payload.get("data") or {}).get("attributes") or {})
        titles = attrs.get("titles") or []
        title = None
        if titles and isinstance(titles[0], dict):
            title = (titles[0].get("title") or "").strip() or None

        authors: List[str] = []
        for creator in attrs.get("creators") or []:
            if not isinstance(creator, dict):
                continue
            name = (creator.get("name") or "").strip()
            if not name:
                given = (creator.get("givenName") or "").strip()
                family = (creator.get("familyName") or "").strip()
                name = " ".join(p for p in [given, family] if p).strip()
            if name:
                authors.append(name)

        abstract = None
        for desc in attrs.get("descriptions") or []:
            if not isinstance(desc, dict):
                continue
            txt = (desc.get("description") or "").strip()
            if txt:
                if str(desc.get("descriptionType", "")).lower() == "abstract":
                    abstract = txt
                    break
                if abstract is None:
                    abstract = txt

        container = attrs.get("container") or {}
        journal_name = (container.get("title") or "").strip() or None
        pub_year = attrs.get("publicationYear")
        types_info = attrs.get("types") or {}

        res = {
            "found": True,
            "http_status": 200,
            "rate_limited": False,
            "checked_at": checked_at,
            "source": "datacite",
            "title": title,
            "authors": authors,
            "abstract": abstract,
            "publisher": (attrs.get("publisher") or "").strip() or None,
            "journal_name": journal_name,
            "publication_year": int(pub_year) if isinstance(pub_year, int) else None,
            "landing_page_url": attrs.get("url"),
            "resource_type": types_info.get("resourceTypeGeneral") or types_info.get("resourceType"),
            "registered_at": attrs.get("registered"),
            "state": attrs.get("state"),
        }
        self._cache.set(doi, res)
        return res


datacite_service = DataCiteService()

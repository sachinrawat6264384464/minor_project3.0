import asyncio
import logging
import re
import time
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

import httpx

logger = logging.getLogger("researchlens.doi.resolver")

DOI_REGEX = re.compile(r"^10\.\d{4,9}/[^\s\"<>]+$", re.IGNORECASE)
DOI_SEARCH_REGEX = re.compile(r"(10\.\d{4,9}/[^\s\"<>\]\)]+)", re.IGNORECASE)


class DOIValidationError(ValueError):
    """Raised when user input cannot be normalized into a valid DOI."""


class DOINotFoundError(LookupError):
    """Raised when a valid-syntax DOI is not registered in DOI/Crossref/DataCite."""


class DOIRateLimitError(RuntimeError):
    """Raised when upstream DOI registries return HTTP 429 rate-limit."""


class _TTLCache:
    def __init__(self, ttl_seconds: float = 900.0, max_items: int = 512):
        self.ttl_seconds = ttl_seconds
        self.max_items = max_items
        self._store: Dict[str, Tuple[float, Any]] = {}

    def get(self, key: str) -> Optional[Any]:
        entry = self._store.get(key)
        if not entry:
            return None
        expires_at, val = entry
        if time.monotonic() > expires_at:
            self._store.pop(key, None)
            return None
        return val

    def set(self, key: str, value: Any) -> None:
        if len(self._store) >= self.max_items:
            oldest_key = next(iter(self._store))
            self._store.pop(oldest_key, None)
        self._store[key] = (time.monotonic() + self.ttl_seconds, value)


def extract_and_normalize_doi(raw_input: str) -> str:
    """
    Extract and normalize a canonical DOI (e.g. '10.1109/5.771073') from:
    - Bare DOI ('10.1109/5.771073')
    - Prefixed DOI ('doi:10.1109/5.771073')
    - DOI URL ('https://doi.org/10.1109/5.771073', 'http://dx.doi.org/...')
    """
    text = (raw_input or "").strip()
    if not text:
        raise DOIValidationError("DOI input cannot be empty.")

    text = urllib.parse.unquote(text)
    text = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^doi:\s*", "", text, flags=re.IGNORECASE)
    text = text.split("?")[0].split("#")[0].strip()

    # If user pasted text containing a DOI, extract the DOI token
    if not DOI_REGEX.match(text):
        match = DOI_SEARCH_REGEX.search(text)
        if match:
            text = match.group(1)

    text = text.rstrip(".,;:)]}>\"'")
    if not DOI_REGEX.match(text):
        raise DOIValidationError(
            "Invalid DOI format. Expected format like '10.1109/5.771073' or 'https://doi.org/10.1109/5.771073'."
        )
    return text.lower()


async def request_json_with_retry(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    params: Optional[Dict[str, Any]] = None,
    timeout: float = 10.0,
    max_retries: int = 2,
) -> Tuple[int, Optional[Dict[str, Any]]]:
    """
    Execute an async HTTP GET expecting JSON with bounded retries for 429/5xx/timeouts.
    Returns (status_code, json_payload_or_none).
    """
    req_headers = headers or {"User-Agent": "ResearchLens.ai/1.0 (mailto:research-doi@researchlens.ai)"}
    last_status = 0
    for attempt in range(max_retries + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                resp = await client.get(url, headers=req_headers, params=params)
                last_status = resp.status_code
                if resp.status_code == 200:
                    return 200, resp.json()
                if resp.status_code == 404:
                    return 404, None
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                    await asyncio.sleep(0.6 * (attempt + 1))
                    continue
                return resp.status_code, None
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            logger.warning("Upstream DOI request attempt %s failed for %s: %s", attempt + 1, url, exc)
            if attempt < max_retries:
                await asyncio.sleep(0.5 * (attempt + 1))
                continue
            return 0, None
    return last_status, None


class DOIResolverService:
    def __init__(self):
        self._cache = _TTLCache(ttl_seconds=900.0)
        self.headers = {"User-Agent": "ResearchLens.ai/1.0 (mailto:research-doi@researchlens.ai)"}

    async def resolve_doi(self, raw_input: str) -> Dict[str, Any]:
        doi = extract_and_normalize_doi(raw_input)
        cached = self._cache.get(doi)
        if cached is not None:
            return cached

        doi_url = f"https://doi.org/{doi}"
        handle_url = f"https://doi.org/api/handles/{urllib.parse.quote(doi, safe='')}"
        checked_at = datetime.now(timezone.utc).isoformat()

        status_code, payload = await request_json_with_retry(handle_url, headers=self.headers, timeout=8.0)

        registered = False
        landing_page_url: Optional[str] = None
        handle_code = None

        if status_code == 200 and isinstance(payload, dict):
            handle_code = payload.get("responseCode")
            if handle_code == 1:
                registered = True
                for val in payload.get("values", []):
                    if str(val.get("type", "")).upper() == "URL":
                        data_obj = val.get("data") or {}
                        candidate = data_obj.get("value") if isinstance(data_obj, dict) else None
                        if isinstance(candidate, str) and candidate.startswith("http"):
                            landing_page_url = candidate
                            break

        # Fallback: verify resolver redirect target via HEAD without scraping content
        if not landing_page_url and status_code != 404:
            try:
                async with httpx.AsyncClient(timeout=8.0, follow_redirects=False, headers=self.headers) as client:
                    head_resp = await client.head(doi_url)
                    if head_resp.status_code in (301, 302, 303, 307, 308):
                        loc = head_resp.headers.get("location")
                        if loc and loc.startswith("http"):
                            landing_page_url = loc
                            registered = True
            except Exception:
                pass

        result = {
            "doi": doi,
            "doi_url": doi_url,
            "registered": registered,
            "landing_page_url": landing_page_url,
            "handle_response_code": handle_code,
            "http_status": status_code,
            "rate_limited": status_code == 429,
            "checked_at": checked_at,
            "source": "doi.org",
        }
        if status_code in (200, 404):
            self._cache.set(doi, result)
        return result


doi_resolver = DOIResolverService()

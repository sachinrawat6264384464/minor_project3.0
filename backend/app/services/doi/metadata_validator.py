from datetime import datetime, timezone
from typing import Any, Dict, List


VERIFICATION_DISCLAIMER = (
    "DOI registration verifies bibliographic identity and registry metadata only. "
    "It does not certify peer review, journal quality, Scopus indexing, or Web of Science indexing."
)


class MetadataValidator:
    def validate_and_merge(
        self,
        doi: str,
        resolver_res: Dict[str, Any],
        crossref_res: Dict[str, Any],
        datacite_res: Dict[str, Any],
        unpaywall_res: Dict[str, Any],
    ) -> Dict[str, Any]:
        verified_at = datetime.now(timezone.utc).isoformat()

        sources_checked: List[Dict[str, Any]] = []
        active_metadata_sources: List[str] = []

        if resolver_res.get("registered"):
            sources_checked.append({
                "source": "doi.org",
                "status": "registered",
                "checked_at": resolver_res.get("checked_at") or verified_at,
                "detail": "Official DOI handle resolved",
            })
        else:
            sources_checked.append({
                "source": "doi.org",
                "status": "not_found" if resolver_res.get("http_status") == 404 else "unavailable",
                "checked_at": resolver_res.get("checked_at") or verified_at,
                "detail": "Handle API returned not found or unavailable",
            })

        for name, res in (("crossref", crossref_res), ("datacite", datacite_res), ("unpaywall", unpaywall_res)):
            if res.get("found"):
                active_metadata_sources.append(name)
                sources_checked.append({
                    "source": name,
                    "status": "found",
                    "checked_at": res.get("checked_at") or verified_at,
                    "detail": f"Metadata retrieved from {name}",
                })
            else:
                sources_checked.append({
                    "source": name,
                    "status": "rate_limited" if res.get("rate_limited") else "not_found",
                    "checked_at": res.get("checked_at") or verified_at,
                    "detail": "Rate limited" if res.get("rate_limited") else f"No record returned by {name}",
                })

        doi_registered = bool(
            resolver_res.get("registered")
            or crossref_res.get("found")
            or datacite_res.get("found")
        )

        # Merge authoritative metadata preferring Crossref -> DataCite -> Unpaywall
        title = crossref_res.get("title") or datacite_res.get("title") or unpaywall_res.get("title")
        authors = crossref_res.get("authors") or datacite_res.get("authors") or []
        abstract = crossref_res.get("abstract") or datacite_res.get("abstract")
        publisher = crossref_res.get("publisher") or datacite_res.get("publisher") or unpaywall_res.get("publisher")
        journal_name = crossref_res.get("journal_name") or datacite_res.get("journal_name") or unpaywall_res.get("journal_name")
        publication_year = (
            crossref_res.get("publication_year")
            or datacite_res.get("publication_year")
            or unpaywall_res.get("publication_year")
        )
        landing_page_url = (
            resolver_res.get("landing_page_url")
            or crossref_res.get("landing_page_url")
            or datacite_res.get("landing_page_url")
            or unpaywall_res.get("landing_page_url")
            or f"https://doi.org/{doi}"
        )

        # Honest verification status (never assume peer review or Scopus/WoS)
        if doi_registered and title and (publisher or journal_name):
            verification_status = "verified"
        elif doi_registered and title:
            verification_status = "partial"
        else:
            verification_status = "unverified"

        retraction_status = crossref_res.get("retraction_status") if crossref_res.get("found") else "unverified"
        retraction_detail = crossref_res.get("retraction_detail") if crossref_res.get("found") else "No Crossref retraction record checked"

        metadata_source = ",".join(active_metadata_sources) if active_metadata_sources else ("doi.org" if doi_registered else "none")

        return {
            "doi": doi,
            "doi_url": f"https://doi.org/{doi}",
            "doi_registered": doi_registered,
            "verification_status": verification_status,
            "metadata_source": metadata_source,
            "title": title,
            "authors": authors,
            "abstract": abstract,
            "publisher": publisher,
            "journal_name": journal_name,
            "publication_date": crossref_res.get("publication_date"),
            "publication_year": publication_year,
            "volume": crossref_res.get("volume"),
            "issue": crossref_res.get("issue"),
            "page_numbers": crossref_res.get("page_numbers"),
            "issn": crossref_res.get("issn") or [],
            "citation_count": crossref_res.get("citation_count") or 0,
            "references_count": crossref_res.get("references_count") or 0,
            "references": crossref_res.get("references") or [],
            "landing_page_url": landing_page_url,
            "registration_metadata": crossref_res.get("registration_metadata") or (
                {"registered_at": datacite_res.get("registered_at"), "resource_type": datacite_res.get("resource_type")}
                if datacite_res.get("found") else {}
            ),
            "retraction_status": retraction_status or "unverified",
            "retraction_detail": retraction_detail,
            "sources_checked": sources_checked,
            "verified_at": verified_at,
            "verification_disclaimer": VERIFICATION_DISCLAIMER,
        }


metadata_validator = MetadataValidator()

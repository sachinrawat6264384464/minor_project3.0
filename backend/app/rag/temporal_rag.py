"""
Layer 8: Version-Aware Temporal RAG Intent Classifier & Resolution Engine.

Classifies temporal / version-selection intent, extracts explicit version numbers
and target dates, honors and updates sticky conversation version context with explicit
override precedence, detects ambiguity and retractions, and resolves DB-level
version_ids for RAGOrchestrator.
"""
from __future__ import annotations

import calendar
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.models.paper import Paper
from app.models.version import PaperVersion
from app.rag.version_comparison import version_comparison_service
from app.services.version_service import version_service


_MONTH_MAP = {m.lower(): idx for idx, m in enumerate(calendar.month_name) if m}
_MONTH_ABBR_MAP = {m.lower(): idx for idx, m in enumerate(calendar.month_abbr) if m}

_VER_NUM_RE = re.compile(r"\b(?:v|version)\s*[-_#:]?\s*(\d{1,2})\b", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})(?:-(\d{2}))?\b")
_MONTH_YEAR_RE = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)(?:\s+(\d{4}))?\b",
    re.IGNORECASE,
)

_COMPARE_VER_RE = re.compile(
    r"\b(?:compare\s+(?:v|version)\s*\d+|(?:v|version)\s*\d+\s*(?:vs\.?|versus|and|with|against)\s*(?:v|version)\s*\d+|"
    r"compare\s+(?:old|previous|earlier|initial|original)\s+(?:and|with|vs\.?)\s+(?:new|latest|current)|"
    r"compare\s+(?:the\s+)?(?:two\s+)?versions?|differences?\s+between\s+versions?|before\s+vs\.?\s+after)\b",
    re.IGNORECASE,
)

_CHANGE_SUMMARY_RE = re.compile(
    r"\b(?:what\s+changed|what\s+has\s+changed|what\s+was\s+changed|changes?\s+in\s+(?:the\s+)?(?:latest|new|this)\s+version|"
    r"what\s+changed\s+between|removed\s+later|present\s+in\s+(?:the\s+)?original.*removed|"
    r"added\s+in\s+(?:the\s+)?latest|version\s+changes?|revision\s+history|what\s+updates?)\b",
    re.IGNORECASE,
)

_LATEST_UPLOADED_RE = re.compile(
    r"\b(?:latest\s+uploaded|most\s+recently\s+uploaded|newest\s+upload|recently\s+uploaded\s+version)\b",
    re.IGNORECASE,
)

_HISTORICAL_RE = re.compile(
    r"\b(?:old\s+version|older\s+version|previous\s+version|prior\s+version|earlier\s+version|"
    r"original\s+(?:paper|version|draft|preprint)|before\s+(?:the\s+)?correction|what\s+did\s+the\s+old)\b",
    re.IGNORECASE,
)

_CURRENT_EXPLICIT_RE = re.compile(
    r"\b(?:use\s+(?:the\s+)?(?:latest|current)\s+version|switch\s+to\s+(?:the\s+)?(?:latest|current)|"
    r"latest\s+(?:finding|findings|result|results|version|recommendation)|currently\s+applicable|current\s+version)\b",
    re.IGNORECASE,
)


def _infer_date(query: str, versions: List[PaperVersion]) -> Optional[datetime]:
    m_iso = _ISO_DATE_RE.search(query)
    if m_iso:
        y = int(m_iso.group(1))
        mo = int(m_iso.group(2))
        d = int(m_iso.group(3) or 15)
        try:
            return datetime(y, mo, min(d, 28))
        except ValueError:
            pass

    # Look for "in March" / "March 2025" / "as of June"
    temporal_prep = re.search(
        r"\b(?:in|during|of|as\s+of|on|around|back\s+in|from)\s+"
        r"(january|february|march|april|may|june|july|august|september|october|november|december|"
        r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)(?:\s+(\d{4}))?\b",
        query,
        re.IGNORECASE,
    )
    if temporal_prep:
        m_str = temporal_prep.group(1).lower()
        month_num = _MONTH_MAP.get(m_str) or _MONTH_ABBR_MAP.get(m_str[:3])
        if month_num:
            if temporal_prep.group(2):
                year_num = int(temporal_prep.group(2))
            else:
                # Infer reference year from existing version effective dates
                years = [
                    (v.effective_from or v.published_at or v.uploaded_at).year
                    for v in versions
                    if (v.effective_from or v.published_at or v.uploaded_at) is not None
                ]
                year_num = max(years) if years else datetime.now(timezone.utc).year
            return datetime(year_num, month_num, 15)

    return None


class TemporalRAGResolver:
    """
    Layer 8 coordinator between user intent, conversation version memory,
    VersionService effective-date/authority rules, and RAGOrchestrator.
    """

    def classify_intent(
        self,
        query: str,
        versions_pool: Optional[List[PaperVersion]] = None,
        explicit_request_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        q = (query or "").strip()
        versions_pool = versions_pool or []
        ver_nums = [int(n) for n in _VER_NUM_RE.findall(q)]

        # Explicit API-level selection overrides heuristics if passed
        if explicit_request_context:
            if explicit_request_context.get("compare_version_numbers") and len(explicit_request_context["compare_version_numbers"]) >= 2:
                return {
                    "intent": "COMPARE_VERSIONS",
                    "requested_versions": [int(x) for x in explicit_request_context["compare_version_numbers"][:2]],
                    "target_date": None,
                    "explicit_override": True,
                }
            if explicit_request_context.get("version_number") is not None:
                return {
                    "intent": "SPECIFIC_VERSION",
                    "requested_versions": [int(explicit_request_context["version_number"])],
                    "target_date": None,
                    "explicit_override": True,
                }
            if explicit_request_context.get("mode"):
                return {
                    "intent": explicit_request_context["mode"],
                    "requested_versions": ver_nums,
                    "target_date": None,
                    "explicit_override": True,
                }

        # 1. Compare two versions
        if _COMPARE_VER_RE.search(q) or len(ver_nums) >= 2:
            return {
                "intent": "COMPARE_VERSIONS",
                "requested_versions": ver_nums[:2],
                "target_date": None,
                "explicit_override": True,
            }

        # 2. Version change summary ("what changed in the latest version?", "removed later")
        if _CHANGE_SUMMARY_RE.search(q):
            return {
                "intent": "VERSION_CHANGE_SUMMARY",
                "requested_versions": ver_nums,
                "target_date": None,
                "explicit_override": True,
            }

        # 3. Date-based temporal query ("What was the finding in March?")
        target_dt = _infer_date(q, versions_pool)
        if target_dt is not None:
            return {
                "intent": "DATE_BASED_VERSION",
                "requested_versions": ver_nums,
                "target_date": target_dt,
                "explicit_override": True,
            }

        # 4. Specific version ("What did V1 say?", "Use version 2")
        if len(ver_nums) == 1:
            return {
                "intent": "SPECIFIC_VERSION",
                "requested_versions": ver_nums,
                "target_date": None,
                "explicit_override": True,
            }

        # 5. Latest uploaded explicitly
        if _LATEST_UPLOADED_RE.search(q):
            return {
                "intent": "LATEST_UPLOADED_VERSION",
                "requested_versions": [],
                "target_date": None,
                "explicit_override": True,
            }

        # 6. Historical / old version
        if _HISTORICAL_RE.search(q):
            return {
                "intent": "HISTORICAL_VERSION",
                "requested_versions": [],
                "target_date": None,
                "explicit_override": True,
            }

        # 7. Explicit current / latest switch
        if _CURRENT_EXPLICIT_RE.search(q):
            return {
                "intent": "CURRENT_VERSION",
                "requested_versions": [],
                "target_date": None,
                "explicit_override": True,
            }

        # 8. General query (will obey sticky conversation context if present, else active current)
        return {
            "intent": "GENERAL_QUERY",
            "requested_versions": [],
            "target_date": None,
            "explicit_override": False,
        }

    def resolve_for_project(
        self,
        db: Session,
        project_id: str,
        query: str,
        paper_ids: Optional[List[str]] = None,
        conversation_version_context: Optional[Dict[str, Any]] = None,
        explicit_request_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Resolve version scope for a chat turn across project papers, returning:
        - intent, version_ids (list[str] for DB-level filtering), version_meta_by_id,
        - new_conversation_version_context (sticky state to save),
        - ambiguous (bool), clarification_message (Optional[str]),
        - retraction_warnings (list[str]), correction_notices (list[str]),
        - comparison_context_markdown (Optional[str]), comparison_payload (Optional[dict]).
        """
        pq = db.query(Paper).filter(Paper.project_id == project_id)
        if paper_ids:
            pq = pq.filter(Paper.id.in_(paper_ids))
        papers = pq.all()

        # Gather all indexed versions across scoped papers for date inference
        all_versions = (
            db.query(PaperVersion)
            .filter(
                PaperVersion.project_id == project_id,
                PaperVersion.status == "INDEXED",
            )
            .order_by(PaperVersion.version_number.asc())
            .all()
        )

        # Ensure any indexed paper missing a v1 record (or unlinked manual chunks) gets v1 cleanly
        for p in papers:
            v1 = version_service.ensure_initial_version_for_paper(db, p)
            if v1.status == "INDEXED" and not any(v.id == v1.id for v in all_versions):
                all_versions.append(v1)
        db.flush()

        classified = self.classify_intent(
            query=query,
            versions_pool=all_versions,
            explicit_request_context=explicit_request_context,
        )
        intent = classified["intent"]
        req_nums = classified["requested_versions"]
        target_dt = classified["target_date"]
        explicit_override = classified["explicit_override"]

        sticky_ctx = dict(conversation_version_context or {})
        if explicit_request_context and explicit_request_context.get("version_id"):
            sticky_ctx["pinned_version_id"] = explicit_request_context["version_id"]

        # If user explicitly asked for CURRENT_VERSION or SPECIFIC_VERSION, clear/update sticky memory
        if intent == "CURRENT_VERSION":
            sticky_ctx = {"mode": "CURRENT_VERSION"}

        selected_version_ids: List[str] = []
        version_meta_by_id: Dict[str, Dict[str, Any]] = {}
        ambiguity_reasons: List[str] = []
        retraction_warnings: List[str] = []
        correction_notices: List[str] = []
        comparison_blocks: List[str] = []
        comparison_payloads: List[Dict[str, Any]] = []

        pinned_vid = sticky_ctx.get("pinned_version_id") if not explicit_override or intent == "HISTORICAL_VERSION" else None
        if explicit_request_context and explicit_request_context.get("version_id"):
            pinned_vid = explicit_request_context["version_id"]

        for p in papers:
            p_versions = [v for v in all_versions if v.paper_id == p.id]
            if not p_versions:
                continue

            if intent in ("COMPARE_VERSIONS", "VERSION_CHANGE_SUMMARY"):
                # Determine which two versions to compare
                if len(req_nums) >= 2:
                    v_old = next((v for v in p_versions if v.version_number == min(req_nums[0], req_nums[1])), None)
                    v_new = next((v for v in p_versions if v.version_number == max(req_nums[0], req_nums[1])), None)
                    if not v_old or not v_new:
                        ambiguity_reasons.append(
                            f"Cannot compare requested versions v{req_nums[0]} and v{req_nums[1]} for '{p.title}' "
                            f"(available: {', '.join(v.version_label for v in p_versions)})."
                        )
                        continue
                elif len(req_nums) == 1 and len(p_versions) >= 2:
                    target_v = next((v for v in p_versions if v.version_number == req_nums[0]), None)
                    if not target_v:
                        continue
                    idx = p_versions.index(target_v)
                    v_old = p_versions[max(0, idx - 1)]
                    v_new = target_v if idx > 0 else p_versions[1]
                elif len(p_versions) >= 2:
                    v_old = p_versions[-2]
                    v_new = p_versions[-1]
                else:
                    ambiguity_reasons.append(
                        f"'{p.title}' currently has only 1 indexed version ({p_versions[0].version_label}); at least 2 versions are needed to compare changes."
                    )
                    continue

                for v in (v_old, v_new):
                    selected_version_ids.append(v.id)
                    version_meta_by_id[v.id] = self._pack_meta(v, p)
                    if v.publication_status == "Retraction" or v.version_type == "Retraction":
                        retraction_warnings.append(
                            f"NOTICE: '{p.title}' {v.version_label} is marked as Retraction."
                        )

                comp = version_comparison_service.compare_versions(
                    db=db, paper=p, old_version=v_old, new_version=v_new, persist=True
                )
                comparison_blocks.append(comp["summary_markdown"])
                comparison_payloads.append({
                    "paper_id": p.id,
                    "paper_title": p.title,
                    "old_version_number": v_old.version_number,
                    "new_version_number": v_new.version_number,
                    "added_sections": comp["added_sections"],
                    "removed_sections": comp["removed_sections"],
                    "modified_sections": comp["modified_sections"],
                    "changed_numerical_values": comp["changed_numerical_values"],
                    "potential_contradictions": comp["potential_contradictions"],
                })
                continue

            # Single-version resolution per paper
            explicit_num = req_nums[0] if len(req_nums) == 1 else None
            # Only apply pinned_vid if it belongs to this paper
            ctx_vid_for_paper = pinned_vid if any(v.id == pinned_vid for v in p_versions) else None
            if explicit_override and intent in ("SPECIFIC_VERSION", "CURRENT_VERSION", "LATEST_UPLOADED_VERSION", "DATE_BASED_VERSION"):
                ctx_vid_for_paper = None

            res = version_service.resolve_applicable_version(
                db=db,
                paper=p,
                mode=intent,
                explicit_version_num=explicit_num,
                explicit_version_id=ctx_vid_for_paper if intent == "GENERAL_QUERY" else (
                    explicit_request_context.get("version_id") if explicit_request_context and any(v.id == explicit_request_context.get("version_id") for v in p_versions) else ctx_vid_for_paper
                ),
                as_of=target_dt,
                context_version_id=ctx_vid_for_paper,
            )

            if res.get("ambiguous"):
                # Only treat ambiguity as blocking if user explicitly asked a temporal/version question
                if explicit_override or intent in ("HISTORICAL_VERSION", "DATE_BASED_VERSION", "SPECIFIC_VERSION"):
                    ambiguity_reasons.append(res["ambiguity_reason"])
                    continue

            chosen = res.get("version")
            if chosen:
                selected_version_ids.append(chosen.id)
                version_meta_by_id[chosen.id] = self._pack_meta(chosen, p)
                if res.get("retracted_warning"):
                    retraction_warnings.append(res["retracted_warning"])
                if res.get("correction_notice"):
                    correction_notices.append(res["correction_notice"])

        # Update sticky conversation context cleanly when an explicit single-version selection succeeds
        new_sticky = dict(sticky_ctx)
        if not ambiguity_reasons and len(selected_version_ids) == 1 and intent in (
            "SPECIFIC_VERSION",
            "HISTORICAL_VERSION",
            "DATE_BASED_VERSION",
            "LATEST_UPLOADED_VERSION",
            "CURRENT_VERSION",
        ):
            vid = selected_version_ids[0]
            new_sticky = {
                "mode": intent,
                "pinned_version_id": vid if intent != "CURRENT_VERSION" else None,
                "version_number": version_meta_by_id[vid]["version_number"],
                "version_label": version_meta_by_id[vid]["version_label"],
            }
        elif intent in ("COMPARE_VERSIONS", "VERSION_CHANGE_SUMMARY"):
            # Do not permanently lock follow-ups into diff mode
            pass

        return {
            "intent": intent,
            "requested_versions": req_nums,
            "target_date": target_dt.isoformat() if target_dt else None,
            "version_ids": list(dict.fromkeys(selected_version_ids)),
            "version_meta_by_id": version_meta_by_id,
            "new_conversation_version_context": new_sticky,
            "ambiguous": bool(ambiguity_reasons) and not selected_version_ids,
            "ambiguity_reasons": ambiguity_reasons,
            "clarification_message": " ".join(ambiguity_reasons) if ambiguity_reasons and not selected_version_ids else None,
            "retraction_warnings": list(dict.fromkeys(retraction_warnings)),
            "correction_notices": list(dict.fromkeys(correction_notices)),
            "comparison_context_markdown": "\n\n".join(comparison_blocks) if comparison_blocks else None,
            "comparison_payloads": comparison_payloads,
        }

    @staticmethod
    def _pack_meta(v: PaperVersion, p: Paper) -> Dict[str, Any]:
        return {
            "version_id": v.id,
            "paper_id": p.id,
            "paper_title": p.title,
            "version_number": v.version_number,
            "version_label": v.version_label,
            "version_type": v.version_type,
            "publication_status": v.publication_status,
            "effective_from": v.effective_from.isoformat() if v.effective_from else None,
            "effective_to": v.effective_to.isoformat() if v.effective_to else None,
            "is_active": v.is_active,
            "is_latest": v.is_latest,
        }


temporal_rag_resolver = TemporalRAGResolver()

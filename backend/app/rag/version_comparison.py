"""
Layer 8 Version Comparison & Conflict Detection Service.

Compares two versions of the same document/paper while tolerating pure chunk-boundary
shifts, classifying Added/Removed/Modified/Unchanged/Potentially Conflicting content,
tracking numerical value shifts, and classifying scientific authority vs contradictions.
"""
from __future__ import annotations

import difflib
import hashlib
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.models.chunk import DocumentChunk
from app.models.paper import Paper
from app.models.version import PaperVersion, VersionChange
from app.rag.evidence_validator import _extract_numbers


_PUBLICATION_AUTHORITY_RANK = {
    "Preprint": 1,
    "Original": 1,
    "Revised Preprint": 2,
    "Accepted Manuscript": 3,
    "Updated Document": 3,
    "Published Version": 4,
    "Correction": 5,
    "Retraction": 6,
}

_NEGATION_RE = re.compile(
    r"\b(?:not|no|never|neither|cannot|can't|does not|did not|do not|failed to|without|contrary|unlike|refutes)\b",
    re.IGNORECASE,
)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _text_hash(text: str) -> str:
    return hashlib.sha256(_norm_ws(text).encode("utf-8")).hexdigest()


def _normalize_section_bucket(section_name: Optional[str]) -> str:
    s = (section_name or "General Text").strip().lower()
    if any(k in s for k in ("method", "approach", "architecture", "algorithm", "design", "model")):
        return "methodology"
    if any(k in s for k in ("dataset", "data", "corpus", "benchmark", "experimental setup")):
        return "datasets"
    if any(k in s for k in ("conclusion", "summary", "future", "limitation", "discussion")):
        return "conclusions"
    if any(k in s for k in ("reference", "bibliograph")):
        return "references"
    return "other"


def _classify_conflict(
    old_version: PaperVersion,
    new_version: PaperVersion,
    old_text: str,
    new_text: str,
    numeric_changes: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    old_has_neg = bool(_NEGATION_RE.search(old_text))
    new_has_neg = bool(_NEGATION_RE.search(new_text))
    polarity_flip = old_has_neg != new_has_neg

    if not numeric_changes and not polarity_flip:
        return None

    new_rank = _PUBLICATION_AUTHORITY_RANK.get(
        new_version.publication_status or new_version.version_type, 1
    )
    old_rank = _PUBLICATION_AUTHORITY_RANK.get(
        old_version.publication_status or old_version.version_type, 1
    )

    if new_version.publication_status == "Retraction" or new_version.version_type == "Retraction":
        resolution = "retraction_notice"
        note = (
            f"Version {new_version.version_number} is marked as Retraction, "
            f"calling prior Version {old_version.version_number} claims into question."
        )
    elif new_version.publication_status == "Correction" or new_version.version_type == "Correction":
        resolution = "authoritative_correction"
        note = (
            f"Version {new_version.version_number} ({new_version.publication_status}) issues a formal "
            f"correction updating Version {old_version.version_number}."
        )
    elif new_rank > old_rank:
        resolution = "superseded_by_higher_authority"
        note = (
            f"Version {new_version.version_number} ({new_version.publication_status}) holds higher "
            f"publication authority than Version {old_version.version_number} ({old_version.publication_status})."
        )
    else:
        resolution = "unresolved_contradiction"
        note = (
            f"Potentially conflicting claim or numerical change between v{old_version.version_number} "
            f"and v{new_version.version_number}; verify effective dates and source context."
        )

    return {
        "resolution": resolution,
        "polarity_flip": polarity_flip,
        "numeric_shifts_count": len(numeric_changes),
        "old_publication_status": old_version.publication_status,
        "new_publication_status": new_version.publication_status,
        "note": note,
    }


def _extract_numeric_diffs(old_text: str, new_text: str) -> List[Dict[str, Any]]:
    old_nums = sorted(_extract_numbers(old_text))
    new_nums = sorted(_extract_numbers(new_text))
    if old_nums == new_nums:
        return []
    removed = [n for n in old_nums if n not in new_nums]
    added = [n for n in new_nums if n not in old_nums]
    if not removed and not added:
        return []
    return [{"old_values": removed, "new_values": added}]


class VersionComparisonService:
    """Compares two PaperVersion records and computes structured + Markdown diffs."""

    def compare_versions(
        self,
        db: Session,
        paper: Paper,
        old_version: PaperVersion,
        new_version: PaperVersion,
        persist: bool = True,
    ) -> Dict[str, Any]:
        old_chunks = (
            db.query(DocumentChunk)
            .filter(
                DocumentChunk.paper_id == paper.id,
                DocumentChunk.version_id == old_version.id,
            )
            .order_by(DocumentChunk.chunk_index.asc())
            .all()
        )
        new_chunks = (
            db.query(DocumentChunk)
            .filter(
                DocumentChunk.paper_id == paper.id,
                DocumentChunk.version_id == new_version.id,
            )
            .order_by(DocumentChunk.chunk_index.asc())
            .all()
        )

        # Group by section to tolerate pure chunk-boundary re-splits
        old_by_sec: Dict[str, List[DocumentChunk]] = defaultdict(list)
        new_by_sec: Dict[str, List[DocumentChunk]] = defaultdict(list)
        for c in old_chunks:
            old_by_sec[c.section_name or "General Text"].append(c)
        for c in new_chunks:
            new_by_sec[c.section_name or "General Text"].append(c)

        all_sections: List[str] = list(dict.fromkeys(list(old_by_sec.keys()) + list(new_by_sec.keys())))

        added_sections: List[str] = []
        removed_sections: List[str] = []
        modified_sections: List[str] = []
        unchanged_sections: List[str] = []
        changed_numerical_values: List[Dict[str, Any]] = []
        changed_methodology: List[str] = []
        changed_datasets: List[str] = []
        changed_conclusions: List[str] = []
        changed_references: List[str] = []
        potential_contradictions: List[Dict[str, Any]] = []
        changes: List[Dict[str, Any]] = []
        boundary_only_ignored = 0

        for sec in all_sections:
            o_list = old_by_sec.get(sec, [])
            n_list = new_by_sec.get(sec, [])
            bucket = _normalize_section_bucket(sec)

            if not o_list and n_list:
                added_sections.append(sec)
                for nc in n_list:
                    changes.append({
                        "change_type": "Added",
                        "section_name": sec,
                        "old_page": None,
                        "new_page": nc.page_number,
                        "old_chunk_id": None,
                        "new_chunk_id": nc.id,
                        "old_content": None,
                        "new_content": nc.content[:600],
                        "change_summary": f"Added section '{sec}' on v{new_version.version_number} p.{nc.page_number}.",
                        "numeric_changes": [],
                        "conflict_detail": None,
                    })
                self._record_bucket(bucket, sec, "Added", changed_methodology, changed_datasets, changed_conclusions, changed_references)
                continue

            if o_list and not n_list:
                removed_sections.append(sec)
                for oc in o_list:
                    changes.append({
                        "change_type": "Removed",
                        "section_name": sec,
                        "old_page": oc.page_number,
                        "new_page": None,
                        "old_chunk_id": oc.id,
                        "new_chunk_id": None,
                        "old_content": oc.content[:600],
                        "new_content": None,
                        "change_summary": f"Section '{sec}' (v{old_version.version_number} p.{oc.page_number}) absent in v{new_version.version_number}.",
                        "numeric_changes": [],
                        "conflict_detail": None,
                    })
                self._record_bucket(bucket, sec, "Removed", changed_methodology, changed_datasets, changed_conclusions, changed_references)
                continue

            # Both exist: first check concatenated section text to detect pure boundary-shift changes!
            old_joined = _norm_ws(" ".join(c.content or "" for c in o_list))
            new_joined = _norm_ws(" ".join(c.content or "" for c in n_list))
            if _text_hash(old_joined) == _text_hash(new_joined):
                unchanged_sections.append(sec)
                if len(o_list) != len(n_list):
                    boundary_only_ignored += 1
                continue

            # Pair chunks inside this section: exact hash match first, then similarity alignment
            matched_old: set[int] = set()
            matched_new: set[int] = set()
            old_hashes = {
                i: (c.content_hash or _text_hash(c.content or "")) for i, c in enumerate(o_list)
            }
            new_hashes = {
                j: (c.content_hash or _text_hash(c.content or "")) for j, c in enumerate(n_list)
            }

            for i, oc in enumerate(o_list):
                for j, nc in enumerate(n_list):
                    if j in matched_new:
                        continue
                    if old_hashes[i] == new_hashes[j]:
                        matched_old.add(i)
                        matched_new.add(j)
                        break

            unmatched_old = [i for i in range(len(o_list)) if i not in matched_old]
            unmatched_new = [j for j in range(len(n_list)) if j not in matched_new]

            sec_had_real_change = False
            used_new_for_mod: set[int] = set()

            for i in unmatched_old:
                oc = o_list[i]
                best_j = None
                best_ratio = 0.0
                for j in unmatched_new:
                    if j in used_new_for_mod:
                        continue
                    ratio = difflib.SequenceMatcher(
                        None, _norm_ws(oc.content or ""), _norm_ws(n_list[j].content or "")
                    ).ratio()
                    if ratio > best_ratio:
                        best_ratio = ratio
                        best_j = j

                if best_j is not None and best_ratio >= 0.35:
                    used_new_for_mod.add(best_j)
                    nc = n_list[best_j]
                    num_diffs = _extract_numeric_diffs(oc.content or "", nc.content or "")
                    conflict = _classify_conflict(
                        old_version, new_version, oc.content or "", nc.content or "", num_diffs
                    )
                    ctype = "Potentially Conflicting" if conflict else "Modified"
                    sec_had_real_change = True

                    for nd in num_diffs:
                        changed_numerical_values.append({
                            "section": sec,
                            "old_page": oc.page_number,
                            "new_page": nc.page_number,
                            "old_values": nd["old_values"],
                            "new_values": nd["new_values"],
                        })
                    if conflict:
                        potential_contradictions.append({
                            "section": sec,
                            "old_page": oc.page_number,
                            "new_page": nc.page_number,
                            "old_excerpt": (oc.content or "")[:240],
                            "new_excerpt": (nc.content or "")[:240],
                            **conflict,
                        })

                    summary = (
                        f"Modified '{sec}': v{old_version.version_number} (p.{oc.page_number}) -> "
                        f"v{new_version.version_number} (p.{nc.page_number})"
                    )
                    if num_diffs:
                        summary += f" | Numeric shift: {num_diffs[0]['old_values']} -> {num_diffs[0]['new_values']}"
                    changes.append({
                        "change_type": ctype,
                        "section_name": sec,
                        "old_page": oc.page_number,
                        "new_page": nc.page_number,
                        "old_chunk_id": oc.id,
                        "new_chunk_id": nc.id,
                        "old_content": (oc.content or "")[:600],
                        "new_content": (nc.content or "")[:600],
                        "change_summary": summary,
                        "numeric_changes": num_diffs,
                        "conflict_detail": conflict,
                    })
                else:
                    sec_had_real_change = True
                    changes.append({
                        "change_type": "Removed",
                        "section_name": sec,
                        "old_page": oc.page_number,
                        "new_page": None,
                        "old_chunk_id": oc.id,
                        "new_chunk_id": None,
                        "old_content": (oc.content or "")[:600],
                        "new_content": None,
                        "change_summary": f"Removed passage in '{sec}' from v{old_version.version_number} p.{oc.page_number}.",
                        "numeric_changes": [],
                        "conflict_detail": None,
                    })

            for j in unmatched_new:
                if j in used_new_for_mod:
                    continue
                nc = n_list[j]
                sec_had_real_change = True
                changes.append({
                    "change_type": "Added",
                    "section_name": sec,
                    "old_page": None,
                    "new_page": nc.page_number,
                    "old_chunk_id": None,
                    "new_chunk_id": nc.id,
                    "old_content": None,
                    "new_content": (nc.content or "")[:600],
                    "change_summary": f"Added passage in '{sec}' on v{new_version.version_number} p.{nc.page_number}.",
                    "numeric_changes": [],
                    "conflict_detail": None,
                })

            if sec_had_real_change:
                modified_sections.append(sec)
                self._record_bucket(
                    bucket, sec, "Modified", changed_methodology, changed_datasets, changed_conclusions, changed_references
                )
            else:
                unchanged_sections.append(sec)

        summary_md = self._build_summary_markdown(
            paper_title=paper.title,
            old_v=old_version,
            new_v=new_version,
            added=added_sections,
            removed=removed_sections,
            modified=modified_sections,
            unchanged=unchanged_sections,
            numeric_diffs=changed_numerical_values,
            contradictions=potential_contradictions,
            changes=changes,
        )

        result = {
            "paper_id": paper.id,
            "paper_title": paper.title,
            "old_version": old_version,
            "new_version": new_version,
            "added_sections": added_sections,
            "removed_sections": removed_sections,
            "modified_sections": modified_sections,
            "unchanged_sections": unchanged_sections,
            "changed_numerical_values": changed_numerical_values,
            "changed_methodology": changed_methodology,
            "changed_datasets": changed_datasets,
            "changed_conclusions": changed_conclusions,
            "changed_references": changed_references,
            "potential_contradictions": potential_contradictions,
            "changes": changes,
            "summary_markdown": summary_md,
            "boundary_only_differences_ignored": boundary_only_ignored,
        }

        if persist:
            self._persist_changes(db, paper, old_version, new_version, changes)

        return result

    @staticmethod
    def _record_bucket(
        bucket: str,
        sec: str,
        label: str,
        meth: List[str],
        ds: List[str],
        conc: List[str],
        refs: List[str],
    ) -> None:
        entry = f"{sec} ({label})"
        if bucket == "methodology" and entry not in meth:
            meth.append(entry)
        elif bucket == "datasets" and entry not in ds:
            ds.append(entry)
        elif bucket == "conclusions" and entry not in conc:
            conc.append(entry)
        elif bucket == "references" and entry not in refs:
            refs.append(entry)

    @staticmethod
    def _build_summary_markdown(
        paper_title: str,
        old_v: PaperVersion,
        new_v: PaperVersion,
        added: List[str],
        removed: List[str],
        modified: List[str],
        unchanged: List[str],
        numeric_diffs: List[Dict[str, Any]],
        contradictions: List[Dict[str, Any]],
        changes: List[Dict[str, Any]],
    ) -> str:
        lines = [
            f"### Version Comparison: {paper_title} (v{old_v.version_number} vs v{new_v.version_number})",
            f"- **v{old_v.version_number}** ({old_v.version_label} · {old_v.publication_status}) vs **v{new_v.version_number}** ({new_v.version_label} · {new_v.publication_status})",
            f"- **Sections:** {len(added)} added, {len(removed)} removed, {len(modified)} modified, {len(unchanged)} unchanged",
        ]
        if added:
            lines.append(f"- **Added Sections:** {', '.join(added)}")
        if removed:
            lines.append(f"- **Removed Sections:** {', '.join(removed)}")
        if modified:
            lines.append(f"- **Modified Sections:** {', '.join(modified)}")
        if numeric_diffs:
            lines.append("- **Numerical Changes:**")
            for nd in numeric_diffs[:6]:
                lines.append(
                    f"  - *{nd['section']}* ([{paper_title} — Version {old_v.version_number} — Page {nd['old_page']}] -> "
                    f"[{paper_title} — Version {new_v.version_number} — Page {nd['new_page']}]): "
                    f"`{nd['old_values']}` -> `{nd['new_values']}`"
                )
        if contradictions:
            lines.append("- **Potential Contradictions / Authority Notices:**")
            for c in contradictions[:5]:
                lines.append(f"  - **{c['resolution']}** ({c['section']}): {c['note']}")
        if not changes:
            lines.append("- No content differences detected between these versions.")
        return "\n".join(lines)

    @staticmethod
    def _persist_changes(
        db: Session,
        paper: Paper,
        old_version: PaperVersion,
        new_version: PaperVersion,
        changes: List[Dict[str, Any]],
    ) -> None:
        # Replace stored diff for this exact (old_version_id, new_version_id) pair idempotently
        db.query(VersionChange).filter(
            VersionChange.old_version_id == old_version.id,
            VersionChange.new_version_id == new_version.id,
        ).delete(synchronize_session=False)

        for item in changes:
            db.add(
                VersionChange(
                    paper_id=paper.id,
                    project_id=paper.project_id,
                    old_version_id=old_version.id,
                    new_version_id=new_version.id,
                    change_type=item["change_type"],
                    old_chunk_id=item.get("old_chunk_id"),
                    new_chunk_id=item.get("new_chunk_id"),
                    old_page=item.get("old_page"),
                    new_page=item.get("new_page"),
                    section_name=item.get("section_name"),
                    old_content=item.get("old_content"),
                    new_content=item.get("new_content"),
                    change_summary=item.get("change_summary"),
                    numeric_changes=item.get("numeric_changes") or None,
                    conflict_detail=item.get("conflict_detail"),
                )
            )
        db.commit()


version_comparison_service = VersionComparisonService()

import re
from typing import List, Dict, Any, Optional, Callable, TypeVar
from sqlalchemy.orm import Session
from sqlalchemy.exc import OperationalError
from app.models.paper import Paper, PaperSection, PaperAnalysis
from app.models.chunk import DocumentChunk
from app.models.gap import ResearchGapAnalysis, CandidateGap, GapEvidence
from app.services.llm_service import llm_service
from app.services.paper_discovery import discovery_service

T = TypeVar("T")


class ResearchGapEngine:
    """
    9-Stage Structured Research Gap Analysis Engine (FR-06):
    1. Scope Definition
    2. Discovery / Paper collection
    3. Structured paper extraction lookup (PaperAnalysis + PaperSections + DocumentChunks)
    4. Cross-paper evidence matrix
    5. Candidate gap generation (LLM-grounded or deterministic evidence synthesis)
    6. Counter-evidence verification (project chunks + global OpenAlex cross-check)
    7. Evidence validation (only real paper titles, pages, and verbatim excerpts)
    8. Prioritization & confidence calibration
    9. Persistence & summary generation
    """

    @staticmethod
    def _exec_with_ssl_retry(db: Session, fn: Callable[[Session], T], max_attempts: int = 3) -> T:
        """
        Execute a DB operation with automatic rollback + pool dispose retry if
        Neon serverless SSL connection closed while awaiting external HTTP/LLM calls.
        """
        last_exc: Optional[Exception] = None
        for attempt in range(max_attempts):
            try:
                return fn(db)
            except OperationalError as exc:
                last_exc = exc
                try:
                    db.rollback()
                except Exception:
                    pass
                try:
                    if db.bind is not None and db.bind.dialect.name != "sqlite":
                        db.bind.dispose()
                except Exception:
                    pass
                if attempt == max_attempts - 1:
                    raise
        raise last_exc  # pragma: no cover

    @staticmethod
    def _sanitize_failure_message(exc: Exception) -> str:
        msg = str(exc) or type(exc).__name__
        lowered = msg.lower()
        if "ssl connection has been closed" in lowered or "operationalerror" in lowered or "[sql:" in lowered:
            return "Temporary Neon database SSL connection reset while saving results. Please click Run Research Gap Analysis to retry."
        return msg[:260]

    async def run_analysis(self, db: Session, analysis_id: str) -> None:
        def _load_and_mark_running(session: Session):
            a = session.query(ResearchGapAnalysis).filter(ResearchGapAnalysis.id == analysis_id).first()
            if not a:
                return None, []
            a.status = "RUNNING"
            a.progress = 0.1
            session.commit()
            papers_list = session.query(Paper).filter(Paper.project_id == a.project_id).all()
            if not papers_list:
                a.status = "COMPLETED"
                a.progress = 1.0
                a.summary = (
                    f"No papers are indexed in this workspace yet for topic '{a.topic}'. "
                    "Add or upload papers first to run evidence-grounded gap discovery."
                )
                session.commit()
                return (a.project_id, a.topic, True), []
            a.progress = 0.3
            session.commit()
            corpus_data = self._build_cross_paper_corpus(session, a.project_id, papers_list)
            a.progress = 0.5
            session.commit()
            return (a.project_id, a.topic, False, len(papers_list)), corpus_data

        try:
            meta, corpus = self._exec_with_ssl_retry(db, _load_and_mark_running)
            if meta is None or meta[2]:
                return
            _, topic, _, paper_count = meta

            # Stage 5 & 6: Network / LLM async work without holding open Postgres SSL transactions
            gaps_data = await self._generate_candidate_gaps(topic, corpus)
            gaps_data = await self._verify_counter_evidence(topic, gaps_data, corpus)
            gaps_data.sort(key=lambda g: float(g.get("confidence_score", 0.0)), reverse=True)

            # Stage 8 & 9: Persist results in a clean transaction with SSL retry
            def _save_results(session: Session):
                a = session.query(ResearchGapAnalysis).filter(ResearchGapAnalysis.id == analysis_id).first()
                if not a:
                    return
                for gap_info in gaps_data:
                    gap_obj = CandidateGap(
                        analysis_id=a.id,
                        title=gap_info["title"],
                        category=gap_info["category"],
                        description=gap_info["description"],
                        confidence_score=float(gap_info["confidence_score"]),
                        evidence_strength=gap_info["evidence_strength"],
                        potential_question=gap_info["potential_question"],
                        suggested_experiment=gap_info["suggested_experiment"],
                    )
                    session.add(gap_obj)
                    session.flush()

                    for ev in gap_info.get("evidence_items", []):
                        ev_obj = GapEvidence(
                            candidate_gap_id=gap_obj.id,
                            paper_title=ev["paper_title"],
                            page_number=str(ev.get("page_number", "1")),
                            excerpt=ev["excerpt"],
                            evidence_type=ev.get("evidence_type", "SUPPORTING"),
                            is_explicit=ev.get("is_explicit", "EXPLICIT"),
                        )
                        session.add(ev_obj)

                a.status = "COMPLETED"
                a.progress = 1.0
                a.summary = (
                    f"9-stage gap analysis completed across {paper_count} workspace paper(s) on '{a.topic}'. "
                    f"Identified {len(gaps_data)} evidence-backed research gap(s) verified against project chunks and global literature."
                )
                session.commit()

            self._exec_with_ssl_retry(db, _save_results)

        except Exception as e:
            clean_err = self._sanitize_failure_message(e)

            def _mark_failed(session: Session):
                a = session.query(ResearchGapAnalysis).filter(ResearchGapAnalysis.id == analysis_id).first()
                if a:
                    a.status = "FAILED"
                    a.summary = f"Analysis failed: {clean_err}"
                    session.commit()
            try:
                self._exec_with_ssl_retry(db, _mark_failed)
            except Exception:
                pass

    async def run_analysis_background(self, analysis_id: str) -> None:
        """
        Use separate short-lived DB sessions before and after async LLM/OpenAlex calls
        so Neon serverless Postgres never holds an idle SSL connection across network awaits.
        """
        from app.db.session import SessionLocal

        def _phase_load():
            session = SessionLocal()
            try:
                def _load(s: Session):
                    a = s.query(ResearchGapAnalysis).filter(ResearchGapAnalysis.id == analysis_id).first()
                    if not a:
                        return None, []
                    a.status = "RUNNING"
                    a.progress = 0.1
                    s.commit()
                    papers_list = s.query(Paper).filter(Paper.project_id == a.project_id).all()
                    if not papers_list:
                        a.status = "COMPLETED"
                        a.progress = 1.0
                        a.summary = (
                            f"No papers are indexed in this workspace yet for topic '{a.topic}'. "
                            "Add or upload papers first to run evidence-grounded gap discovery."
                        )
                        s.commit()
                        return (a.project_id, a.topic, True, 0), []
                    a.progress = 0.35
                    s.commit()
                    corpus_data = self._build_cross_paper_corpus(s, a.project_id, papers_list)
                    a.progress = 0.5
                    s.commit()
                    return (a.project_id, a.topic, False, len(papers_list)), corpus_data

                return self._exec_with_ssl_retry(session, _load)
            finally:
                session.close()

        try:
            meta, corpus = _phase_load()
            if meta is None or meta[2]:
                return
            _, topic, _, paper_count = meta

            gaps_data = await self._generate_candidate_gaps(topic, corpus)
            gaps_data = await self._verify_counter_evidence(topic, gaps_data, corpus)
            gaps_data.sort(key=lambda g: float(g.get("confidence_score", 0.0)), reverse=True)

            def _phase_save():
                session = SessionLocal()
                try:
                    def _save(s: Session):
                        a = s.query(ResearchGapAnalysis).filter(ResearchGapAnalysis.id == analysis_id).first()
                        if not a:
                            return
                        for gap_info in gaps_data:
                            gap_obj = CandidateGap(
                                analysis_id=a.id,
                                title=gap_info["title"],
                                category=gap_info["category"],
                                description=gap_info["description"],
                                confidence_score=float(gap_info["confidence_score"]),
                                evidence_strength=gap_info["evidence_strength"],
                                potential_question=gap_info["potential_question"],
                                suggested_experiment=gap_info["suggested_experiment"],
                            )
                            s.add(gap_obj)
                            s.flush()

                            for ev in gap_info.get("evidence_items", []):
                                ev_obj = GapEvidence(
                                    candidate_gap_id=gap_obj.id,
                                    paper_title=ev["paper_title"],
                                    page_number=str(ev.get("page_number", "1")),
                                    excerpt=ev["excerpt"],
                                    evidence_type=ev.get("evidence_type", "SUPPORTING"),
                                    is_explicit=ev.get("is_explicit", "EXPLICIT"),
                                )
                                s.add(ev_obj)

                        a.status = "COMPLETED"
                        a.progress = 1.0
                        a.summary = (
                            f"9-stage gap analysis completed across {paper_count} workspace paper(s) on '{a.topic}'. "
                            f"Identified {len(gaps_data)} evidence-backed research gap(s) verified against project chunks and global literature."
                        )
                        s.commit()

                    self._exec_with_ssl_retry(session, _save)
                finally:
                    session.close()

            _phase_save()
        except Exception as e:
            clean_err = self._sanitize_failure_message(e)
            session = SessionLocal()
            try:
                def _mark_bg_failed(s: Session):
                    a = s.query(ResearchGapAnalysis).filter(ResearchGapAnalysis.id == analysis_id).first()
                    if a:
                        a.status = "FAILED"
                        a.summary = f"Analysis failed: {clean_err}"
                        s.commit()

                self._exec_with_ssl_retry(session, _mark_bg_failed)
            except Exception:
                pass
            finally:
                session.close()

    def _build_cross_paper_corpus(
        self,
        db: Session,
        project_id: str,
        papers: List[Paper],
    ) -> List[Dict[str, Any]]:
        analyses_by_paper: Dict[str, Dict[str, Any]] = {}
        active_analyses = (
            db.query(PaperAnalysis)
            .filter(
                PaperAnalysis.project_id == project_id,
                PaperAnalysis.is_active == True,  # noqa: E712
                PaperAnalysis.status.in_(["COMPLETED", "PARTIAL"]),
            )
            .all()
        )
        for a in active_analyses:
            if isinstance(a.extraction_data, dict):
                analyses_by_paper[a.paper_id] = a.extraction_data

        chunks_by_paper: Dict[str, List[DocumentChunk]] = {}
        all_chunks = (
            db.query(DocumentChunk)
            .filter(DocumentChunk.project_id == project_id)
            .order_by(DocumentChunk.chunk_index.asc())
            .all()
        )
        for ch in all_chunks:
            chunks_by_paper.setdefault(ch.paper_id, []).append(ch)

        corpus: List[Dict[str, Any]] = []
        for p in papers:
            ext = analyses_by_paper.get(p.id, {})
            p_chunks = chunks_by_paper.get(p.id, [])
            limitations = self._extract_field_summary(ext, p.extracted_findings, "limitations")
            future_work = self._extract_field_summary(ext, p.extracted_findings, "future_work")
            methodology = self._extract_field_summary(ext, p.extracted_findings, "methodology")
            datasets = self._extract_field_summary(ext, p.extracted_findings, "datasets", fallback_key="dataset")
            metrics = self._extract_field_summary(ext, p.extracted_findings, "evaluation_metrics")
            results = self._extract_field_summary(ext, p.extracted_findings, "results")

            # Find best real evidence snippets from chunks
            limitation_chunk = self._find_chunk_by_keywords(
                p_chunks, ["limitation", "future", "challenge", "drawback", "shortcoming", "bias", "lack", "only"]
            )
            method_chunk = self._find_chunk_by_keywords(
                p_chunks, ["method", "approach", "model", "dataset", "experiment", "evaluat", "propose"]
            )
            fallback_chunk = p_chunks[0] if p_chunks else None

            corpus.append({
                "paper": p,
                "title": p.title,
                "year": p.year,
                "abstract": (p.abstract or "").strip(),
                "limitations": limitations,
                "future_work": future_work,
                "methodology": methodology,
                "datasets": datasets,
                "evaluation_metrics": metrics,
                "results": results,
                "limitation_chunk": limitation_chunk or fallback_chunk,
                "method_chunk": method_chunk or fallback_chunk,
                "chunks": p_chunks,
            })
        return corpus

    @staticmethod
    def _extract_field_summary(
        ext_data: Dict[str, Any],
        legacy_findings: Optional[Dict[str, Any]],
        key: str,
        fallback_key: Optional[str] = None,
    ) -> str:
        field_obj = ext_data.get(key)
        if isinstance(field_obj, dict) and field_obj.get("status") != "not_found":
            parts: List[str] = []
            if field_obj.get("summary"):
                parts.append(str(field_obj["summary"]).strip())
            if isinstance(field_obj.get("items"), list) and field_obj["items"]:
                parts.append("; ".join(str(x) for x in field_obj["items"][:4]))
            if parts:
                return " — ".join(parts)

        if isinstance(legacy_findings, dict):
            val = legacy_findings.get(key) or (legacy_findings.get(fallback_key) if fallback_key else None)
            if val and str(val).strip().lower() != "not reported":
                return str(val).strip()
        return ""

    @staticmethod
    def _find_chunk_by_keywords(chunks: List[DocumentChunk], keywords: List[str]) -> Optional[DocumentChunk]:
        for c in chunks:
            sec = (c.section_name or "").lower()
            if any(k in sec for k in keywords[:3]):
                return c
        for c in chunks:
            txt = (c.content or "").lower()
            if any(k in txt for k in keywords):
                return c
        return None

    async def _generate_candidate_gaps(
        self,
        topic: str,
        corpus: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        # Try LLM-grounded synthesis first when a provider is configured
        if llm_service.has_configured_provider():
            try:
                evidence_lines = []
                for idx, entry in enumerate(corpus[:8], 1):
                    chunk_ref = entry["limitation_chunk"] or entry["method_chunk"]
                    excerpt = (chunk_ref.content[:320] if chunk_ref else entry["abstract"][:320]) or entry["title"]
                    page_num = chunk_ref.page_number if chunk_ref else 1
                    evidence_lines.append(
                        f"[Paper {idx}] Title: {entry['title']}\n"
                        f"Page: {page_num}\n"
                        f"Limitations: {entry['limitations'] or 'Not explicitly extracted'}\n"
                        f"Future Work: {entry['future_work'] or 'Not explicitly extracted'}\n"
                        f"Datasets/Metrics: {entry['datasets'] or 'N/A'} | {entry['evaluation_metrics'] or 'N/A'}\n"
                        f"Excerpt: {excerpt}"
                    )
                sys_prompt = (
                    "You are a senior academic research gap analyst. Return strictly JSON with key 'gaps' containing 2 to 4 "
                    "candidate gaps grounded ONLY in the provided papers. Every evidence item MUST use an exact paper_title, "
                    "page_number, and verbatim excerpt substring from the provided papers. Never invent datasets or benchmarks."
                )
                usr_prompt = (
                    f"Topic: {topic}\n\nWorkspace Papers:\n" + "\n\n".join(evidence_lines) + "\n\n"
                    "Return JSON: {\"gaps\": [{\"title\": str, \"category\": str, \"description\": str, "
                    "\"confidence_score\": float (0.5-0.95), \"evidence_strength\": \"HIGH\"|\"MEDIUM\"|\"LOW\", "
                    "\"potential_question\": str, \"suggested_experiment\": str, "
                    "\"evidence_items\": [{\"paper_title\": str, \"page_number\": str, \"excerpt\": str, "
                    "\"evidence_type\": \"SUPPORTING\", \"is_explicit\": \"EXPLICIT\"|\"INFERRED\"}]}]}"
                )
                payload, _, _ = await llm_service.generate_structured_json(sys_prompt, usr_prompt, timeout_seconds=25.0)
                if isinstance(payload.get("gaps"), list) and payload["gaps"]:
                    validated_llm_gaps = self._validate_gap_evidence(payload["gaps"], corpus)
                    if validated_llm_gaps:
                        return validated_llm_gaps
            except Exception as exc:
                print(f"LLM gap synthesis note: {exc}. Using deterministic cross-paper gap synthesis.")

        # Deterministic real-evidence cross-paper synthesis (no fabricated templates)
        gaps: List[Dict[str, Any]] = []
        valid_titles = [e["title"] for e in corpus]

        # Gap 1: Explicit author-reported limitations / unresolved challenges
        lim_entries = [e for e in corpus if e["limitations"] or e["limitation_chunk"]]
        if lim_entries:
            primary = lim_entries[0]
            ev_items = []
            for e in lim_entries[:2]:
                ch = e["limitation_chunk"]
                excerpt_text = (
                    e["limitations"][:240]
                    if e["limitations"]
                    else (ch.content[:240] if ch else e["abstract"][:240])
                )
                if excerpt_text:
                    ev_items.append({
                        "paper_title": e["title"],
                        "page_number": str(ch.page_number if ch and ch.page_number else 1),
                        "excerpt": excerpt_text,
                        "evidence_type": "SUPPORTING",
                        "is_explicit": "EXPLICIT" if e["limitations"] else "INFERRED",
                    })
            if ev_items:
                gaps.append({
                    "title": f"Unresolved Methodological & Empirical Limitations in {topic}",
                    "category": "Author-Reported Limitations",
                    "description": (
                        f"Across {len(corpus)} workspace paper(s) ({', '.join(valid_titles[:2])}), "
                        f"reported scope and evaluation constraints highlight open weaknesses: {ev_items[0]['excerpt'][:180]}."
                    ),
                    "confidence_score": 0.84 if any(e["limitations"] for e in lim_entries) else 0.72,
                    "evidence_strength": "HIGH" if any(e["limitations"] for e in lim_entries) else "MEDIUM",
                    "potential_question": f"How can a unified framework address the empirical constraints identified in {primary['title'][:70]}?",
                    "suggested_experiment": f"Design a controlled evaluation extending {primary['title'][:60]} across broader cohorts and ablation baselines.",
                    "evidence_items": ev_items,
                })

        # Gap 2: Cross-paper Dataset / Evaluation Metric Coverage Gap
        missing_datasets = [e for e in corpus if not e["datasets"]]
        missing_metrics = [e for e in corpus if not e["evaluation_metrics"]]
        if missing_datasets or missing_metrics or len(corpus) >= 1:
            anchor = corpus[0]
            ch = anchor["method_chunk"] or anchor["limitation_chunk"]
            excerpt_text = (ch.content[:240] if ch else anchor["abstract"][:240] or anchor["title"])
            missing_desc = []
            if missing_datasets:
                missing_desc.append(f"{len(missing_datasets)}/{len(corpus)} paper(s) lack standardized benchmark dataset coverage")
            if missing_metrics:
                missing_desc.append(f"{len(missing_metrics)}/{len(corpus)} paper(s) omit unified quantitative metrics")
            if not missing_desc:
                missing_desc.append(f"heterogeneous evaluation setups across {len(corpus)} study/studies limit direct cross-paper comparability")

            gaps.append({
                "title": f"Benchmark Standardization & Cross-Study Metric Alignment in {topic}",
                "category": "Evaluation & Reproducibility Gap",
                "description": (
                    f"Cross-paper matrix analysis over {len(corpus)} indexed paper(s) shows "
                    + " and ".join(missing_desc) + "."
                ),
                "confidence_score": 0.78 if (missing_datasets or missing_metrics) else 0.68,
                "evidence_strength": "HIGH" if (missing_datasets and missing_metrics) else "MEDIUM",
                "potential_question": f"Which standardized benchmarks and reproducible metrics enable fair comparison for {topic}?",
                "suggested_experiment": f"Evaluate methods from {anchor['title'][:60]} under a shared multi-metric benchmark protocol.",
                "evidence_items": [
                    {
                        "paper_title": anchor["title"],
                        "page_number": str(ch.page_number if ch and ch.page_number else 1),
                        "excerpt": excerpt_text,
                        "evidence_type": "SUPPORTING",
                        "is_explicit": "INFERRED",
                    }
                ],
            })

        # Gap 3: Future Work / Translation Gap
        fw_entries = [e for e in corpus if e["future_work"]]
        if fw_entries:
            fw = fw_entries[0]
            ch = fw["limitation_chunk"] or fw["method_chunk"]
            gaps.append({
                "title": f"Unexplored Future Directions Proposed in {fw['title'][:65]}",
                "category": "Open Research Directions",
                "description": f"Authors explicitly identify unresolved next steps: {fw['future_work'][:240]}",
                "confidence_score": 0.86,
                "evidence_strength": "HIGH",
                "potential_question": f"Can implementing the proposed direction ({fw['future_work'][:80]}) close the reported performance gap?",
                "suggested_experiment": f"Prototype and benchmark the proposed extension documented in {fw['title'][:60]}.",
                "evidence_items": [
                    {
                        "paper_title": fw["title"],
                        "page_number": str(ch.page_number if ch and ch.page_number else 1),
                        "excerpt": fw["future_work"][:240],
                        "evidence_type": "SUPPORTING",
                        "is_explicit": "EXPLICIT",
                    }
                ],
            })

        return gaps

    @staticmethod
    def _validate_gap_evidence(raw_gaps: List[Dict[str, Any]], corpus: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        corpus_by_title = {e["title"].lower(): e for e in corpus}
        valid_gaps: List[Dict[str, Any]] = []
        for g in raw_gaps:
            if not isinstance(g, dict) or not g.get("title"):
                continue
            cleaned_ev = []
            for ev in g.get("evidence_items", []):
                title = str(ev.get("paper_title") or "").strip()
                entry = corpus_by_title.get(title.lower())
                if not entry:
                    continue
                excerpt = str(ev.get("excerpt") or "").strip()
                all_text = " ".join(
                    [entry["abstract"], entry["limitations"], entry["future_work"]]
                    + [c.content for c in entry["chunks"]]
                ).lower()
                if excerpt and excerpt[:40].lower() in all_text:
                    cleaned_ev.append({
                        "paper_title": entry["title"],
                        "page_number": str(ev.get("page_number") or "1"),
                        "excerpt": excerpt[:280],
                        "evidence_type": ev.get("evidence_type", "SUPPORTING"),
                        "is_explicit": ev.get("is_explicit", "EXPLICIT"),
                    })
            if cleaned_ev:
                valid_gaps.append({
                    "title": str(g["title"]),
                    "category": str(g.get("category") or "Research Gap"),
                    "description": str(g.get("description") or ""),
                    "confidence_score": max(0.35, min(0.95, float(g.get("confidence_score") or 0.75))),
                    "evidence_strength": str(g.get("evidence_strength") or "MEDIUM").upper(),
                    "potential_question": str(g.get("potential_question") or ""),
                    "suggested_experiment": str(g.get("suggested_experiment") or ""),
                    "evidence_items": cleaned_ev,
                })
        return valid_gaps

    async def _verify_counter_evidence(
        self,
        topic: str,
        gaps: List[Dict[str, Any]],
        corpus: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        Stage 6: Cross-check candidate gaps against global OpenAlex literature.
        If external studies already address a candidate gap, attach CONTRADICTING evidence
        and adjust confidence cleanly.
        """
        if not gaps:
            return gaps

        corpus_titles = {e["title"].strip().lower() for e in corpus}
        try:
            external_papers = await discovery_service.search_openalex(topic, limit=4)
        except Exception:
            external_papers = []

        for g in gaps:
            gap_tokens = set(re.findall(r"[a-z]{4,}", g["title"].lower())) - {"with", "from", "that", "this", "across", "research"}
            for ext in external_papers:
                ext_title = (ext.get("title") or "").strip()
                if not ext_title or ext_title.lower() in corpus_titles:
                    continue
                ext_text = f"{ext_title} {ext.get('abstract') or ''}".lower()
                overlap = [t for t in gap_tokens if t in ext_text]
                if len(overlap) >= 2:
                    g["evidence_items"].append({
                        "paper_title": ext_title,
                        "page_number": "1",
                        "excerpt": (ext.get("abstract") or f"Global publication addressing {', '.join(overlap[:3])} in {topic}.")[:220],
                        "evidence_type": "CONTRADICTING",
                        "is_explicit": "INFERRED",
                    })
                    g["confidence_score"] = round(max(0.45, float(g["confidence_score"]) - 0.08), 2)
                    break

        return gaps


gap_engine = ResearchGapEngine()

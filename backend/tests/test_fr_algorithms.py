import os
import sys
import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import fitz  # PyMuPDF
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-fr-algorithms-only-32chars")
os.environ.setdefault("DEMO_MODE", "false")
os.environ.setdefault("HF_HUB_OFFLINE", "1")

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import app  # noqa: E402
import app.main as main_module  # noqa: E402
import app.db.init_db as init_db_module  # noqa: E402
import app.db.session as db_session_module  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.rag.embeddings import embedding_service  # noqa: E402
from app.db.session import Base, get_db  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.project import Project  # noqa: E402
from app.models.paper import Paper, PaperAnalysis  # noqa: E402
from app.models.chunk import DocumentChunk  # noqa: E402
from app.models.gap import ResearchGapAnalysis, CandidateGap, GapEvidence  # noqa: E402
from app.core.security import get_password_hash, create_access_token  # noqa: E402
from app.services.paper_discovery import AcademicDiscoveryService, parse_search_query  # noqa: E402
from app.services.pdf_ingestion import pdf_ingestion_service  # noqa: E402
from app.services.gap_analysis import gap_engine  # noqa: E402
from app.services.llm_service import llm_service  # noqa: E402
from app.rag.section_detector import section_detector  # noqa: E402
from app.rag.hybrid_retriever import hybrid_retriever  # noqa: E402
from app.rag.reranker import CrossEncoderReranker  # noqa: E402
from app.rag.orchestrator import rag_orchestrator  # noqa: E402
from app.rag.citation_builder import citation_builder  # noqa: E402


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    orig_session_local = db_session_module.SessionLocal
    orig_main_session_local = main_module.SessionLocal
    orig_engine = db_session_module.engine
    orig_init_engine = init_db_module.engine
    orig_db_url = settings.DATABASE_URL
    orig_emb_model = embedding_service._model

    db_session_module.SessionLocal = TestingSessionLocal
    main_module.SessionLocal = TestingSessionLocal
    db_session_module.engine = engine
    init_db_module.engine = engine
    settings.DATABASE_URL = "sqlite://"
    embedding_service._model = False

    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        db_session_module.SessionLocal = orig_session_local
        main_module.SessionLocal = orig_main_session_local
        db_session_module.engine = orig_engine
        init_db_module.engine = orig_init_engine
        settings.DATABASE_URL = orig_db_url
        embedding_service._model = orig_emb_model


@pytest.fixture()
def api_client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def _create_user_and_token(db_session, email="fr_user@example.com", role="researcher"):
    user = User(
        email=email,
        username=email.split("@")[0],
        role=role,
        full_name="FR Test Researcher",
        hashed_password=get_password_hash("StrongPass123!"),
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    token = create_access_token(subject=user.id)
    return user, {"Authorization": f"Bearer {token}"}


def _build_academic_pdf_bytes() -> bytes:
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Clinical Transformer Diagnostics", fontsize=16)
    p1.insert_text((72, 110), "Abstract", fontsize=13)
    p1.insert_text(
        (72, 130),
        "We evaluate ClinicalBERT on PubMedQA achieving 88.4% accuracy across 500 clinical notes.",
        fontsize=10,
    )
    p1.insert_text((72, 170), "1. Introduction", fontsize=13)
    p1.insert_text(
        (72, 190),
        "Electronic health records require high-precision retrieval without hallucinated citations.",
        fontsize=10,
    )
    p1.insert_text((72, 230), "2. Methodology", fontsize=13)
    p1.insert_text(
        (72, 250),
        "Our pipeline combines dense BGE embeddings with BM25Okapi lexical scoring and RRF fusion.",
        fontsize=10,
    )

    p2 = doc.new_page()
    p2.insert_text((72, 72), "3. Results", fontsize=13)
    p2.insert_text(
        (72, 92),
        "Hybrid retrieval improved MRR@10 by 14.2% compared to single-path dense search.",
        fontsize=10,
    )
    p2.insert_text((72, 132), "4. Limitations", fontsize=13)
    p2.insert_text(
        (72, 152),
        "Evaluation was limited to English discharge summaries without multi-hospital ICU validation.",
        fontsize=10,
    )
    p2.insert_text((72, 192), "References", fontsize=13)
    p2.insert_text((72, 212), "[1] Vaswani et al. Attention Is All You Need. NeurIPS 2017.", fontsize=9)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


# ---------------------------------------------------------------------------
# FR-01: Multi-Source Literature Ingestion (Query Parser, PubMed, DOI Dedup)
# ---------------------------------------------------------------------------
def test_fr01_query_parser_pubmed_and_doi_deduplication(api_client, db_session):
    assert parse_search_query("give me  a 5 health care") == ("health care", 5)
    assert parse_search_query("5G network slicing", 10) == ("5G network slicing", 10)
    assert parse_search_query("Vision Transformers 2024", 10) == ("Vision Transformers 2024", 10)

    # Mock NCBI PubMed E-utilities HTTP calls
    mock_esearch = MagicMock(status_code=200)
    mock_esearch.json.return_value = {"esearchresult": {"idlist": ["39001234"]}}
    mock_esummary = MagicMock(status_code=200)
    mock_esummary.json.return_value = {
        "result": {
            "39001234": {
                "title": "PubMed Clinical Retrieval Study",
                "authors": [{"name": "A. Sharma"}],
                "pubdate": "2025 Jan",
                "fulljournalname": "Journal of Biomedical Informatics",
                "articleids": [{"idtype": "doi", "value": "10.1016/j.jbi.2025.1001"}],
            }
        }
    }

    svc = AcademicDiscoveryService()
    with patch("httpx.AsyncClient") as mock_client_cls:
        client_inst = AsyncMock()
        client_inst.get = AsyncMock(side_effect=[mock_esearch, mock_esummary])
        mock_client_cls.return_value.__aenter__.return_value = client_inst

        pubmed_results = asyncio.run(svc.search_all("give me 1 clinical retrieval", limit=10, source="pubmed"))

    assert len(pubmed_results) == 1
    assert pubmed_results[0]["title"] == "PubMed Clinical Retrieval Study"
    assert pubmed_results[0]["doi"] == "10.1016/j.jbi.2025.1001"
    assert pubmed_results[0]["year"] == 2025
    assert pubmed_results[0]["source"] == "PubMed (NCBI)"

    # Verify DOI deduplication in /papers/batch-process within a project
    user, headers = _create_user_and_token(db_session)
    proj = Project(title="PubMed Proj", research_topic="Healthcare", user_id=user.id)
    db_session.add(proj)
    db_session.commit()
    db_session.refresh(proj)

    batch_payload = {
        "project_id": proj.id,
        "papers": [
            {
                "title": "PubMed Clinical Retrieval Study",
                "doi": "10.1016/j.jbi.2025.1001",
                "abstract": "Clinical retrieval benchmark paper.",
                "authors": ["A. Sharma"],
                "year": 2025,
                "is_open_access": False,
            },
            {
                "title": "PubMed Clinical Retrieval Study (Updated Title)",
                "doi": "10.1016/j.jbi.2025.1001",
                "abstract": "Duplicate DOI should deduplicate inside same project.",
                "authors": ["A. Sharma"],
                "year": 2025,
                "is_open_access": False,
            },
        ],
    }
    r1 = api_client.post("/api/v1/papers/batch-process", json=batch_payload, headers=headers)
    assert r1.status_code == 200
    saved_papers = db_session.query(Paper).filter(Paper.project_id == proj.id).all()
    assert len(saved_papers) == 1


# ---------------------------------------------------------------------------
# FR-02: Structural Academic Layout Segmentation & Bounding Boxes
# ---------------------------------------------------------------------------
def test_fr02_layout_segmentation_preserves_sections_and_bboxes():
    pdf_bytes = _build_academic_pdf_bytes()
    parsed = section_detector.parse_pdf(pdf_bytes)

    assert "Abstract" in parsed["sections_map"]
    assert "Methodology" in parsed["sections_map"]
    assert "Results" in parsed["sections_map"]
    assert "Limitations" in parsed["sections_map"]
    assert "References" in parsed["sections_map"]

    first_seg = parsed["pages"][0]["segments"][0]
    assert isinstance(first_seg.get("bbox"), list)
    assert len(first_seg["bbox"]) == 4

    chunks = pdf_ingestion_service.chunk_paper_pages("p1", "proj1", parsed["pages"])
    assert len(chunks) >= 4
    assert all("bbox" in c["chunk_metadata"] for c in chunks)


# ---------------------------------------------------------------------------
# FR-03 & FR-04: Dual-Path Hybrid RAG + Cross-Encoder Relevance Re-Ranking
# ---------------------------------------------------------------------------
def test_fr03_fr04_hybrid_rrf_and_cross_encoder_reranking(db_session):
    # Verify exact RRF k=60 formula
    dense = [{"id": "c1", "content": "a"}, {"id": "c2", "content": "b"}]
    sparse = [{"id": "c2", "content": "b"}, {"id": "c3", "content": "c"}]
    fused = hybrid_retriever.reciprocal_rank_fusion(dense, sparse, rrf_k=60, top_k=3)
    assert fused[0]["id"] == "c2"
    assert pytest.approx(fused[0]["rrf_score"], rel=1e-6) == (1 / 62 + 1 / 61)

    # Verify CrossEncoderReranker uses CrossEncoder pairwise scores when model is loaded
    mock_ce = MagicMock()
    mock_ce.predict.return_value = [0.12, 0.94]
    local_reranker = CrossEncoderReranker()
    local_reranker._model = mock_ce
    reranked = local_reranker.rerank(
        "ICU clinical validation",
        [
            {"id": "low", "content": "Generic background introduction text."},
            {"id": "high", "content": "ICU clinical validation across hospital cohorts."},
        ],
        top_k=2,
    )
    assert reranked[0]["id"] == "high"
    assert reranked[0]["reranker_mode"] == "cross_encoder"
    assert reranked[0]["rerank_score"] == pytest.approx(0.94)

    # Verify RAGOrchestrator invokes reranker end-to-end on project-scoped chunks
    user, _ = _create_user_and_token(db_session, email="rag_fr04@example.com")
    proj = Project(title="FR04 Proj", research_topic="Medical AI", user_id=user.id)
    db_session.add(proj)
    db_session.commit()
    db_session.refresh(proj)

    paper = Paper(project_id=proj.id, title="ClinicalBERT Diagnostics", year=2025, ingestion_status="INDEXED")
    db_session.add(paper)
    db_session.commit()
    db_session.refresh(paper)

    from app.rag.embeddings import embedding_service
    passages = [
        "General hospital administration workflow overview without model metrics.",
        "ClinicalBERT evaluation achieved 88.4% accuracy on PubMedQA benchmark.",
    ]
    embs = embedding_service.embed_documents(passages)
    for idx, (txt, emb) in enumerate(zip(passages, embs)):
        db_session.add(
            DocumentChunk(
                paper_id=paper.id,
                project_id=proj.id,
                chunk_index=idx,
                content=txt,
                section_name="Results" if idx == 1 else "Introduction",
                page_number=idx + 1,
                embedding=emb,
            )
        )
    db_session.commit()

    hits = rag_orchestrator.retrieve_context(
        db=db_session,
        project_id=proj.id,
        query="What accuracy did ClinicalBERT achieve on PubMedQA?",
        strategy="hybrid",
        top_k=2,
        use_reranker=True,
    )
    assert len(hits) == 2
    assert "ClinicalBERT" in hits[0]["content"]
    assert "rerank_score" in hits[0]


# ---------------------------------------------------------------------------
# FR-05: Verifiable Citation Anchoring & Insufficient Evidence Flagging
# ---------------------------------------------------------------------------
def test_fr05_citation_anchoring_and_insufficient_evidence_flag():
    chunks = [
        {
            "id": "c1",
            "paper_id": "p1",
            "page_number": 4,
            "section_name": "Results",
            "content": "Hybrid retrieval improved MRR@10 by 14.2% over dense search.",
            "dense_score": 0.05,
            "sparse_score": 0.0,
            "paper": {"id": "p1", "title": "Clinical Transformer Diagnostics", "year": 2025, "doi": "10.1000/ctd"},
        }
    ]
    cits = citation_builder.build_citations(chunks)
    assert len(cits) == 1
    assert cits[0]["title"] == "Clinical Transformer Diagnostics"
    assert cits[0]["year"] == 2025
    assert cits[0]["doi"] == "10.1000/ctd"
    assert cits[0]["page_number"] == 4

    # When query is unrelated & no cloud LLM is configured, flag insufficient evidence
    with patch.object(llm_service, "openai_api_key", None), \
         patch.object(llm_service, "gemini_api_key", None), \
         patch.object(llm_service, "groq_api_key", None):
        unproven = asyncio.run(
            llm_service.generate_grounded_answer(
                query="What quantum superconducting qubits temperature is reported?",
                retrieved_passages=chunks,
                provider_override="openai",
            )
        )
    assert unproven["insufficient_evidence"] is True
    assert "could not find direct evidence" in unproven["answer"].lower()


# ---------------------------------------------------------------------------
# FR-06: 9-Stage Gap Discovery & Novelty Rating (Real DB + Global Cross-Check)
# ---------------------------------------------------------------------------
def test_fr06_real_gap_discovery_and_novelty_rating(api_client, db_session):
    user, headers = _create_user_and_token(db_session, email="fr06@example.com")
    proj = Project(title="FR06 Gap Project", research_topic="Clinical RAG", user_id=user.id)
    db_session.add(proj)
    db_session.commit()
    db_session.refresh(proj)

    paper = Paper(
        project_id=proj.id,
        title="Clinical Transformer Diagnostics",
        year=2025,
        abstract="We evaluate ClinicalBERT on PubMedQA.",
        ingestion_status="INDEXED",
    )
    db_session.add(paper)
    db_session.commit()
    db_session.refresh(paper)

    from app.rag.embeddings import embedding_service
    lim_text = "Evaluation was limited to English discharge summaries without multi-hospital ICU validation."
    emb = embedding_service.embed_documents([lim_text])[0]
    db_session.add(
        DocumentChunk(
            paper_id=paper.id,
            project_id=proj.id,
            chunk_index=0,
            content=lim_text,
            section_name="Limitations",
            page_number=2,
            embedding=emb,
        )
    )
    db_session.add(
        PaperAnalysis(
            paper_id=paper.id,
            project_id=proj.id,
            status="COMPLETED",
            version_number=1,
            is_active=True,
            provider_used="mock",
            model_used="mock",
            extraction_data={
                "limitations": {
                    "status": "found",
                    "summary": "Lacks multi-hospital ICU validation and non-English cohorts.",
                    "items": ["No multi-hospital ICU validation"],
                    "confidence": 0.9,
                    "evidence": [],
                },
                "future_work": {
                    "status": "found",
                    "summary": "Validate cross-hospital generalization across multilingual ICU datasets.",
                    "items": ["Multilingual ICU evaluation"],
                    "confidence": 0.88,
                    "evidence": [],
                },
            },
        )
    )
    analysis = ResearchGapAnalysis(project_id=proj.id, topic="Clinical RAG", status="RUNNING", progress=0.1)
    db_session.add(analysis)
    db_session.commit()
    db_session.refresh(analysis)

    # Mock OpenAlex counter-evidence so Stage 6 attaches real CONTRADICTING check deterministically
    with patch(
        "app.services.paper_discovery.discovery_service.search_openalex",
        new=AsyncMock(return_value=[
            {
                "title": "Multilingual ICU Clinical Validation Benchmark",
                "abstract": "Evaluates empirical methodological generalization across multi-hospital ICU clinical cohorts.",
                "year": 2025,
            }
        ]),
    ), patch.object(llm_service, "openai_api_key", None), \
       patch.object(llm_service, "gemini_api_key", None), \
       patch.object(llm_service, "groq_api_key", None):
        asyncio.run(gap_engine.run_analysis(db=db_session, analysis_id=analysis.id))

    db_session.refresh(analysis)
    assert analysis.status == "COMPLETED"
    assert analysis.progress == 1.0
    gaps = db_session.query(CandidateGap).filter(CandidateGap.analysis_id == analysis.id).all()
    assert len(gaps) >= 2

    evidences = db_session.query(GapEvidence).filter(GapEvidence.candidate_gap_id.in_([g.id for g in gaps])).all()
    assert any(ev.paper_title == "Clinical Transformer Diagnostics" for ev in evidences)
    assert not any("NDA restrictions" in ev.excerpt for ev in evidences)

    # Test /novelty/check with real project chunks + mocked global OpenAlex prior art
    with patch(
        "app.services.paper_discovery.discovery_service.search_openalex",
        new=AsyncMock(return_value=[]),
    ), patch.object(llm_service, "openai_api_key", None), \
       patch.object(llm_service, "gemini_api_key", None), \
       patch.object(llm_service, "groq_api_key", None):
        nov_resp = api_client.post(
            "/api/v1/novelty/check",
            json={
                "project_id": proj.id,
                "proposed_title": "Multilingual ICU Validation for Clinical RAG",
                "proposed_abstract": "We validate cross-hospital ICU generalization across multilingual clinical discharge summaries.",
                "proposed_methodology": "Cross-encoder reranked hybrid RAG with multi-center ICU cohorts.",
            },
            headers=headers,
        )
    assert nov_resp.status_code == 200
    nov_data = nov_resp.json()
    assert 5 <= nov_data["novelty_score"] <= 95
    assert nov_data["closest_prior_art"][0]["paper_title"] == "Clinical Transformer Diagnostics"
    assert all(m["paper_title"] != "Attention-Driven Multimodal Architectures" for m in nov_data["closest_prior_art"])


def test_delete_paper_multilingual_chat_and_ssl_retry(api_client, db_session):
    from sqlalchemy.exc import OperationalError
    from app.models.paper import PaperSection
    from app.rag.embeddings import embedding_service

    owner, owner_headers = _create_user_and_token(db_session, email="del_owner@example.com")
    other, other_headers = _create_user_and_token(db_session, email="del_other@example.com")

    proj = Project(title="Health Workspace", research_topic="Healthcare", user_id=owner.id)
    db_session.add(proj)
    db_session.commit()
    db_session.refresh(proj)

    paper = Paper(
        project_id=proj.id,
        title="ClinicalBERT Healthcare Diagnostics",
        year=2025,
        abstract="ClinicalBERT achieves 88.4% accuracy on PubMedQA.",
        ingestion_status="INDEXED",
    )
    db_session.add(paper)
    db_session.commit()
    db_session.refresh(paper)

    chunk_txt = "ClinicalBERT achieves 88.4% accuracy on PubMedQA clinical notes."
    db_session.add(PaperSection(paper_id=paper.id, section_name="Abstract", content=chunk_txt))
    db_session.add(
        DocumentChunk(
            paper_id=paper.id,
            project_id=proj.id,
            chunk_index=0,
            content=chunk_txt,
            section_name="Abstract",
            page_number=1,
            embedding=embedding_service.embed_documents([chunk_txt])[0],
        )
    )
    db_session.commit()

    # 1. Multilingual Hinglish language-switch prompt should reply in Hinglish + list saved papers
    with patch.object(llm_service, "openai_api_key", None), \
         patch.object(llm_service, "gemini_api_key", None), \
         patch.object(llm_service, "groq_api_key", None):
        lang_resp = api_client.post(
            "/api/v1/chat",
            json={"project_id": proj.id, "message": "hindime baat kr ujse", "strategy": "hybrid"},
            headers=owner_headers,
        )
        assert lang_resp.status_code == 200
        lang_body = lang_resp.json()["content"]
        assert "hinglish" in lang_body.lower()
        assert "ClinicalBERT Healthcare Diagnostics" in lang_body

        # 2. Out-of-scope question should return short insufficient reply + reference saved papers
        oos_resp = api_client.post(
            "/api/v1/chat",
            json={"project_id": proj.id, "message": "quantum superconducting spacecraft propulsion", "strategy": "hybrid"},
            headers=owner_headers,
        )
        assert oos_resp.status_code == 200
        oos_body = oos_resp.json()["content"]
        assert "ClinicalBERT Healthcare Diagnostics" in oos_body
        assert oos_resp.json()["citations"] == []

    # 3. SSL retry helper recovers cleanly from transient OperationalError
    attempts = {"count": 0}

    def flaky_db_op(session):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise OperationalError("UPDATE ...", {}, Exception("SSL connection has been closed unexpectedly"))
        return "recovered"

    assert gap_engine._exec_with_ssl_retry(db_session, flaky_db_op) == "recovered"
    assert attempts["count"] == 2

    # 4. Cross-tenant delete is blocked (404), owner delete removes Paper + Chunks + Sections permanently
    forbidden_del = api_client.delete(f"/api/v1/papers/{paper.id}", headers=other_headers)
    assert forbidden_del.status_code == 404

    ok_del = api_client.delete(f"/api/v1/papers/{paper.id}", headers=owner_headers)
    assert ok_del.status_code == 200
    assert ok_del.json()["deleted_chunks"] == 1
    assert db_session.query(Paper).filter(Paper.id == paper.id).first() is None
    assert db_session.query(DocumentChunk).filter(DocumentChunk.paper_id == paper.id).count() == 0
    assert db_session.query(PaperSection).filter(PaperSection.paper_id == paper.id).count() == 0


def test_compare_rank_top_n_and_report_included_papers(api_client, db_session):
    """
    Verify /compare/rank compares all user database papers by methodology, citations,
    goal alignment, and 5 academic rules, returns exact Top-N, enforces tenant isolation,
    and ReportService stores included_papers provenance in metadata_json.
    """
    from app.models.user import User
    from app.models.project import Project
    from app.models.paper import Paper
    from app.core.security import get_password_hash, create_access_token
    from app.services.report_service import report_service

    owner = User(
        id="cmp-owner-1",
        email="cmpowner@example.com",
        username="cmpowner",
        full_name="Compare Owner",
        hashed_password=get_password_hash("Pass123!@#"),
        role="researcher",
        is_active=True,
    )
    stranger = User(
        id="cmp-stranger-2",
        email="cmpstranger@example.com",
        username="cmpstranger",
        full_name="Compare Stranger",
        hashed_password=get_password_hash("Pass123!@#"),
        role="researcher",
        is_active=True,
    )
    db_session.add_all([owner, stranger])
    db_session.flush()

    proj1 = Project(
        id="cmp-proj-1",
        user_id=owner.id,
        title="Diabetes ML Study",
        research_topic="Early Type 2 Diabetes Prediction",
        primary_question="Which ML ensemble works best on clinical cohorts?",
    )
    proj2 = Project(
        id="cmp-proj-2",
        user_id=owner.id,
        title="Secondary Clinical Cohort",
        research_topic="Metabolic Risk Forecasting",
    )
    stranger_proj = Project(
        id="cmp-proj-stranger",
        user_id=stranger.id,
        title="Stranger Private Workspace",
        research_topic="Private Secret Topic",
    )
    db_session.add_all([proj1, proj2, stranger_proj])
    db_session.flush()

    strong_paper = Paper(
        id="cmp-paper-strong",
        project_id=proj1.id,
        title="XGBoost and Transformer Fusion for Early Type 2 Diabetes Risk Prediction",
        abstract="Comprehensive evaluation of Type 2 diabetes prediction across multi-hospital clinical cohorts with calibration metrics.",
        authors=["Dr. A. Rao", "Dr. B. Verma"],
        year=2025,
        venue="IEEE Journal of Biomedical and Health Informatics",
        doi="10.1109/jbhi.2025.001",
        citation_count=85,
        is_open_access=True,
        ingestion_status="INDEXED",
        extracted_findings={
            "methodology": "Gradient Boosted Trees fused with tabular attention encoder and 5-fold stratified CV",
            "dataset": "UK Biobank + PIMA Indian Diabetes Cohort",
            "evaluation_metrics": "AUROC 0.94, F1 0.91",
            "results": "Outperformed logistic regression baseline by +11% AUROC",
            "limitations": "Evaluated primarily on retrospective cohorts without prospective RCT validation",
            "future_work": "Prospective multi-center validation",
        },
    )
    mid_paper = Paper(
        id="cmp-paper-mid",
        project_id=proj2.id,
        title="Baseline Logistic Model for Metabolic Screening",
        abstract="Initial baseline screening evaluation using standard clinical markers.",
        authors=["Dr. C. Patel"],
        year=2023,
        venue="Clinical Screening Letters",
        citation_count=12,
        ingestion_status="INDEXED",
        extracted_findings={"methodology": "Logistic regression"},
    )
    weak_paper = Paper(
        id="cmp-paper-weak",
        project_id=proj1.id,
        title="Unverified Draft Note",
        abstract="Short note.",
        authors=[],
        year=2018,
        citation_count=0,
        ingestion_status="PENDING",
    )
    stranger_paper = Paper(
        id="cmp-paper-stranger",
        project_id=stranger_proj.id,
        title="Stranger Secret Paper",
        abstract="Should never leak to owner",
        authors=["Stranger"],
        year=2025,
        citation_count=999,
    )
    db_session.add_all([strong_paper, mid_paper, weak_paper, stranger_paper])
    db_session.commit()

    owner_headers = {"Authorization": f"Bearer {create_access_token(owner.id)}"}

    # Request Top 2 across entire owner database
    resp = api_client.post(
        "/api/v1/compare/rank",
        json={
            "project_id": None,
            "top_n": 2,
            "research_goal": "Type 2 diabetes risk prediction with machine learning",
            "focus_mode": "balanced",
        },
        headers=owner_headers,
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["total_papers_evaluated"] == 3
    assert len(payload["top_papers"]) == 2
    assert len(payload["all_ranked_papers"]) == 3
    assert payload["top_papers"][0]["paper_id"] == strong_paper.id
    assert payload["top_papers"][0]["rank"] == 1
    assert "DOI Verified" in payload["top_papers"][0]["academic_rules_passed"]
    assert all(p["paper_id"] != stranger_paper.id for p in payload["all_ranked_papers"])

    # Verify ReportService persists included_papers provenance
    report = report_service.generate_report(
        db=db_session,
        project_id=proj1.id,
        title="Diabetes ML — Literature Review",
    )
    assert report.metadata_json["project_title"] == proj1.title
    assert report.metadata_json["paper_count"] == 2
    included_titles = [p["title"] for p in report.metadata_json["included_papers"]]
    assert strong_paper.title in included_titles
    assert weak_paper.title in included_titles


def test_versionrag_methodology_section_and_real_pdf_figure_extraction(api_client, db_session):
    """
    Verify on real PDF (2510.08109v2.pdf - VersionRAG):
    1. SectionDetector identifies 'Methodology' cleanly at Pages 4-5 (4 VersionRAG / 4.1 Indexing Pipeline).
    2. Hinglish methodology query ('isme methodology kya he') resolves target_sections=['Methodology', ...]
       and retrieves Pages 4-5 ahead of Appendix Experimental Setup pages (18, 23).
    3. Named paper resolution + real graph/figure extraction returns genuine PNG crops
       with paper title, page number, and caption via /papers/{id}/figures and /chat.
    """
    import asyncio
    from pathlib import Path
    from app.models.user import User
    from app.models.project import Project
    from app.models.paper import Paper
    from app.models.chunk import DocumentChunk
    from app.core.security import get_password_hash, create_access_token
    from app.rag.section_detector import section_detector
    from app.rag.query_intelligence import query_planner
    from app.rag.orchestrator import rag_orchestrator
    from app.api.routes.chat import _resolve_named_papers_from_query

    pdf_path = Path(r"d:\minor3.0\docs\2510.08109v2.pdf")
    assert pdf_path.exists(), f"Reference PDF missing at {pdf_path}"
    pdf_bytes = pdf_path.read_bytes()

    # 1. SectionDetector detects Methodology on Pages 4-5
    parsed = section_detector.parse_pdf(pdf_bytes)
    assert "Methodology" in parsed["sections_map"]
    meth_bounds = parsed["section_bounds"]["Methodology"]
    assert meth_bounds["start_page"] <= 4
    assert meth_bounds["end_page"] >= 5

    # 2. Setup owner, workspace, VersionRAG paper + distractor paper + Methodology vs Appendix chunks
    user = User(
        id="vrag-user-1",
        email="vrag@example.com",
        username="vraguser",
        full_name="VersionRAG Tester",
        hashed_password=get_password_hash("Pass123!@#"),
        role="researcher",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()

    proj = Project(
        id="vrag-proj-1",
        user_id=user.id,
        title="VersionRAG Verification",
        research_topic="Version-Aware RAG",
    )
    db_session.add(proj)
    db_session.flush()

    vrag_paper = Paper(
        id="vrag-paper-1",
        project_id=proj.id,
        title="VersionRAG: Version-Aware Retrieval-Augmented Generation for Evolving Documents",
        local_file_path=str(pdf_path),
        ingestion_status="INDEXED",
        year=2025,
    )
    other_paper = Paper(
        id="other-paper-2",
        project_id=proj.id,
        title="ClinicalBERT Healthcare Diagnostics",
        ingestion_status="INDEXED",
        year=2024,
    )
    db_session.add_all([vrag_paper, other_paper])
    db_session.flush()

    db_session.add_all([
        DocumentChunk(
            id="vrag-chunk-p4",
            paper_id=vrag_paper.id,
            project_id=proj.id,
            chunk_index=0,
            page_number=4,
            section_name="Methodology",
            content=(
                "4 VersionRAG. VersionRAG models a corpus as a typed hierarchical graph G=(N,E) with "
                "five node types (Category, Document, Version, Content, Change). 4.1 Indexing Pipeline "
                "runs attribute extraction, clustering, graph construction, chunk embedding, and DeepDiff change extraction."
            ),
            chunk_metadata={"original_section": "4.1 Indexing Pipeline", "normalized_section": "Methodology"},
        ),
        DocumentChunk(
            id="vrag-chunk-p18",
            paper_id=vrag_paper.id,
            project_id=proj.id,
            chunk_index=1,
            page_number=18,
            section_name="Experimental Setup",
            content="Table 10: Index-time LLM tokens. B.8 Prompts: VersionRAG issues five prompts with no fine-tuning.",
            chunk_metadata={"original_section": "B.8 Prompts", "normalized_section": "Experimental Setup"},
        ),
        DocumentChunk(
            id="vrag-chunk-p23",
            paper_id=vrag_paper.id,
            project_id=proj.id,
            chunk_index=2,
            page_number=23,
            section_name="Experimental Setup",
            content="Table 13 lists OpenAI and OpenRouter endpoints. Table 14 lists Neo4j and Qdrant.",
            chunk_metadata={"original_section": "Table 13/14", "normalized_section": "Experimental Setup"},
        ),
    ])
    db_session.commit()

    # Hinglish methodology query resolves target_sections and ranks Page 4 Methodology chunk first
    plan = asyncio.run(query_planner.plan("VersionRAG isme methodology kya he"))
    assert "Methodology" in plan.target_sections

    matched_papers, resolved_ids, auto_filtered = _resolve_named_papers_from_query(
        db_session, proj.id, "2510.08109v2 VersionRAG me methodology aur graph dikhao"
    )
    assert auto_filtered is True
    assert resolved_ids == [vrag_paper.id]

    retrieved = rag_orchestrator.retrieve_context(
        db=db_session,
        project_id=proj.id,
        query=plan.normalized_query,
        paper_ids=resolved_ids,
        strategy="hybrid",
        top_k=3,
        use_reranker=True,
        target_sections=plan.target_sections,
    )
    assert retrieved[0]["page_number"] == 4
    assert retrieved[0]["section_name"] == "Methodology"

    # 3. Direct /papers/{id}/figures endpoint + DB persistence + Chat graph extraction
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    fig_resp = api_client.get(f"/api/v1/papers/{vrag_paper.id}/figures?q=Figure%202", headers=headers)
    assert fig_resp.status_code == 200
    fig_data = fig_resp.json()
    assert fig_data["count"] >= 1
    assert fig_data["figures"][0]["figure_label"] == "Figure 2"
    assert fig_data["figures"][0]["page_number"] == 4
    assert fig_data["figures"][0]["location_label"]
    assert fig_data["figures"][0]["image_data_url"].startswith("data:image/png;base64,")

    # Verify figures are persisted into PaperFigure DB table and survive ephemeral disk loss
    from app.models.paper import PaperFigure
    db_figs = db_session.query(PaperFigure).filter(PaperFigure.paper_id == vrag_paper.id).all()
    assert len(db_figs) >= 2
    vrag_paper.local_file_path = "/tmp/nonexistent_ephemeral_wiped.pdf"
    db_session.commit()

    fig_cached_resp = api_client.get(f"/api/v1/papers/{vrag_paper.id}/figures?q=Figure%203", headers=headers)
    assert fig_cached_resp.status_code == 200
    fig_cached = fig_cached_resp.json()
    assert fig_cached["count"] >= 1
    assert fig_cached["figures"][0]["figure_label"] == "Figure 3"
    assert fig_cached["figures"][0]["page_number"] == 5
    assert fig_cached["figures"][0]["image_data_url"].startswith("data:image/png;base64,")

    chat_resp = api_client.post(
        "/api/v1/chat",
        json={
            "project_id": proj.id,
            "message": "2510.08109v2 paper me koi graph hai kya? Figure 3 dikhao",
        },
        headers=headers,
    )
    assert chat_resp.status_code == 200
    chat_body = chat_resp.json()
    assert len(chat_body.get("figures", [])) >= 1
    first_fig = chat_body["figures"][0]
    assert first_fig["paper_title"] == vrag_paper.title
    assert first_fig["page_number"] == 5
    assert first_fig["figure_label"] == "Figure 3"
    assert first_fig["location_label"]
    assert first_fig["image_data_url"].startswith("data:image/png;base64,")

    # Citations should be anchored on true figure page (Page 5) and carry rich metadata
    cits = chat_body.get("citations") or []
    assert len(cits) >= 1
    assert cits[0]["page_number"] == 5
    assert "Figure 3" in (cits[0].get("figure_labels") or [])
    assert cits[0].get("location_label")

    # Chat history endpoint preserves visual figures across reloads
    hist_resp = api_client.get(f"/api/v1/chat/project/{proj.id}/history", headers=headers)
    assert hist_resp.status_code == 200
    hist_msgs = hist_resp.json().get("messages") or []
    assistant_hist = [m for m in hist_msgs if m.get("role") == "assistant"]
    assert assistant_hist and len(assistant_hist[-1].get("figures") or []) >= 1
    assert assistant_hist[-1]["figures"][0]["image_data_url"].startswith("data:image/png;base64,")

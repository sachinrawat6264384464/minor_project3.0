import json
import uuid
import fitz
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.config import settings
from app.db import session as db_session_module
from app.db import init_db as init_db_module
from app.db.session import Base, get_db
from app.models.chunk import DocumentChunk
from app.models.paper import Paper, PaperAnalysis, PaperSection
from app.rag.embeddings import embedding_service
from app.rag.evidence_validator import evidence_validator
from app.rag.section_detector import section_detector
from app.schemas.extraction import Evidence, ExtractedField, PaperExtractionData
from app.services.extraction_service import extraction_service
from app.services.llm_service import LLMProviderError, llm_service
from app.services.pdf_ingestion import pdf_ingestion_service
import app.main as main_module


def _make_pdf_from_pages(pages_specs):
    """
    Create an in-memory multi-page PDF with explicit font sizes for layout testing.
    pages_specs: list of list of (text, fontsize) tuples
    """
    doc = fitz.open()
    for page_lines in pages_specs:
        page = doc.new_page()
        y = 72
        for text, fontsize in page_lines:
            page.insert_text((72, y), text, fontsize=fontsize)
            y += max(16, int(fontsize * 1.6))
    raw = doc.tobytes()
    doc.close()
    return raw


@pytest.fixture(scope="module")
def phase1_env():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    orig_get_db = app.dependency_overrides.get(get_db)
    orig_session_local = db_session_module.SessionLocal
    orig_main_session_local = main_module.SessionLocal
    orig_engine = db_session_module.engine
    orig_init_engine = init_db_module.engine
    orig_demo_mode = settings.DEMO_MODE
    orig_db_url = settings.DATABASE_URL
    orig_emb_model = embedding_service._model
    orig_default_provider = llm_service._default_provider
    orig_openai_key = llm_service.openai_api_key
    orig_ollama_url = llm_service.ollama_base_url

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    db_session_module.SessionLocal = TestingSessionLocal
    main_module.SessionLocal = TestingSessionLocal
    db_session_module.engine = test_engine
    init_db_module.engine = test_engine
    settings.DEMO_MODE = False
    settings.DATABASE_URL = "sqlite://"
    embedding_service._model = False
    llm_service._default_provider = "openai"
    llm_service.openai_api_key = None
    llm_service.ollama_base_url = ""

    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, TestingSessionLocal

    if orig_get_db is not None:
        app.dependency_overrides[get_db] = orig_get_db
    else:
        app.dependency_overrides.pop(get_db, None)
    db_session_module.SessionLocal = orig_session_local
    main_module.SessionLocal = orig_main_session_local
    db_session_module.engine = orig_engine
    init_db_module.engine = orig_init_engine
    settings.DEMO_MODE = orig_demo_mode
    settings.DATABASE_URL = orig_db_url
    embedding_service._model = orig_emb_model
    llm_service._default_provider = orig_default_provider
    llm_service.openai_api_key = orig_openai_key
    llm_service.ollama_base_url = orig_ollama_url
    Base.metadata.drop_all(bind=test_engine)


def _register_and_auth(client: TestClient, prefix: str):
    email = f"{prefix}_{uuid.uuid4().hex[:6]}@lab.edu"
    resp = client.post("/api/v1/auth/register", json={"email": email, "password": "SecurePass!2026"})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# =====================================================================
# 1. SECTION DETECTION TESTS
# =====================================================================

def test_section_detection_headings_aliases_and_multipage():
    pdf_bytes = _make_pdf_from_pages([
        [
            ("Abstract", 13),
            ("This study evaluates hybrid retrieval pipelines for medical NLP.", 10),
            ("1. INTRODUCTION", 13),
            ("Modern transformers struggle with domain shifts across clinical records.", 10),
            ("2.1 Proposed Method", 12),
            ("We combine dense BGE embeddings with sparse lexical matching.", 10),
        ],
        [
            ("We continue describing our multi-stage architecture on page two.", 10),
            ("Materials & Methods", 13),
            ("Experiments run on PubMedQA and BioASQ datasets.", 10),
            ("III. EXPERIMENTAL RESULTS", 13),
            ("Our system achieved 91.4% F1 score and 0.88 MRR@10.", 10),
            ("Limitations", 13),
            ("Evaluation was limited to English biomedical corpora.", 10),
            ("CONCLUSION AND FUTURE WORK", 13),
            ("Future work will incorporate multilingual clinical datasets.", 10),
            ("Appendix Z: Artifact Checklist", 13),
            ("Hardware artifact inventory tables are listed here.", 10),
        ],
    ])

    parsed = section_detector.parse_pdf(pdf_bytes)
    headings = parsed["detected_headings"]
    norm_names = [h["normalized_section"] for h in headings]

    assert "Abstract" in norm_names
    assert "Introduction" in norm_names
    assert "Methodology" in norm_names
    assert "Results" in norm_names
    assert "Limitations" in norm_names
    assert "Conclusion & Future Work" in norm_names
    assert "Unknown" in norm_names  # Appendix Z preserved as Unknown, not forced guess

    # Verify original heading preservation on multi-page chunking
    chunks = pdf_ingestion_service.chunk_paper_pages(
        paper_id="p1", project_id="proj1", pages_data=parsed["pages"]
    )
    page2_methodology = [c for c in chunks if c["page_number"] == 2 and c["section_name"] == "Methodology"]
    assert len(page2_methodology) >= 1  # Multi-page continuity from Page 1 -> Page 2
    assert any(c["chunk_metadata"].get("original_section") == "Materials & Methods" for c in chunks)


def test_section_detection_missing_headings_stays_unknown():
    pdf_bytes = _make_pdf_from_pages([
        [
            ("Plain scientific notes without any structural section headers at all.", 10),
            ("Researchers observed steady convergence over 50 training epochs on CIFAR-10.", 10),
        ]
    ])
    parsed = section_detector.parse_pdf(pdf_bytes)
    assert "Unknown" in parsed["sections_map"]
    assert parsed["detected_headings"] == []


# =====================================================================
# 2. PYDANTIC SCHEMA VALIDATION TESTS
# =====================================================================

def test_pydantic_extraction_schema_validation():
    ev = Evidence(
        quote="Achieved 91.4% F1 score on BioASQ.",
        page_number=2,
        original_section="III. EXPERIMENTAL RESULTS",
        normalized_section="Results",
        chunk_id="chk-1",
    )
    valid_field = ExtractedField(
        status="found",
        text="Achieved 91.4% F1 on BioASQ.",
        items=["BioASQ 91.4% F1"],
        evidence=[ev],
        confidence=0.88,
    )
    doc = PaperExtractionData(paper_id="paper-1", results=valid_field)
    assert doc.results.status == "found"

    # Invalid confidence (> 1.0)
    with pytest.raises(ValidationError):
        ExtractedField(status="found", text="x", evidence=[ev], confidence=1.5)

    # Invalid status
    with pytest.raises(ValidationError):
        ExtractedField(status="guessed", text="x")  # type: ignore[arg-type]

    # Invalid combination: not_found with evidence or text
    with pytest.raises(ValidationError):
        ExtractedField(status="not_found", evidence=[ev])
    with pytest.raises(ValidationError):
        ExtractedField(status="not_found", text="Fabricated summary")

    # Invalid combination: found without evidence
    with pytest.raises(ValidationError):
        ExtractedField(status="found", text="Claim with zero evidence", evidence=[])

    # Malformed JSON check in LLMService
    with pytest.raises(LLMProviderError):
        llm_service._parse_json_payload("{not valid json")
    with pytest.raises(LLMProviderError):
        llm_service._parse_json_payload('["array_not_object"]')


# =====================================================================
# 3. EVIDENCE VALIDATION (ANTI-HALLUCINATION) TESTS
# =====================================================================

def test_evidence_validator_grounding_and_rejection():
    chunks_by_id = {
        "c1": {
            "id": "c1",
            "paper_id": "paper-A",
            "page_number": 3,
            "section_name": "Dataset",
            "chunk_metadata": {"original_section": "3.1 Datasets", "normalized_section": "Dataset"},
            "content": "Experiments evaluate PubMedQA (1,000 samples) and BioASQ (2,500 pairs) datasets.",
        },
        "c2": {
            "id": "c2",
            "paper_id": "paper-A",
            "page_number": 5,
            "section_name": "Results",
            "chunk_metadata": {"original_section": "V. RESULTS", "normalized_section": "Results"},
            "content": "Our hybrid BERT-BM25 model reached 89.2% F1 score and 0.84 MRR@10.",
        },
        "other-paper-chunk": {
            "id": "other-paper-chunk",
            "paper_id": "paper-B",
            "page_number": 1,
            "section_name": "Abstract",
            "chunk_metadata": {},
            "content": "Unrelated paper content about ImageNet classification.",
        },
    }

    # Valid quote + multiple items + duplicate deduplication
    field_ok, rep_ok = evidence_validator.validate_field(
        "datasets",
        {
            "status": "found",
            "text": "Evaluated on PubMedQA and BioASQ.",
            "items": ["PubMedQA", "BioASQ", "PubMedQA"],
            "evidence": [
                {"quote": "PubMedQA (1,000 samples) and BioASQ (2,500 pairs)", "page_number": 3, "chunk_id": "c1"},
                {"quote": "PubMedQA (1,000 samples) and BioASQ (2,500 pairs)", "page_number": 3, "chunk_id": "c1"},
            ],
        },
        target_paper_id="paper-A",
        chunks_by_id=chunks_by_id,
    )
    assert field_ok.status == "found"
    assert len(field_ok.evidence) == 1
    assert field_ok.items == ["PubMedQA", "BioASQ"]
    assert field_ok.evidence[0].original_section == "3.1 Datasets"
    assert field_ok.confidence is not None and 0.6 <= field_ok.confidence <= 0.95

    # Fabricated quote -> rejected -> downgraded to not_found
    field_fab, _ = evidence_validator.validate_field(
        "limitations",
        {
            "status": "found",
            "text": "Model fails on noisy MRI scans.",
            "items": [],
            "evidence": [
                {"quote": "Completely fabricated text never written in paper.", "page_number": 3, "chunk_id": "c1"}
            ],
        },
        target_paper_id="paper-A",
        chunks_by_id=chunks_by_id,
    )
    assert field_fab.status == "not_found"
    assert field_fab.evidence == []

    # Wrong page number -> rejected
    field_bad_page, _ = evidence_validator.validate_field(
        "results",
        {
            "status": "found",
            "text": "Reached 89.2% F1",
            "evidence": [
                {"quote": "reached 89.2% F1 score", "page_number": 99, "chunk_id": "c2"}
            ],
        },
        target_paper_id="paper-A",
        chunks_by_id=chunks_by_id,
    )
    assert field_bad_page.status == "not_found"

    # Cross-paper chunk ID -> rejected
    field_cross, _ = evidence_validator.validate_field(
        "datasets",
        {
            "status": "found",
            "text": "ImageNet",
            "evidence": [
                {"quote": "ImageNet classification", "page_number": 1, "chunk_id": "other-paper-chunk"}
            ],
        },
        target_paper_id="paper-A",
        chunks_by_id=chunks_by_id,
    )
    assert field_cross.status == "not_found"

    # Unsupported numeric claim in results alongside valid quote -> downgraded to uncertain
    field_num, _ = evidence_validator.validate_field(
        "results",
        {
            "status": "found",
            "text": "Achieved 99.9% accuracy on secret split.",
            "evidence": [
                {"quote": "reached 89.2% F1 score and 0.84 MRR@10", "page_number": 5, "chunk_id": "c2"}
            ],
        },
        target_paper_id="paper-A",
        chunks_by_id=chunks_by_id,
    )
    assert field_num.status == "uncertain"


# =====================================================================
# 4. BACKEND EXTRACTION, RETRIES, RE-EXTRACTION & AUTH TESTS
# =====================================================================

def test_structured_extraction_api_retries_reextraction_and_auth(phase1_env, monkeypatch):
    client, TestingSessionLocal = phase1_env
    headers_owner = _register_and_auth(client, "phase1_owner")
    headers_other = _register_and_auth(client, "phase1_intruder")

    proj_resp = client.post(
        "/api/v1/projects",
        headers=headers_owner,
        json={"title": "Phase 1 Extraction Project", "research_topic": "Biomedical RAG"},
    )
    assert proj_resp.status_code == 200
    proj_id = proj_resp.json()["id"]

    # Create a real paper + indexed chunks via PDF upload (disable auto-extract during setup)
    pdf_bytes = _make_pdf_from_pages([
        [
            ("Abstract", 13),
            ("We aim to reduce citation hallucination in clinical literature QA.", 10),
            ("Existing RAG pipelines retrieve fragmented context without page bounds.", 10),
            ("1. Methodology", 13),
            ("We propose Hybrid-BGE-RRF combining BGE-small-en-v1.5 and BM25Okapi.", 10),
        ],
        [
            ("Datasets", 13),
            ("Evaluated on PubMedQA and BioASQ clinical benchmarks.", 10),
            ("Results", 13),
            ("Achieved 92.3% Citation Recall@5 and 0.87 MRR@10.", 10),
            ("Limitations", 13),
            ("Assumes English PDF text without scanned OCR images.", 10),
            ("Future Work", 13),
            ("Extend extraction to tables and multilingual trials.", 10),
        ],
    ])

    up_resp = client.post(
        "/api/v1/papers/upload",
        headers=headers_owner,
        data={"project_id": proj_id},
        files={"file": ("clinical_rag.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_resp.status_code == 200, up_resp.text
    paper_id = up_resp.json()["id"]

    # Verify initial state before extraction is NOT_STARTED
    init_analysis = client.get(f"/api/v1/papers/{paper_id}/analysis", headers=headers_owner)
    assert init_analysis.status_code == 200
    assert init_analysis.json()["status"] == "NOT_STARTED"

    # Security checks: unauthenticated -> 401; wrong user -> 404
    assert client.get(f"/api/v1/papers/{paper_id}/analysis").status_code == 401
    assert client.post(f"/api/v1/papers/{paper_id}/extract").status_code == 401
    assert client.get(f"/api/v1/papers/{paper_id}", headers=headers_other).status_code == 404
    assert client.get(f"/api/v1/papers/{paper_id}/analysis", headers=headers_other).status_code == 404
    assert client.post(f"/api/v1/papers/{paper_id}/extract", headers=headers_other).status_code == 404

    # Load actual chunk IDs from DB for deterministic mock LLM responses
    db = TestingSessionLocal()
    try:
        chunks = (
            db.query(DocumentChunk)
            .filter(DocumentChunk.paper_id == paper_id)
            .order_by(DocumentChunk.page_number.asc(), DocumentChunk.chunk_index.asc())
            .all()
        )
        assert len(chunks) >= 2
        local_path = db.query(Paper).filter(Paper.id == paper_id).first().local_file_path
    finally:
        db.close()

    def _find_chunk_for(substr: str):
        for ch in chunks:
            if substr.lower() in ch.content.lower():
                return ch
        return chunks[0]

    # Helper building exact grounded 9-field payload from chunks
    def build_valid_mock_json():
        c_abs = _find_chunk_for("citation hallucination")
        c_prob = _find_chunk_for("fragmented context")
        c_meth = _find_chunk_for("Hybrid-BGE-RRF")
        c_data = _find_chunk_for("PubMedQA")
        c_res = _find_chunk_for("92.3%")
        c_lim = _find_chunk_for("scanned OCR")
        c_fut = _find_chunk_for("multilingual trials")
        return {
            "objective": {
                "status": "found",
                "text": "Reduce citation hallucination in clinical literature QA.",
                "items": [],
                "evidence": [{"quote": "reduce citation hallucination in clinical literature QA", "page_number": c_abs.page_number, "chunk_id": c_abs.id}],
            },
            "problem_statement": {
                "status": "found",
                "text": "Existing RAG retrieves fragmented context without page bounds.",
                "items": [],
                "evidence": [{"quote": "retrieve fragmented context without page bounds", "page_number": c_prob.page_number, "chunk_id": c_prob.id}],
            },
            "methodology": {
                "status": "found",
                "text": "Hybrid dense and lexical RRF pipeline.",
                "items": [],
                "evidence": [{"quote": "combine dense", "page_number": c_meth.page_number, "chunk_id": c_meth.id}]
                if "combine dense" in c_meth.content.lower()
                else [{"quote": "propose Hybrid-BGE-RRF combining BGE-small-en-v1.5 and BM25Okapi", "page_number": c_meth.page_number, "chunk_id": c_meth.id}],
            },
            "models_algorithms": {
                "status": "found",
                "text": "Hybrid-BGE-RRF, BGE-small-en-v1.5, BM25Okapi.",
                "items": ["Hybrid-BGE-RRF", "BGE-small-en-v1.5", "BM25Okapi"],
                "evidence": [{"quote": "Hybrid-BGE-RRF combining BGE-small-en-v1.5 and BM25Okapi", "page_number": c_meth.page_number, "chunk_id": c_meth.id}],
            },
            "datasets": {
                "status": "found",
                "text": "Evaluated on PubMedQA and BioASQ.",
                "items": ["PubMedQA", "BioASQ"],
                "evidence": [{"quote": "Evaluated on PubMedQA and BioASQ clinical benchmarks", "page_number": c_data.page_number, "chunk_id": c_data.id}],
            },
            "evaluation_metrics": {
                "status": "found",
                "text": "Citation Recall@5 and MRR@10.",
                "items": ["Citation Recall@5", "MRR@10"],
                "evidence": [{"quote": "Citation Recall@5 and 0.87 MRR@10", "page_number": c_res.page_number, "chunk_id": c_res.id}],
            },
            "results": {
                "status": "found",
                "text": "Achieved 92.3% Citation Recall@5 and 0.87 MRR@10.",
                "items": ["92.3% Citation Recall@5", "0.87 MRR@10"],
                "evidence": [{"quote": "Achieved 92.3% Citation Recall@5 and 0.87 MRR@10", "page_number": c_res.page_number, "chunk_id": c_res.id}],
            },
            "limitations": {
                "status": "found",
                "text": "Limited to English PDF text without OCR.",
                "items": [],
                "evidence": [{"quote": "Assumes English PDF text without scanned OCR images", "page_number": c_lim.page_number, "chunk_id": c_lim.id}],
            },
            "future_work": {
                "status": "found",
                "text": "Extend to tables and multilingual trials.",
                "items": [],
                "evidence": [{"quote": "Extend extraction to tables and multilingual trials", "page_number": c_fut.page_number, "chunk_id": c_fut.id}],
            },
        }

    # Test transient retry recovery (fail attempt 1, succeed attempt 2)
    call_counter = {"count": 0}

    async def mock_flaky_json(system_prompt, user_prompt, provider_override=None, timeout_seconds=35.0):
        call_counter["count"] += 1
        if call_counter["count"] == 1:
            raise LLMProviderError("Transient simulated timeout")
        return build_valid_mock_json(), "openai", "mock-gpt-4o-mini"

    monkeypatch.setattr(llm_service, "generate_structured_json", mock_flaky_json)

    try:
        trig = client.post(f"/api/v1/papers/{paper_id}/extract", headers=headers_owner, json={})
        assert trig.status_code == 200, trig.text
        assert call_counter["count"] >= 2  # Retried cleanly

        analysis_res = client.get(f"/api/v1/papers/{paper_id}/analysis", headers=headers_owner)
        assert analysis_res.status_code == 200
        body = analysis_res.json()
        assert body["status"] == "COMPLETED"
        assert body["extraction_data"]["datasets"]["items"] == ["PubMedQA", "BioASQ"]
        assert body["extraction_data"]["models_algorithms"]["items"] == [
            "Hybrid-BGE-RRF",
            "BGE-small-en-v1.5",
            "BM25Okapi",
        ]
        assert body["extraction_data"]["evaluation_metrics"]["items"] == ["Citation Recall@5", "MRR@10"]
        assert body["extraction_data"]["results"]["status"] == "found"
        assert body["extraction_data"]["limitations"]["status"] == "found"
        assert body["extraction_data"]["future_work"]["status"] == "found"

        # Test failed re-extraction does NOT overwrite previous valid COMPLETED analysis
        async def mock_always_fail(system_prompt, user_prompt, provider_override=None, timeout_seconds=35.0):
            raise LLMProviderError("Simulated provider outage")

        monkeypatch.setattr(llm_service, "generate_structured_json", mock_always_fail)
        retrig = client.post(
            f"/api/v1/papers/{paper_id}/extract",
            headers=headers_owner,
            json={"force_reextract": True},
        )
        assert retrig.status_code == 200

        after_fail = client.get(f"/api/v1/papers/{paper_id}/analysis", headers=headers_owner).json()
        # Previous COMPLETED analysis preserved with informative error_message
        assert after_fail["status"] == "COMPLETED"
        assert after_fail["extraction_data"]["results"]["status"] == "found"
        assert "previous verified analysis" in (after_fail["error_message"] or "").lower()

        # Verify duplicate PROCESSING trigger returns 409 Conflict
        db2 = TestingSessionLocal()
        try:
            stuck_row = PaperAnalysis(
                paper_id=paper_id,
                project_id=proj_id,
                status="PROCESSING",
                version_number=99,
                is_active=False,
            )
            db2.add(stuck_row)
            db2.commit()
            dup_resp = client.post(
                f"/api/v1/papers/{paper_id}/extract",
                headers=headers_owner,
                json={"force_reextract": True},
            )
            assert dup_resp.status_code == 409
        finally:
            db2.close()

        # Verify stale PROCESSING record (> 15 minutes old) recovers cleanly instead of deadlocking forever
        from datetime import datetime, timedelta, timezone
        db3 = TestingSessionLocal()
        try:
            stale = (
                db3.query(PaperAnalysis)
                .filter(PaperAnalysis.paper_id == paper_id, PaperAnalysis.status == "PROCESSING")
                .first()
            )
            stale.updated_at = datetime.now(timezone.utc) - timedelta(minutes=20)
            db3.commit()
        finally:
            db3.close()

        monkeypatch.setattr(llm_service, "generate_structured_json", mock_flaky_json)
        recov_resp = client.post(
            f"/api/v1/papers/{paper_id}/extract",
            headers=headers_owner,
            json={"force_reextract": True},
        )
        assert recov_resp.status_code == 200
    finally:
        import os
        if local_path and os.path.exists(local_path):
            os.remove(local_path)


def test_section_detector_ignores_bibliography_and_sidebars():
    pdf_bytes = _make_pdf_from_pages([
        [
            ("Abstract", 13),
            ("We evaluate retrieval robustness on scientific texts.", 10),
            ("References", 13),
            ("48. Schmidhuber, J., A general method for incremental self-improvement, 2014.", 10),
            ("83. Fallenstein, B., Problems of self-reference in adaptive systems, 2015.", 10),
        ]
    ])
    parsed = section_detector.parse_pdf(pdf_bytes)
    chunks = pdf_ingestion_service.chunk_paper_pages("p-ref", "proj1", parsed["pages"])
    non_ref = [c for c in chunks if c["section_name"] != "References"]
    assert all("Schmidhuber" not in c["content"] and "Fallenstein" not in c["content"] for c in non_ref)


def test_evidence_validator_comma_numbers_and_non_retryable_fail_fast(monkeypatch):
    chunks_by_id = {
        "c-num": {
            "id": "c-num",
            "paper_id": "paper-C",
            "page_number": 2,
            "section_name": "Dataset",
            "chunk_metadata": {"original_section": "Datasets", "normalized_section": "Dataset"},
            "content": "Evaluated on 1,000 curated pairs achieving 91.5% F1.",
        }
    }
    field_ok, _ = evidence_validator.validate_field(
        "results",
        {
            "status": "found",
            "text": "Achieved 91.5% F1 across 1000 pairs.",
            "evidence": [{"quote": "1,000 curated pairs achieving 91.5% F1", "page_number": 2, "chunk_id": "c-num"}],
        },
        target_paper_id="paper-C",
        chunks_by_id=chunks_by_id,
    )
    assert field_ok.status == "found"

    # Ligature normalization (ﬁ -> fi)
    chunks_lig = {
        "c-lig": {
            "id": "c-lig",
            "paper_id": "paper-C",
            "page_number": 1,
            "section_name": "Abstract",
            "chunk_metadata": {},
            "content": "Several issues identi\ufb01ed in the literature lack ef\ufb01cient evaluation.",
        }
    }
    field_lig, _ = evidence_validator.validate_field(
        "problem_statement",
        {
            "status": "found",
            "text": "Identified issues lack efficient evaluation.",
            "evidence": [{"quote": "Several issues identified in the literature lack efficient evaluation.", "page_number": 1, "chunk_id": "c-lig"}],
        },
        target_paper_id="paper-C",
        chunks_by_id=chunks_lig,
    )
    assert field_lig.status == "found"

    # Reject wrong top-level JSON structure instead of silent 9x not_found
    import asyncio
    async def bad_shape_json(system_prompt, user_prompt, provider_override=None, timeout_seconds=35.0):
        return {"status": "found", "text": "flat object", "evidence": []}, "ollama", "test"

    monkeypatch.setattr(llm_service, "generate_structured_json", bad_shape_json)
    paper_bad = Paper(id="p-shape", project_id="proj-x", title="Test Paper")
    with pytest.raises(LLMProviderError) as shape_err:
        asyncio.run(extraction_service._call_batch_with_retry(paper_bad, [{"id": "c-num", "page_number": 2, "section_name": "Dataset", "chunk_metadata": {}, "content": "text"}], 0, 1))
    assert "9-field" in str(shape_err.value)

    # Verify non-retryable LLMProviderError fails fast in 1 call (zero wasted retries)
    calls = {"n": 0}

    async def fail_auth(system_prompt, user_prompt, provider_override=None, timeout_seconds=35.0):
        calls["n"] += 1
        raise LLMProviderError("OpenAI structured generation failed: AuthenticationError", retryable=False)

    monkeypatch.setattr(llm_service, "generate_structured_json", fail_auth)
    paper = Paper(id="p-auth", project_id="proj-x", title="Test Paper")
    batch = [{"id": "c-num", "page_number": 2, "section_name": "Dataset", "chunk_metadata": {}, "content": "text"}]
    with pytest.raises(LLMProviderError) as exc_info:
        asyncio.run(extraction_service._call_batch_with_retry(paper, batch, 0, 3))
    assert exc_info.value.retryable is False
    assert calls["n"] == 1


def test_all_four_provider_structured_json_contracts(monkeypatch):
    import asyncio
    import httpx

    orig_keys = (
        llm_service.openai_api_key,
        llm_service.gemini_api_key,
        llm_service.groq_api_key,
        llm_service.ollama_base_url,
    )

    class _FakeResp:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            if "generativelanguage.googleapis.com" in url:
                assert json["generationConfig"]["responseMimeType"] == "application/json"
                return _FakeResp(200, {"candidates": [{"content": {"parts": [{"text": '{"objective":{"status":"not_found"}}'}]}}]})
            if "api.groq.com" in url:
                assert json["response_format"] == {"type": "json_object"}
                return _FakeResp(200, {"choices": [{"message": {"content": '{"objective":{"status":"not_found"}}'}}]})
            if "/api/generate" in url:
                assert json["format"] == "json"
                return _FakeResp(200, {"response": '{"objective":{"status":"not_found"}}'})
            return _FakeResp(500, {})

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    try:
        llm_service.gemini_api_key = "fake-gem"
        llm_service.groq_api_key = "fake-groq"
        llm_service.ollama_base_url = "http://localhost:11434"

        g_res, g_prov, _ = asyncio.run(llm_service.generate_structured_json("JSON sys", "usr", provider_override="gemini"))
        assert g_prov == "gemini" and g_res["objective"]["status"] == "not_found"

        q_res, q_prov, _ = asyncio.run(llm_service.generate_structured_json("JSON sys", "usr", provider_override="groq"))
        assert q_prov == "groq" and q_res["objective"]["status"] == "not_found"

        o_res, o_prov, _ = asyncio.run(llm_service.generate_structured_json("JSON sys", "usr", provider_override="ollama"))
        assert o_prov == "ollama" and o_res["objective"]["status"] == "not_found"

        # Missing key returns non-retryable LLMProviderError
        llm_service.gemini_api_key = None
        with pytest.raises(LLMProviderError) as err:
            asyncio.run(llm_service.generate_structured_json("sys", "usr", provider_override="gemini"))
        assert err.value.retryable is False
    finally:
        (
            llm_service.openai_api_key,
            llm_service.gemini_api_key,
            llm_service.groq_api_key,
            llm_service.ollama_base_url,
        ) = orig_keys


def test_cloudflare_provider_structured_json_and_grounded_chat(monkeypatch):
    import asyncio
    import httpx
    from app.services.llm_service import VALID_PROVIDERS

    assert "cloudflare" in VALID_PROVIDERS

    orig_cf = (
        llm_service.cloudflare_account_id,
        llm_service.cloudflare_api_token,
        llm_service.cloudflare_model,
    )

    class _FakeResp:
        def __init__(self, status_code, payload, text=""):
            self.status_code = status_code
            self._payload = payload
            self.text = text

        def json(self):
            return self._payload

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            assert "api.cloudflare.com/client/v4/accounts/acc-123/ai/run/@cf/meta/llama-3.1-8b-fast-v2" in url
            assert headers["Authorization"] == "Bearer cf-tok"
            if json.get("temperature") == 0.0:
                return _FakeResp(200, {"result": {"choices": [{"message": {"content": '{"objective":{"status":"not_found"}}'}}]}})
            return _FakeResp(200, {"result": {"response": "Grounded Cloudflare reply [Source 1]."}})

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    try:
        llm_service.cloudflare_account_id = "acc-123"
        llm_service.cloudflare_api_token = "cf-tok"
        llm_service.cloudflare_model = "@cf/meta/llama-3.1-8b-fast-v2"

        assert llm_service.has_configured_provider("cloudflare") is True
        assert llm_service.get_model_name("cloudflare") == "@cf/meta/llama-3.1-8b-fast-v2"

        res_json, prov_used, model_used = asyncio.run(
            llm_service.generate_structured_json("JSON sys", "usr", provider_override="cloudflare")
        )
        assert prov_used == "cloudflare"
        assert model_used == "@cf/meta/llama-3.1-8b-fast-v2"
        assert res_json["objective"]["status"] == "not_found"

        chat_res = asyncio.run(
            llm_service.generate_grounded_answer(
                query="What is the objective of this paper?",
                retrieved_passages=[{
                    "paper": {"title": "Test Paper"},
                    "page_number": 1,
                    "section_name": "Abstract",
                    "paragraph_number": 1,
                    "content": "The objective of this paper is structured extraction.",
                    "dense_score": 0.85,
                    "sparse_score": 0.4,
                }],
                provider_override="cloudflare",
            )
        )
        assert chat_res["provider"] == "cloudflare"
        assert "Grounded Cloudflare reply" in chat_res["answer"]

        llm_service.cloudflare_api_token = None
        assert llm_service.has_configured_provider("cloudflare") is False
        with pytest.raises(LLMProviderError) as err:
            asyncio.run(llm_service.generate_structured_json("sys", "usr", provider_override="cloudflare"))
        assert err.value.retryable is False
    finally:
        (
            llm_service.cloudflare_account_id,
            llm_service.cloudflare_api_token,
            llm_service.cloudflare_model,
        ) = orig_cf

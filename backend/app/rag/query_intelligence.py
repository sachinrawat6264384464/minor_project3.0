import re
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from app.rag.query_rewriter import query_rewriter
from app.services.llm_service import llm_service

QueryIntent = Literal[
    "factual",
    "conceptual",
    "single_paper_summary",
    "multi_paper_comparison",
    "methodology_comparison",
    "research_limitations",
    "contradiction_analysis",
    "research_gap_identification",
    "multi_hop_reasoning",
    "citation_based",
]

QueryComplexity = Literal["simple", "moderate", "complex"]

RetrievalStrategyName = Literal[
    "hybrid",
    "dense",
    "bm25",
    "hierarchical",
    "multi_query",
    "multi_hop",
    "graph",
]


class ExtractedEntities(BaseModel):
    dois: List[str] = Field(default_factory=list)
    years: List[int] = Field(default_factory=list)
    methods_models: List[str] = Field(default_factory=list)
    datasets: List[str] = Field(default_factory=list)
    metrics: List[str] = Field(default_factory=list)
    quoted_terms: List[str] = Field(default_factory=list)


class SubQuery(BaseModel):
    id: str
    query: str
    focus: str


class RetrievalBudget(BaseModel):
    top_k: int = 5
    max_sub_queries: int = 1
    use_reranker: bool = True
    needs_counter_evidence: bool = False


class QueryPlan(BaseModel):
    original_query: str
    normalized_query: str
    intent: QueryIntent
    complexity: QueryComplexity
    confidence: float = Field(ge=0.0, le=1.0)
    entities: ExtractedEntities = Field(default_factory=ExtractedEntities)
    target_sections: List[str] = Field(default_factory=list)
    rewritten_queries: List[str] = Field(default_factory=list)
    sub_queries: List[SubQuery] = Field(default_factory=list)
    recommended_strategy: RetrievalStrategyName = "hybrid"
    retrieval_budget: RetrievalBudget = Field(default_factory=RetrievalBudget)
    reasoning_notes: str = ""


class EntityExtractor:
    """Deterministic academic entity extractor (DOIs, years, models, datasets, metrics, quotes)."""

    DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s\"<>\]\)]+", re.IGNORECASE)
    YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")
    QUOTED_RE = re.compile(r"\"([^\"]{2,100})\"|'([^']{2,100})'")

    METHOD_MODEL_TERMS = (
        "transformer", "bert", "roberta", "gpt", "llama", "qwen", "deepseek", "gemini",
        "t5", "bge", "resnet", "vgg", "vit", "vision transformer", "swin", "unet", "u-net",
        "cnn", "rnn", "lstm", "gru", "gnn", "gat", "gcn", "svm", "random forest", "xgboost",
        "rag", "hybrid rag", "bm25", "okapi", "rrf", "reciprocal rank fusion", "hnsw",
        "pgvector", "cross-encoder", "reranker", "lora", "qlora", "fine-tuning", "diffusion",
        "multi-hop", "knowledge graph", "attention",
    )
    DATASET_TERMS = (
        "imagenet", "coco", "cifar", "mnist", "squad", "ms marco", "natural questions",
        "hotpotqa", "fever", "pubmedqa", "sciqag", "scifact", "mimic", "glue", "superglue",
        "mmlu", "beir", "arxiv", "openalex", "scopus", "plantvillage",
    )
    METRIC_TERMS = (
        "accuracy", "precision", "recall", "recall@5", "recall@10", "f1", "f1-score",
        "bleu", "rouge", "mrr", "ndcg", "map", "auc", "roc-auc", "rmse", "mae", "mse",
        "perplexity", "latency", "p95", "iou", "dice", "faithfulness",
    )

    def extract(self, query: str) -> ExtractedEntities:
        q = query or ""
        q_lower = q.lower()

        dois = list(dict.fromkeys(m.rstrip(".,;:)") for m in self.DOI_RE.findall(q)))
        years = sorted({int(y) for y in self.YEAR_RE.findall(q) if 1980 <= int(y) <= 2030})
        quoted_terms = [
            (a or b).strip()
            for a, b in self.QUOTED_RE.findall(q)
            if (a or b).strip()
        ]

        def _match_terms(vocab: tuple) -> List[str]:
            found: List[str] = []
            for term in vocab:
                if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", q_lower):
                    found.append(term)
            return list(dict.fromkeys(found))

        return ExtractedEntities(
            dois=dois,
            years=years,
            methods_models=_match_terms(self.METHOD_MODEL_TERMS),
            datasets=_match_terms(self.DATASET_TERMS),
            metrics=_match_terms(self.METRIC_TERMS),
            quoted_terms=list(dict.fromkeys(quoted_terms)),
        )


class QueryClassifier:
    """
    Classifies academic queries into 10 research intents and detects complexity
    (simple / moderate / complex).
    """

    INTENT_RULES: List[tuple] = [
        ("contradiction_analysis", (
            r"\bcontradict(?:ion|s|ory)?\b",
            r"\bconflict(?:ing|s)?\b",
            r"\bdisagree(?:ment|s)?\b",
            r"\binconsistent\b",
            r"\bcounter[- ]?evidence\b",
            r"\bchallenge(?:s)?\s+(?:the\s+)?(?:claim|finding|result)\b",
        )),
        ("research_gap_identification", (
            r"\bresearch\s+gaps?\b",
            r"\bunder[- ]?explored\b",
            r"\bunexplored\b",
            r"\bopen\s+(?:questions?|problems?|challenges?)\b",
            r"\bmissing\s+(?:evaluations?|experiments?|studies)\b",
            r"\bfuture\s+(?:work|directions?|research)\b",
        )),
        ("multi_hop_reasoning", (
            r"\bhow\s+can\s+.*\bimprov(?:e|es|ing)\b",
            r"\bconnect(?:ing|s)?\b.*\bfindings?\b",
            r"\bwhy\s+.*\band\s+how\b",
            r"\bimpact\s+of\s+.*\bon\s+.*\band\b",
            r"\brelationship\s+between\b",
            r"\bmulti[- ]?hop\b",
        )),
        ("methodology_comparison", (
            r"\bcompare\s+(?:the\s+)?methodolog(?:y|ies)\b",
            r"\bmethodolog(?:y|ies)\s+comparison\b",
            r"\bcompare\s+.*\b(?:methods?|models?|architectures?|algorithms?|pipelines?|datasets?)\b",
            r"\bdifference\s+between\s+.*\b(?:methods?|models?|algorithms?|approaches)\b",
        )),
        ("multi_paper_comparison", (
            r"\bcompare\b",
            r"\bcomparison\b",
            r"\bversus\b|\bvs\.?\b",
            r"\bacross\s+(?:papers?|studies|literature|documents?)\b",
            r"\bmultiple\s+papers?\b",
            r"\bdiffer\s+(?:across|between)\b",
        )),
        ("research_limitations", (
            r"\blimitations?\b",
            r"\bweakness(?:es)?\b",
            r"\bdrawbacks?\b",
            r"\bshortcomings?\b",
            r"\bbottlenecks?\b",
            r"\bthreats\s+to\s+validity\b",
            r"\bfailure\s+(?:cases?|modes?)\b",
        )),
        ("citation_based", (
            r"\bwho\s+cited\b|\bcited\s+by\b|\bcitations?\b",
            r"\b10\.\d{4,9}/",
            r"\breferences?\b|\bbibliography\b",
            r"\bwhich\s+(?:paper|page|section)\s+(?:mentions?|states?|reports?)\b",
            r"\bverbatim\b|\bexact\s+quote\b",
        )),
        ("single_paper_summary", (
            r"\bsummari[sz]e\b|\bsummary\b|\boverview\b",
            r"\bmain\s+(?:contributions?|findings?|takeaways?)\b",
            r"\bwhat\s+is\s+this\s+paper\s+about\b",
        )),
        ("conceptual", (
            r"\bwhat\s+is\b|\bexplain\b|\bdefine\b|\bconcept\s+of\b|\bhow\s+does\b|\bwhy\s+does\b",
        )),
        ("factual", (
            r"\bwhat\s+(?:accuracy|f1|score|dataset|metric|year|dimension|sample\s+size)\b",
            r"\bwhich\s+(?:dataset|metric|model|algorithm|tool|author)\b",
            r"\bhow\s+(?:many|much|fast)\b",
        )),
    ]

    def classify(
        self,
        query: str,
        entities: Optional[ExtractedEntities] = None,
        paper_ids: Optional[List[str]] = None,
    ) -> tuple[QueryIntent, QueryComplexity, float]:
        q = (query or "").strip()
        q_lower = q.lower()
        ent = entities or ExtractedEntities()

        matched_intent: QueryIntent = "factual"
        confidence = 0.65

        for intent_name, patterns in self.INTENT_RULES:
            hits = sum(1 for pat in patterns if re.search(pat, q_lower))
            if hits > 0:
                matched_intent = intent_name  # type: ignore[assignment]
                confidence = min(0.95, 0.72 + 0.08 * hits)
                break

        # If scoped to 1 paper and user asks for broad description without other strong intent
        if (
            paper_ids
            and len(paper_ids) == 1
            and matched_intent in ("factual", "conceptual")
            and re.search(r"\b(?:explain|describe|key\s+points?|abstract|findings)\b", q_lower)
        ):
            matched_intent = "single_paper_summary"
            confidence = max(confidence, 0.78)

        # Complexity detection
        word_count = len(q.split())
        clause_connectors = len(re.findall(r"\b(?:and\s+how|and\s+why|and\s+what|while|whereas|compared\s+to|versus|vs\.?)\b", q_lower))
        has_multiple_questions = q.count("?") >= 2
        complex_intents = {
            "multi_paper_comparison",
            "methodology_comparison",
            "contradiction_analysis",
            "research_gap_identification",
            "multi_hop_reasoning",
        }

        if (
            has_multiple_questions
            or clause_connectors >= 1
            or matched_intent in complex_intents
            or (word_count >= 16 and len(ent.methods_models) + len(ent.datasets) >= 2)
        ):
            complexity: QueryComplexity = "complex"
        elif word_count >= 9 or matched_intent in ("research_limitations", "single_paper_summary", "citation_based"):
            complexity = "moderate"
        else:
            complexity = "simple"

        return matched_intent, complexity, round(confidence, 2)


class QueryRewriter:
    """Preserves original query and adds non-noisy intent-aware academic rewrites."""

    INTENT_HINTS: Dict[QueryIntent, List[str]] = {
        "factual": [],
        "conceptual": ["definition mechanism overview"],
        "single_paper_summary": ["abstract objective methodology results limitations conclusion"],
        "multi_paper_comparison": ["methodology datasets evaluation metrics results comparison"],
        "methodology_comparison": ["architecture algorithm experimental setup evaluation baseline"],
        "research_limitations": ["limitations drawbacks threats to validity bottleneck"],
        "contradiction_analysis": ["conflicting results limitation counter-evidence comparison"],
        "research_gap_identification": ["future work open challenges limitations unexplored"],
        "multi_hop_reasoning": ["methodology findings limitations evaluation"],
        "citation_based": ["exact quote reference section page"],
    }

    def rewrite(self, normalized_query: str, intent: QueryIntent) -> List[str]:
        base = re.sub(r"\s+", " ", (normalized_query or "").strip())
        if not base:
            return []

        candidates = [base]
        for hint in self.INTENT_HINTS.get(intent, []):
            candidates.append(f"{base} {hint}")

        # Include base rule expansions from existing AcademicQueryRewriter for broad coverage
        if intent in ("research_limitations", "methodology_comparison", "research_gap_identification"):
            for exp in query_rewriter.rewrite_and_expand(base):
                if exp not in candidates:
                    candidates.append(exp)

        deduped: List[str] = []
        seen = set()
        for c in candidates:
            key = c.lower().strip()
            if key and key not in seen:
                seen.add(key)
                deduped.append(c)
        return deduped[:4]


class QueryDecomposer:
    """
    Breaks complex multi-part, comparative, or multi-hop academic queries into
    traceable independent sub-queries.
    """

    CLAUSE_SPLIT_RE = re.compile(
        r"\s+(?:and(?=\s+(?:how|why|what|which|when|where|compare|explain))|versus|vs\.?|while|whereas)\s+|;\s*|\?\s+",
        re.IGNORECASE,
    )

    def decompose_deterministic(
        self,
        normalized_query: str,
        intent: QueryIntent,
        complexity: QueryComplexity,
        entities: ExtractedEntities,
    ) -> List[SubQuery]:
        q = re.sub(r"\s+", " ", (normalized_query or "").strip()).rstrip("?")
        if not q:
            return []

        if complexity == "simple":
            return [SubQuery(id="sq-1", query=q, focus="primary_lookup")]

        parts = [p.strip(" ?.,;") for p in self.CLAUSE_SPLIT_RE.split(q) if p and p.strip(" ?.,;")]
        sub_queries: List[SubQuery] = []

        if len(parts) >= 2:
            for idx, part in enumerate(parts[:4], 1):
                # Ensure short tail fragment keeps topic anchor from first clause
                anchor = " ".join(parts[0].split()[:5])
                full_part = part if len(part.split()) >= 4 else f"{part} {anchor}".strip()
                sub_queries.append(
                    SubQuery(id=f"sq-{idx}", query=full_part, focus=f"clause_{idx}")
                )

        # Intent-specific structured decomposition for complex research intelligence questions
        if intent == "research_gap_identification" and len(sub_queries) < 2:
            sub_queries = [
                SubQuery(id="sq-1", query=f"{q} reported limitations bottlenecks", focus="limitations"),
                SubQuery(id="sq-2", query=f"{q} future work open challenges", focus="future_work"),
                SubQuery(id="sq-3", query=f"{q} datasets evaluation metrics baselines", focus="coverage"),
            ]
        elif intent == "contradiction_analysis" and len(sub_queries) < 2:
            sub_queries = [
                SubQuery(id="sq-1", query=f"{q} experimental results supporting findings", focus="supporting_evidence"),
                SubQuery(id="sq-2", query=f"{q} conflicting negative results limitations", focus="counter_evidence"),
            ]
        elif intent in ("multi_paper_comparison", "methodology_comparison") and len(sub_queries) < 2:
            target = " ".join(entities.methods_models[:2]) or q
            sub_queries = [
                SubQuery(id="sq-1", query=f"{target} proposed methodology architecture algorithm", focus="methodology"),
                SubQuery(id="sq-2", query=f"{target} datasets metrics experimental results", focus="evaluation"),
                SubQuery(id="sq-3", query=f"{target} limitations comparison", focus="limitations"),
            ]
        elif intent == "multi_hop_reasoning" and len(sub_queries) < 2:
            sub_queries = [
                SubQuery(id="sq-1", query=q, focus="primary_evidence"),
                SubQuery(id="sq-2", query=f"{q} limitations empirical mechanism", focus="reasoning_bridge"),
            ]

        if not sub_queries:
            sub_queries = [SubQuery(id="sq-1", query=q, focus="primary_lookup")]

        # Deduplicate while preserving order, max 4 sub-queries
        deduped: List[SubQuery] = []
        seen = set()
        for sq in sub_queries:
            norm = sq.query.lower().strip()
            if norm and norm not in seen:
                seen.add(norm)
                deduped.append(SubQuery(id=f"sq-{len(deduped) + 1}", query=sq.query, focus=sq.focus))
            if len(deduped) >= 4:
                break
        return deduped

    async def decompose(
        self,
        normalized_query: str,
        intent: QueryIntent,
        complexity: QueryComplexity,
        entities: ExtractedEntities,
        use_llm: bool = False,
        provider_override: Optional[str] = None,
    ) -> List[SubQuery]:
        deterministic = self.decompose_deterministic(normalized_query, intent, complexity, entities)
        if not use_llm or complexity != "complex" or not llm_service.has_configured_provider(provider_override):
            return deterministic

        try:
            sys_prompt = (
                "Decompose this complex academic research query into 2 to 4 concise, independent sub-queries "
                "for document retrieval. Return ONLY JSON: {\"sub_queries\": [{\"query\": str, \"focus\": str}]}."
            )
            payload, _, _ = await llm_service.generate_structured_json(
                system_prompt=sys_prompt,
                user_prompt=f"Intent: {intent}\nQuery: {normalized_query}",
                provider_override=provider_override,
                timeout_seconds=6.0,
            )
            raw_list = payload.get("sub_queries") if isinstance(payload, dict) else None
            if isinstance(raw_list, list):
                parsed: List[SubQuery] = []
                for idx, item in enumerate(raw_list[:4], 1):
                    if isinstance(item, dict) and str(item.get("query") or "").strip():
                        parsed.append(
                            SubQuery(
                                id=f"sq-{idx}",
                                query=str(item["query"]).strip(),
                                focus=str(item.get("focus") or f"sub_{idx}").strip()[:40],
                            )
                        )
                if len(parsed) >= 2:
                    return parsed
        except Exception:
            pass

        return deterministic


class QueryPlanner:
    """
    Phase 1 Query Intelligence Orchestrator:
    Combines multilingual query normalization, QueryClassifier, EntityExtractor,
    QueryRewriter, and QueryDecomposer into a structured QueryPlan.
    """

    HINGLISH_TERM_MAP: List[tuple] = [
        (r"(?i)\b(?:metholod\w*|methodlog\w*|methdolog\w*|methodology|method|tarika|tareeka)\b", "methodology architecture proposed approach pipeline framework"),
        (r"(?i)\b(?:kaise\s+kaam|kaam\s+kaise|working|workflow|architecture|pipeline|framework)\b", "architecture framework pipeline system design indexing retrieval"),
        (r"(?i)\b(?:limitation\w*|kami|kamiya|kamzor\w*|drawback\w*|shortcoming\w*|bottleneck\w*)\b", "limitations threats to validity weaknesses bottlenecks"),
        (r"(?i)\b(?:result\w*|natija|performance|accuracy|evaluation|benchmark\w*)\b", "experimental results evaluation metrics accuracy benchmark"),
        (r"(?i)\b(?:dataset\w*|data\s*set\w*|corpus|corpora)\b", "dataset construction corpus benchmarks"),
        (r"(?i)\b(?:future\s*work|aage|future\s*scope)\b", "future work open challenges"),
        (r"(?i)\b(?:graph\w*|garaph\w*|figure\w*|fig\.?\s*\d*|chart\w*|diagram\w*|plot\w*|tasveer|chitra)\b", "figure graph diagram architecture visual chart plot"),
        (r"(?i)\b(?:conclusion|nishkarsh|summary|saaransh|overview)\b", "abstract introduction conclusion summary"),
    ]

    TARGET_SECTION_RULES: List[tuple] = [
        (["Methodology", "Problem Statement"], (
            r"\b(?:metholod\w*|methodlog\w*|methdolog\w*|methodology|methods?|proposed\s+(?:method|approach|framework|system|model)|"
            r"architecture|pipeline|framework|indexing\s+pipeline|retrieval\s+strategy|how\s+does\s+.+\s+work|kaise\s+kaam|tarika|tareeka)\b"
        )),
        (["Limitations", "Future Work"], (
            r"\b(?:limitations?|kami|kamiya|weakness(?:es)?|drawbacks?|shortcomings?|bottlenecks?|threats\s+to\s+validity|future\s+(?:work|scope|directions?)|open\s+challenges)\b"
        )),
        (["Results", "Experimental Setup"], (
            r"\b(?:results?|evaluation|accuracy|f1|metrics?|ablation|experimental|benchmark\w*|performance|outperform\w*|table\s+\d+)\b"
        )),
        (["Dataset"], (
            r"\b(?:datasets?|corpus|corpora|data\s+collection)\b"
        )),
        (["Abstract", "Introduction"], (
            r"\b(?:abstract|overview|what\s+is\s+this\s+paper\s+about|introduction)\b"
        )),
        (["Conclusion"], (
            r"\b(?:conclusion|concluding|nishkarsh)\b"
        )),
    ]

    def __init__(self):
        self.classifier = QueryClassifier()
        self.extractor = EntityExtractor()
        self.rewriter = QueryRewriter()
        self.decomposer = QueryDecomposer()

    @classmethod
    def _expand_colloquial_and_hinglish(cls, raw_query: str) -> str:
        text = re.sub(r"\s+", " ", (raw_query or "").strip())
        if not text:
            return ""
        extra_terms: List[str] = []
        for pattern, expansion in cls.HINGLISH_TERM_MAP:
            if re.search(pattern, text):
                for tok in expansion.split():
                    if tok not in text.lower() and tok not in extra_terms:
                        extra_terms.append(tok)
        if extra_terms:
            return f"{text} {' '.join(extra_terms[:10])}".strip()
        return text

    @classmethod
    def _detect_target_sections(cls, query_text: str) -> List[str]:
        sections: List[str] = []
        for sec_list, pattern in cls.TARGET_SECTION_RULES:
            if re.search(pattern, query_text or "", re.IGNORECASE):
                for sec in sec_list:
                    if sec not in sections:
                        sections.append(sec)
        return sections[:4]

    @staticmethod
    def _select_strategy(
        intent: QueryIntent,
        complexity: QueryComplexity,
        entities: ExtractedEntities,
        user_strategy: Optional[str] = "hybrid",
    ) -> RetrievalStrategyName:
        if user_strategy and user_strategy != "hybrid":
            if user_strategy in ("dense", "bm25", "sparse", "hierarchical", "multi_query", "multi_hop", "graph"):
                return "bm25" if user_strategy == "sparse" else user_strategy  # type: ignore[return-value]

        if entities.dois or entities.quoted_terms:
            return "bm25" if intent == "citation_based" and complexity == "simple" else "hybrid"

        mapping: Dict[QueryIntent, RetrievalStrategyName] = {
            "factual": "hybrid",
            "conceptual": "hybrid",
            "single_paper_summary": "hierarchical",
            "multi_paper_comparison": "multi_query",
            "methodology_comparison": "multi_query",
            "research_limitations": "multi_query",
            "contradiction_analysis": "multi_query",
            "research_gap_identification": "multi_hop",
            "multi_hop_reasoning": "multi_hop",
            "citation_based": "hybrid",
        }
        return mapping.get(intent, "hybrid")

    async def plan(
        self,
        query: str,
        provider_override: Optional[str] = None,
        paper_ids: Optional[List[str]] = None,
        base_top_k: int = 5,
        user_strategy: Optional[str] = "hybrid",
        use_llm_decomposition: bool = False,
    ) -> QueryPlan:
        llm_norm = await llm_service.prepare_retrieval_query(
            query, provider_override=provider_override
        )
        normalized_query = self._expand_colloquial_and_hinglish(llm_norm)
        entities = self.extractor.extract(normalized_query)
        target_sections = self._detect_target_sections(f"{query} {normalized_query}")
        intent, complexity, confidence = self.classifier.classify(
            normalized_query, entities=entities, paper_ids=paper_ids
        )
        rewritten = self.rewriter.rewrite(normalized_query, intent)
        sub_queries = await self.decomposer.decompose(
            normalized_query=normalized_query,
            intent=intent,
            complexity=complexity,
            entities=entities,
            use_llm=use_llm_decomposition,
            provider_override=provider_override,
        )
        strategy = self._select_strategy(intent, complexity, entities, user_strategy=user_strategy)

        max_sq = 1 if complexity == "simple" else min(len(sub_queries), 3 if complexity == "moderate" else 4)
        section_boost_k = 2 if target_sections else 0
        top_k = max(3, min(15, base_top_k + (2 if complexity == "complex" else 0) + section_boost_k))
        budget = RetrievalBudget(
            top_k=top_k,
            max_sub_queries=max(1, max_sq),
            use_reranker=True,
            needs_counter_evidence=intent in ("contradiction_analysis", "research_gap_identification"),
        )

        notes = (
            f"intent={intent} ({complexity}, conf={confidence}); "
            f"strategy={strategy}; sub_queries={len(sub_queries)}; sections={target_sections}"
        )

        return QueryPlan(
            original_query=query,
            normalized_query=normalized_query,
            intent=intent,
            complexity=complexity,
            confidence=confidence,
            entities=entities,
            target_sections=target_sections,
            rewritten_queries=rewritten,
            sub_queries=sub_queries[:budget.max_sub_queries],
            recommended_strategy=strategy,
            retrieval_budget=budget,
            reasoning_notes=notes,
        )


query_classifier = QueryClassifier()
entity_extractor = EntityExtractor()
query_intelligence_rewriter = QueryRewriter()
query_decomposer = QueryDecomposer()
query_planner = QueryPlanner()

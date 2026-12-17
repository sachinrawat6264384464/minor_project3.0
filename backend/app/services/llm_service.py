from typing import List, Dict, Any, Optional, Tuple
import asyncio
import json
import re
import threading
import httpx
from app.core.config import settings

VALID_PROVIDERS = {"openai", "gemini", "groq", "ollama", "cloudflare"}


class LLMProviderError(RuntimeError):
    """Raised when an LLM provider fails, is unconfigured, or returns invalid JSON."""
    def __init__(self, message: str, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable

class LLMService:
    def __init__(self):
        self._default_provider = settings.AI_PROVIDER
        self._user_providers: Dict[str, str] = {}
        self._provider_lock = threading.Lock()
        self._ollama_locks: Dict[int, asyncio.Lock] = {}
        self._ollama_locks_guard = threading.Lock()
        self.openai_api_key = settings.OPENAI_API_KEY
        self.openai_model = settings.LLM_MODEL
        self.gemini_api_key = settings.GEMINI_API_KEY
        self.gemini_model = settings.GEMINI_MODEL
        self.groq_api_key = settings.GROQ_API_KEY
        self.groq_model = settings.GROQ_MODEL
        self.cloudflare_account_id = settings.CLOUDFLARE_ACCOUNT_ID
        self.cloudflare_api_token = settings.CLOUDFLARE_API_TOKEN
        self.cloudflare_model = settings.CLOUDFLARE_MODEL
        self.ollama_base_url = settings.OLLAMA_BASE_URL
        self.ollama_model = settings.OLLAMA_MODEL

    def _get_ollama_lock(self) -> asyncio.Lock:
        """Serialize local Ollama requests per running event loop to avoid single-slot CPU thrashing."""
        loop_id = id(asyncio.get_running_loop())
        with self._ollama_locks_guard:
            if loop_id not in self._ollama_locks:
                self._ollama_locks[loop_id] = asyncio.Lock()
            return self._ollama_locks[loop_id]

    @property
    def provider(self) -> str:
        """Read-only server default provider to avoid cross-user mutation."""
        return self._default_provider

    def get_user_provider(self, user_id: Optional[str]) -> str:
        if not user_id:
            return self._default_provider
        with self._provider_lock:
            return self._user_providers.get(user_id, self._default_provider)

    def set_user_provider(self, user_id: str, new_provider: str) -> str:
        if new_provider not in VALID_PROVIDERS:
            raise ValueError(f"Invalid provider. Choose from {sorted(VALID_PROVIDERS)}")
        with self._provider_lock:
            self._user_providers[user_id] = new_provider
        return new_provider

    def get_available_providers(self, active_provider: Optional[str] = None) -> List[Dict[str, Any]]:
        """List all providers and their readiness status for the active scope."""
        current = active_provider or self._default_provider
        return [
            {
                "id": "openai",
                "name": "OpenAI (GPT-4o-mini)",
                "active": current == "openai",
                "configured": bool(self.openai_api_key),
                "model": self.openai_model
            },
            {
                "id": "gemini",
                "name": "Google Gemini 2.0 / 1.5 Flash (Free Tier)",
                "active": current == "gemini",
                "configured": bool(self.gemini_api_key),
                "model": self.gemini_model
            },
            {
                "id": "groq",
                "name": "Groq LLaMA-3.3-70B (Ultra-Fast Free)",
                "active": current == "groq",
                "configured": bool(self.groq_api_key),
                "model": self.groq_model
            },
            {
                "id": "cloudflare",
                "name": "Cloudflare Workers AI (LLaMA-3.1-8B Free Tier)",
                "active": current == "cloudflare",
                "configured": bool(self.cloudflare_account_id and self.cloudflare_api_token),
                "model": self.cloudflare_model
            },
            {
                "id": "ollama",
                "name": "Ollama (Local Private LLM)",
                "active": current == "ollama",
                "configured": True,
                "model": self.ollama_model
            }
        ]

    def _detect_language_profile(self, query: str) -> Dict[str, Any]:
        """Detect language/script for query translation and same-language answer generation."""
        q = (query or "").strip()
        if re.search(r"[\u0900-\u097F]", q):
            return {
                "lang_key": "hindi",
                "name": "Hindi (Devanagari)",
                "needs_english_search": True,
                "insufficient": "आपकी वर्कस्पेस में मौजूद पेपर्स में इस प्रश्न का सीधा उत्तर उपलब्ध नहीं है।",
            }
        if re.search(r"[^\x00-\x7F]", q):
            return {
                "lang_key": "other",
                "name": "the exact same language and script as the user's question",
                "needs_english_search": True,
                "insufficient": "Insufficient evidence found in the saved papers in your workspace to answer this question directly.",
            }
        hinglish_hits = len(re.findall(
            r"(?i)\b(?:kya|kaise|kaun|kyu|kyun|batao|bata|samjhao|isme|esme|ese|iske|usme|konse|konsa|mujhe|muje|mujhse|ujse|mein|me|hai|hain|he|aur|nahi|karo|kr|karke|pe|par|chahiye|dikhao|hindi|hindime|hinglish|baat|bolo)\b",
            q,
        ))
        if hinglish_hits >= 2 or re.search(r"(?i)\b(?:hindi\s*me|hindime|hinglish)\b", q):
            return {
                "lang_key": "hinglish",
                "name": "Hinglish (clear Roman Hindi + English technical terms)",
                "needs_english_search": True,
                "insufficient": "Is sawal ka sidha jawab aapke workspace ke saved papers me nahi mila.",
            }
        return {
            "lang_key": "english",
            "name": "the exact same language as the user's question (English)",
            "needs_english_search": False,
            "insufficient": "I could not find direct evidence for this question in the saved papers of your workspace.",
        }

    async def prepare_retrieval_query(self, query: str, provider_override: Optional[str] = None) -> str:
        """
        Convert non-English or Hinglish questions into English academic search keywords
        for English vector + full-text retrieval while keeping the user's original query for answering.
        """
        profile = self._detect_language_profile(query)
        if not profile["needs_english_search"]:
            return query

        target_provider = provider_override or self.provider
        sys_p = (
            "Extract 3 to 6 concise English academic search keywords for this question over saved research papers "
            "('workspace' means the saved research paper collection, NOT an office desk). "
            "Output ONLY space-separated keywords on one line, with zero extra explanation."
        )
        usr_p = f"Question: {query}"

        translated: Optional[str] = None
        try:
            if target_provider == "gemini" and self.gemini_api_key:
                translated = await self._call_gemini(sys_p, usr_p)
            elif target_provider == "groq" and self.groq_api_key:
                translated = await self._call_groq(sys_p, usr_p)
            elif target_provider == "cloudflare" and self.cloudflare_account_id and self.cloudflare_api_token:
                translated = await self._call_cloudflare(sys_p, usr_p, max_tokens=30)
            elif target_provider == "openai" and self.openai_api_key:
                from openai import AsyncOpenAI
                client = AsyncOpenAI(api_key=self.openai_api_key)
                resp = await client.chat.completions.create(
                    model=self.openai_model,
                    messages=[{"role": "system", "content": sys_p}, {"role": "user", "content": usr_p}],
                    temperature=0.0,
                    max_tokens=30,
                )
                translated = resp.choices[0].message.content
            elif target_provider == "ollama":
                translated = await self._call_ollama(sys_p, usr_p, max_tokens=30)
        except Exception:
            translated = None

        if translated:
            clean = re.sub(r"[,:;.\n]+", " ", translated)
            words = [w for w in clean.split() if len(w) >= 2][:6]
            if words:
                return f"{' '.join(words)} {query}"
        return query

    @staticmethod
    def format_paper_references(workspace_papers: Optional[List[str]], lang_key: str) -> str:
        if not workspace_papers:
            if lang_key == "hindi":
                return "\n\nअभी इस वर्कस्पेस में कोई पेपर सेव नहीं है। पहले **Global Paper Discovery** या **PDF Upload** से पेपर जोड़ें।"
            if lang_key == "hinglish":
                return "\n\nAbhi is workspace me koi paper saved nahi hai. Pehle **Global Paper Discovery** ya **PDF Upload** se paper add karein."
            return "\n\nNo papers are saved in this workspace yet. Add papers from **Global Paper Discovery** or **PDF Upload** first."

        titles = workspace_papers[:7]
        if lang_key == "hindi":
            header = "\n\nआप अपनी वर्कस्पेस में मौजूद इन सेव्ड पेपर्स के बारे में पूछ सकते हैं:"
        elif lang_key == "hinglish":
            header = "\n\nAap apne workspace ke in saved papers ke baare me pooch sakte ho:"
        else:
            header = "\n\nYou can ask questions about any of these saved papers in your workspace:"
        lines = [f"{i}. **{t}**" for i, t in enumerate(titles, 1)]
        return header + "\n" + "\n".join(lines)

    async def generate_grounded_answer(
        self,
        query: str,
        retrieved_passages: List[Dict[str, Any]],
        provider_override: Optional[str] = None,
        workspace_papers: Optional[List[str]] = None,
        retrieval_query: Optional[str] = None,
        compressed_context: Optional[str] = None,
        evidence_summary: Optional[Dict[str, Any]] = None,
        query_intent: Optional[str] = None,
        strict_verification_retry: bool = False,
        workspace_catalog: Optional[str] = None,
        version_guidance: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Generate answer grounded strictly in retrieved passages using the active provider
        (OpenAI, Google Gemini, Groq, or Ollama) with Layer 6 structured synthesis and fallback.
        """
        lang_profile = self._detect_language_profile(query)
        lang_key = lang_profile.get("lang_key", "english")

        if not retrieved_passages:
            return {
                "answer": lang_profile["insufficient"] + self.format_paper_references(workspace_papers, lang_key),
                "citations": [],
                "insufficient_evidence": True,
            }

        # Check ground-truth semantic + lexical support before synthesis (FR-05)
        check_text = retrieval_query or query or ""
        q_tokens = set(re.findall(r"[a-z0-9]{3,}", check_text.lower())) - {
            "what", "which", "where", "when", "these", "those", "there", "their", "about", "paper", "papers",
            "kya", "hai", "hain", "muje", "mujhe", "bata", "batao", "isme", "esme", "hindi", "hinglish",
        }
        max_dense = max((float(p.get("dense_score") or 0.0) for p in retrieved_passages), default=0.0)
        max_sparse = max((float(p.get("sparse_score") or 0.0) for p in retrieved_passages), default=0.0)
        catalog_lower = (workspace_catalog or "").lower()
        has_token_overlap = any(
            bool(q_tokens & set(re.findall(r"[a-z0-9]{3,}", str(p.get("content", "")).lower())))
            for p in retrieved_passages
        ) if q_tokens else True
        if not has_token_overlap and catalog_lower and q_tokens:
            has_token_overlap = bool(q_tokens & set(re.findall(r"[a-z0-9]{3,}", catalog_lower)))
        is_metadata_query = bool(
            workspace_catalog
            and re.search(r"\b(?:page|pages|section|sections|author|authors|doi|year|chunk|chunks|kitne|kitna|paper|papers|title)\b", query or "", re.IGNORECASE)
        )
        has_temporal_guidance = bool(version_guidance and version_guidance.strip())
        weak_evidence = (
            (not has_token_overlap)
            and (not is_metadata_query)
            and (not has_temporal_guidance)
            and (max_dense < 0.52)
            and (max_sparse <= 0.0)
        )
        if weak_evidence:
            return {
                "answer": lang_profile["insufficient"] + self.format_paper_references(workspace_papers, lang_key),
                "citations": [],
                "insufficient_evidence": True,
            }

        target_provider = provider_override or self.provider
        max_passage_chars = 1100 if target_provider == "ollama" else 1600

        if compressed_context and compressed_context.strip():
            context_str = compressed_context
        else:
            passages_str = "\n\n".join([
                f"[Source {i+1} | Paper: {p.get('paper', {}).get('title', 'Paper')} | Version: {p.get('version_label') or 'v1'} | Page {p.get('page_number', 1)} | Section: {p.get('section_name', 'Text')} | Paragraph #{p.get('paragraph_number') or ((p.get('chunk_index') or 0) + 1)}]\n{str(p.get('content', ''))[:max_passage_chars]}"
                for i, p in enumerate(retrieved_passages)
            ])
            context_str = f"{workspace_catalog}\n\n{passages_str}" if workspace_catalog else passages_str

        if version_guidance and version_guidance.strip():
            context_str = f"{version_guidance.strip()}\n\n{context_str}"

        has_counter = bool(evidence_summary and evidence_summary.get("counter_evidence_count", 0) > 0)
        structured_intents = {
            "single_paper_summary",
            "multi_paper_comparison",
            "methodology_comparison",
            "contradiction_analysis",
            "research_gap_identification",
            "multi_hop_reasoning",
            "research_limitations",
        }
        use_structured_sections = (query_intent in structured_intents) or len({
            p.get("paper_id") for p in retrieved_passages if p.get("paper_id")
        }) >= 2

        extra_rules: List[str] = [
            "6. VERIFIED WORKSPACE METADATA & CONCISE STYLE: If a 'Verified Workspace Paper Catalog' is provided in context, use it for exact page counts, chunk counts, section lists, authors, years, and DOIs. Answer directly without repeating the user's question or duplicating bullet lists.",
            "7. VERSION PROVENANCE & SAFETY: Preserve exact document Version labels (e.g. [Paper — Version 1 — Page 5]). Never mix claims from different versions without stating each version clearly, and highlight any Retraction or Correction notice prominently.",
            "8. TABLE & FIGURE PRECISION: Never merge or confuse items from two adjacent tables or figures on the same page (e.g., if Table 13 lists endpoints and Table 14 lists Neo4j/Qdrant, keep their attributions strictly separate). When describing methodology/architecture, summarize the core Methodology / Framework / Pipeline stages FIRST before mentioning experimental setup tables.",
        ]
        if has_counter or compressed_context or use_structured_sections:
            extra_rules.append(
                "7. LAYER 6 STRUCTURED SYNTHESIS: Clearly separate directly supported findings from open questions. Only include sections (e.g., Comparison, Contradictions, Limitations) that are directly relevant to what the user asked — do NOT add filler headings just to say 'no information'."
            )
        if use_structured_sections:
            extra_rules.append(
                "8. FORMATTING: Use concise Markdown subheadings matching the user's question parts, clear bullet points with inline citations like [Source 1 — Page 4], and a brief 1-2 sentence takeaway only if helpful."
            )
        if strict_verification_retry:
            extra_rules.append(
                f"9. STRICT VERIFICATION MODE: You may ONLY cite [Source 1] through [Source {len(retrieved_passages)}] with exact matching Page numbers from the context. Do NOT mention any number, metric, or percentage unless it appears verbatim in the cited source passage or Verified Workspace Paper Catalog."
            )

        if query and re.search(r"\b(?:graph\w*|garaph\w*|figure\w*|fig\.?\s*\d*|chart\w*|diagram\w*|plot\w*)\b", query, re.IGNORECASE):
            extra_rules.append(
                "10. GRAPHS & FIGURES REPORTING: If an 'Extracted Paper Figures & Graphs' section appears in context, clearly list each matching Figure/Graph with its Paper Title, Page Number, Figure Label, and what it depicts."
            )

        system_prompt = (
            "You are a helpful, rigorous Academic Research Assistant.\n"
            "STRICT RULES:\n"
            "1. GROUNDING ONLY: Answer ONLY using facts explicitly present in the Retrieved Academic Context below. Do NOT invent claims, datasets, metrics, or outside knowledge.\n"
            "2. INSUFFICIENT EVIDENCE: If the provided passages and metadata do not answer the question, clearly say that the workspace papers do not contain that information.\n"
            f"3. LANGUAGE MIRRORING: Respond strictly in {lang_profile['name']}. Keep technical terms accurate while matching the user's language.\n"
            "4. CLEAN STRUCTURE & FORMATTING: Use clean Markdown headings (### Heading), blank lines between sections, bold key terms, and crisp bullet points.\n"
            "5. PAGE & PARAGRAPH CITATIONS: Support every key point with exact source tags showing Source number, Page, Section, and Paragraph, e.g. [Source 1 — Page 2, Section: Abstract, Paragraph #1]."
            + ("\n" + "\n".join(extra_rules) if extra_rules else "")
        )

        user_prompt = f"User Question: {query}\n\nRetrieved Academic Context:\n{context_str}"

        # Build ordered provider attempt list: preferred provider first, then other configured cloud providers
        ordered_providers: List[str] = []
        if target_provider in VALID_PROVIDERS:
            ordered_providers.append(target_provider)
        for fallback_p in ("cloudflare", "gemini", "groq", "openai"):
            if fallback_p not in ordered_providers:
                ordered_providers.append(fallback_p)

        for prov in ordered_providers:
            if prov == "cloudflare" and self.cloudflare_account_id and self.cloudflare_api_token:
                try:
                    cf_res = await self._call_cloudflare(system_prompt, user_prompt)
                    if cf_res:
                        return {"answer": cf_res, "provider": "cloudflare"}
                except Exception as e:
                    print(f"Cloudflare Workers AI call error: {e}. Trying fallback.")
            elif prov == "gemini" and self.gemini_api_key:
                try:
                    gemini_res = await self._call_gemini(system_prompt, user_prompt)
                    if gemini_res:
                        return {"answer": gemini_res, "provider": "gemini"}
                except Exception as e:
                    print(f"Gemini call error: {e}. Trying fallback.")
            elif prov == "groq" and self.groq_api_key:
                try:
                    groq_res = await self._call_groq(system_prompt, user_prompt)
                    if groq_res:
                        return {"answer": groq_res, "provider": "groq"}
                except Exception as e:
                    print(f"Groq call error: {e}. Trying fallback.")
            elif prov == "openai" and self.openai_api_key:
                try:
                    from openai import AsyncOpenAI
                    client = AsyncOpenAI(api_key=self.openai_api_key)
                    response = await client.chat.completions.create(
                        model=self.openai_model,
                        messages=[
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        temperature=0.2
                    )
                    answer_text = response.choices[0].message.content
                    return {"answer": answer_text, "provider": "openai"}
                except Exception as e:
                    print(f"OpenAI call error: {e}. Falling back.")
            elif prov == "ollama" and target_provider == "ollama":
                try:
                    ollama_res = await self._call_ollama(system_prompt, user_prompt)
                    if ollama_res:
                        return {"answer": ollama_res, "provider": "ollama"}
                except Exception as e:
                    print(f"Ollama call error: {type(e).__name__}: {e}.")

        # 5. Deterministic fallback synthesis (localized cleanly for Hindi / Hinglish / English)
        if lang_key == "hindi":
            intro = f"आपकी वर्कस्पेस में मौजूद **{len(retrieved_passages)}** प्रासंगिक सेक्शन के आधार पर मुख्य जानकारी:\n"
            outro = "\n\nपूरा संदर्भ और पेज उद्धरण देखने के लिए नीचे दिए गए **Citation Cards** पर क्लिक करें।"
        elif lang_key == "hinglish":
            intro = f"Aapke workspace ke **{len(retrieved_passages)}** relevant paper passages ke base par mukhya jankari:\n"
            outro = "\n\nPoora context aur exact page dekhne ke liye niche diye **Citation Cards** par click karein."
        else:
            intro = f"Based on **{len(retrieved_passages)}** relevant passages from your indexed workspace papers:\n"
            outro = "\n\nClick any **Citation Card** below to inspect the exact paper page and verbatim excerpt."

        synthesis_lines = [intro]
        if version_guidance and version_guidance.strip():
            synthesis_lines.append(version_guidance.strip())
        for idx, passage in enumerate(retrieved_passages[:4]):
            paper_title = passage.get("paper", {}).get("title", "Indexed Paper")
            page_num = passage.get("page_number", 1)
            sec = passage.get("section_name", "Content")
            v_num = passage.get("version_number")
            v_lbl = passage.get("version_label") or (f"Version {v_num}" if v_num is not None else "Version 1")
            ver_display = f"Version {v_num}" if v_num is not None else v_lbl
            excerpt = str(passage.get("content", "")).strip()[:240]
            synthesis_lines.append(
                f"- **[Source {idx+1}] ([{paper_title} — {ver_display} — Page {page_num}], {sec})**: \"{excerpt}...\""
            )

        synthesis_lines.append(outro)

        return {"answer": "\n".join(synthesis_lines), "provider": "deterministic-offline", "insufficient_evidence": False}

    def has_configured_provider(self, provider_override: Optional[str] = None) -> bool:
        target = provider_override or self._default_provider
        if target == "openai":
            return bool(self.openai_api_key)
        if target == "gemini":
            return bool(self.gemini_api_key)
        if target == "groq":
            return bool(self.groq_api_key)
        if target == "cloudflare":
            return bool(self.cloudflare_account_id and self.cloudflare_api_token)
        if target == "ollama":
            return bool(self.ollama_base_url)
        return False

    def get_model_name(self, provider_name: Optional[str] = None) -> str:
        target = provider_name or self._default_provider
        if target == "gemini":
            return self.gemini_model
        if target == "groq":
            return self.groq_model
        if target == "cloudflare":
            return self.cloudflare_model
        if target == "ollama":
            return self.ollama_model
        return self.openai_model

    @staticmethod
    def _parse_json_payload(raw_text: str) -> Dict[str, Any]:
        if not raw_text or not raw_text.strip():
            raise LLMProviderError("Provider returned an empty response.")
        cleaned = raw_text.strip()
        # Strip optional markdown JSON fences cleanly
        fence_match = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", cleaned, flags=re.IGNORECASE)
        if fence_match:
            cleaned = fence_match.group(1).strip()
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise LLMProviderError(f"Malformed JSON from LLM provider: {exc}") from exc
        if not isinstance(parsed, dict):
            raise LLMProviderError("Structured extraction expected a top-level JSON object.")
        return parsed

    async def generate_structured_json(
        self,
        system_prompt: str,
        user_prompt: str,
        provider_override: Optional[str] = None,
        timeout_seconds: float = 35.0,
    ) -> Tuple[Dict[str, Any], str, str]:
        """
        Execute a structured JSON-mode call against the selected LLM provider.
        Returns (parsed_json_dict, provider_used, model_used).
        Never fabricates fallback data on failure.
        """
        target_provider = (provider_override or self.provider).strip().lower()
        if target_provider not in VALID_PROVIDERS:
            raise LLMProviderError(f"Unsupported LLM provider: {target_provider}", retryable=False)

        if target_provider == "openai":
            if not self.openai_api_key:
                raise LLMProviderError("OpenAI provider selected but OPENAI_API_KEY is not configured.", retryable=False)
            try:
                from openai import AsyncOpenAI
                client = AsyncOpenAI(api_key=self.openai_api_key, timeout=timeout_seconds)
                response = await client.chat.completions.create(
                    model=self.openai_model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=0.0,
                    response_format={"type": "json_object"},
                )
                raw = response.choices[0].message.content or ""
                return self._parse_json_payload(raw), "openai", self.openai_model
            except LLMProviderError:
                raise
            except Exception as exc:
                err_name = type(exc).__name__
                is_auth_err = err_name in ("AuthenticationError", "PermissionDeniedError")
                raise LLMProviderError(
                    f"OpenAI structured generation failed: {err_name}",
                    retryable=not is_auth_err,
                ) from exc

        if target_provider == "gemini":
            if not self.gemini_api_key:
                raise LLMProviderError("Gemini provider selected but GEMINI_API_KEY is not configured.", retryable=False)
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_model}:generateContent?key={self.gemini_api_key}"
            payload = {
                "contents": [{"parts": [{"text": f"{system_prompt}\n\n{user_prompt}"}]}],
                "generationConfig": {
                    "temperature": 0.0,
                    "maxOutputTokens": 4096,
                    "responseMimeType": "application/json",
                },
            }
            try:
                async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                    resp = await client.post(url, json=payload)
                if resp.status_code != 200:
                    raise LLMProviderError(
                        f"Gemini HTTP {resp.status_code}",
                        retryable=resp.status_code not in (400, 401, 403, 404),
                    )
                data = resp.json()
                candidates = data.get("candidates") or []
                if not candidates or "content" not in candidates[0]:
                    raise LLMProviderError("Gemini returned empty candidates or safety block")
                raw = candidates[0]["content"]["parts"][0]["text"]
                return self._parse_json_payload(raw), "gemini", self.gemini_model
            except LLMProviderError:
                raise
            except Exception as exc:
                raise LLMProviderError(f"Gemini structured generation failed: {type(exc).__name__}") from exc

        if target_provider == "groq":
            if not self.groq_api_key:
                raise LLMProviderError("Groq provider selected but GROQ_API_KEY is not configured.", retryable=False)
            url = "https://api.groq.com/openai/v1/chat/completions"
            headers = {
                "Authorization": f"Bearer {self.groq_api_key}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": self.groq_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
            }
            try:
                async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                    resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code != 200:
                    raise LLMProviderError(
                        f"Groq HTTP {resp.status_code}",
                        retryable=resp.status_code not in (401, 403),
                    )
                data = resp.json()
                raw = data["choices"][0]["message"]["content"]
                return self._parse_json_payload(raw), "groq", self.groq_model
            except LLMProviderError:
                raise
            except Exception as exc:
                raise LLMProviderError(f"Groq structured generation failed: {type(exc).__name__}") from exc

        if target_provider == "cloudflare":
            if not self.cloudflare_account_id or not self.cloudflare_api_token:
                raise LLMProviderError(
                    "Cloudflare provider selected but CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN is not configured.",
                    retryable=False,
                )
            url = f"https://api.cloudflare.com/client/v4/accounts/{self.cloudflare_account_id.strip()}/ai/run/{self.cloudflare_model.strip()}"
            headers = {
                "Authorization": f"Bearer {self.cloudflare_api_token.strip()}",
                "Content-Type": "application/json",
            }
            payload = {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.0,
                "max_tokens": 2048,
                "response_format": {"type": "json_object"},
            }
            try:
                async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                    resp = await client.post(url, headers=headers, json=payload)
                    if resp.status_code == 400 and "response_format" in (resp.text or "").lower():
                        payload.pop("response_format", None)
                        resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code != 200:
                    raise LLMProviderError(
                        f"Cloudflare HTTP {resp.status_code}",
                        retryable=resp.status_code not in (401, 403),
                    )
                raw = self._extract_cloudflare_text(resp.json())
                return self._parse_json_payload(raw), "cloudflare", self.cloudflare_model
            except LLMProviderError:
                raise
            except Exception as exc:
                raise LLMProviderError(f"Cloudflare structured generation failed: {type(exc).__name__}") from exc

        # Ollama local provider (serialize slot access, keep model warm, allow local inference budget)
        url = f"{self.ollama_base_url.rstrip('/')}/api/generate"
        payload = {
            "model": self.ollama_model,
            "prompt": f"{system_prompt}\n\n{user_prompt}",
            "format": "json",
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.0},
        }
        try:
            ollama_timeout = max(timeout_seconds, 240.0)
            async with self._get_ollama_lock():
                async with httpx.AsyncClient(timeout=ollama_timeout) as client:
                    resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                raise LLMProviderError(
                    f"Ollama HTTP {resp.status_code}",
                    retryable=resp.status_code != 404,
                )
            raw = resp.json().get("response", "")
            return self._parse_json_payload(raw), "ollama", self.ollama_model
        except LLMProviderError:
            raise
        except Exception as exc:
            raise LLMProviderError(f"Ollama structured generation failed: {type(exc).__name__}") from exc

    async def _call_gemini(self, system_prompt: str, user_prompt: str) -> Optional[str]:
        """Call Google Gemini Generative Language REST API."""
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_model}:generateContent?key={self.gemini_api_key}"
        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": f"{system_prompt}\n\n{user_prompt}"}
                    ]
                }
            ],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 2048
            }
        }
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                return data["candidates"][0]["content"]["parts"][0]["text"]
            else:
                print(f"Gemini API returned {resp.status_code}: {resp.text}")
                return None

    async def _call_groq(self, system_prompt: str, user_prompt: str) -> Optional[str]:
        """Call Groq OpenAI-compatible fast REST API."""
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.groq_api_key}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": self.groq_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            "temperature": 0.2
        }
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                return data["choices"][0]["message"]["content"]
            else:
                print(f"Groq API returned {resp.status_code}: {resp.text}")
                return None

    @staticmethod
    def _extract_cloudflare_text(data: Dict[str, Any]) -> str:
        """Extract assistant text cleanly from both Cloudflare /ai/run and OpenAI-style responses."""
        if not isinstance(data, dict):
            return ""
        if "choices" in data and data["choices"]:
            return (data["choices"][0].get("message") or {}).get("content") or ""
        result = data.get("result") or {}
        if isinstance(result, dict):
            if "choices" in result and result["choices"]:
                return (result["choices"][0].get("message") or {}).get("content") or ""
            if "response" in result and result["response"]:
                return str(result["response"])
        return ""

    async def _call_cloudflare(self, system_prompt: str, user_prompt: str, max_tokens: int = 1024) -> Optional[str]:
        """Call Cloudflare Workers AI native /ai/run endpoint."""
        if not self.cloudflare_account_id or not self.cloudflare_api_token:
            return None
        url = f"https://api.cloudflare.com/client/v4/accounts/{self.cloudflare_account_id.strip()}/ai/run/{self.cloudflare_model.strip()}"
        headers = {
            "Authorization": f"Bearer {self.cloudflare_api_token.strip()}",
            "Content-Type": "application/json",
        }
        payload = {
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "max_tokens": max_tokens,
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code == 200:
                text = self._extract_cloudflare_text(resp.json())
                return text or None
            print(f"Cloudflare Workers AI returned {resp.status_code}: {resp.text}")
            return None

    async def _call_ollama(self, system_prompt: str, user_prompt: str, max_tokens: int = 550) -> Optional[str]:
        """Call local Ollama REST /api/chat endpoint so chat templates & multilingual rules work cleanly."""
        url = f"{self.ollama_base_url.rstrip('/')}/api/chat"
        payload = {
            "model": self.ollama_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.2, "num_predict": max_tokens},
        }
        async with self._get_ollama_lock():
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    msg = data.get("message") or {}
                    return msg.get("content") or data.get("response")
                return None

llm_service = LLMService()

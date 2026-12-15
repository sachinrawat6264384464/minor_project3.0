from typing import List, Dict, Any, Optional, Tuple
import asyncio
import json
import re
import threading
import httpx
from app.core.config import settings

VALID_PROVIDERS = {"openai", "gemini", "groq", "ollama"}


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
                "id": "ollama",
                "name": "Ollama (Local Private LLM)",
                "active": current == "ollama",
                "configured": True,
                "model": self.ollama_model
            }
        ]

    async def generate_grounded_answer(
        self,
        query: str,
        retrieved_passages: List[Dict[str, Any]],
        provider_override: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Generate answer grounded strictly in retrieved passages using the active provider
        (OpenAI, Google Gemini, Groq, or Ollama) with robust fallback.
        """
        if not retrieved_passages:
            return {
                "answer": "Insufficient evidence found in the indexed paper collection to answer this question accurately.",
                "citations": []
            }

        target_provider = provider_override or self.provider
        max_passage_chars = 900 if target_provider == "ollama" else 1600

        context_str = "\n\n".join([
            f"[Source {i+1} | Paper: {p.get('paper', {}).get('title', 'Paper')} | Page {p.get('page_number', 1)} | Section: {p.get('section_name', 'Text')}]\n{str(p.get('content', ''))[:max_passage_chars]}"
            for i, p in enumerate(retrieved_passages)
        ])

        system_prompt = (
            "You are a principal academic research scientist and peer-reviewer. "
            "Answer the user query strictly using the provided context passages. "
            "Do not hallucinate facts or citations. Every claim must reference the passage numbers [Source X]. "
            "If the provided context does not contain sufficient evidence, explicitly state that evidence is insufficient. "
            "Always respond in clear, concise academic English."
        )

        user_prompt = f"User Query: {query}\n\nRetrieved Academic Context:\n{context_str}"

        # Build ordered provider attempt list: preferred provider first, then other configured cloud providers
        ordered_providers: List[str] = []
        if target_provider in VALID_PROVIDERS:
            ordered_providers.append(target_provider)
        for fallback_p in ("gemini", "groq", "openai"):
            if fallback_p not in ordered_providers:
                ordered_providers.append(fallback_p)

        for prov in ordered_providers:
            if prov == "gemini" and self.gemini_api_key:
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

        # 5. Deterministic fallback synthesis
        synthesis_lines = [
            f"Based on the analysis of {len(retrieved_passages)} retrieved passages from your indexed collection:\n",
        ]
        for idx, passage in enumerate(retrieved_passages[:3]):
            paper_title = passage.get("paper", {}).get("title", "Indexed Paper")
            page_num = passage.get("page_number", 1)
            sec = passage.get("section_name", "Content")
            excerpt = passage.get("content", "")[:200]
            synthesis_lines.append(f"• **[Source {idx+1}] ({paper_title}, Page {page_num} - {sec})**: \"{excerpt}...\"")
        
        synthesis_lines.append(
            f"\n\n*Synthesis regarding '{query}'*: The literature highlights key empirical findings in the sections above. "
            "Refer to the source citations below for full section context."
        )

        return {"answer": "\n".join(synthesis_lines), "provider": "deterministic-offline"}

    def has_configured_provider(self, provider_override: Optional[str] = None) -> bool:
        target = provider_override or self._default_provider
        if target == "openai":
            return bool(self.openai_api_key)
        if target == "gemini":
            return bool(self.gemini_api_key)
        if target == "groq":
            return bool(self.groq_api_key)
        if target == "ollama":
            return bool(self.ollama_base_url)
        return False

    def get_model_name(self, provider_name: Optional[str] = None) -> str:
        target = provider_name or self._default_provider
        if target == "gemini":
            return self.gemini_model
        if target == "groq":
            return self.groq_model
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

    async def _call_ollama(self, system_prompt: str, user_prompt: str) -> Optional[str]:
        """Call local Ollama REST API."""
        url = f"{self.ollama_base_url.rstrip('/')}/api/generate"
        payload = {
            "model": self.ollama_model,
            "prompt": f"{system_prompt}\n\n{user_prompt}",
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.2, "num_predict": 320},
        }
        async with self._get_ollama_lock():
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    return data.get("response")
                return None

llm_service = LLMService()

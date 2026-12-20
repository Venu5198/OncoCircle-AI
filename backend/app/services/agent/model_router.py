"""ModelRouter: routes chat/tool completions to Grok (xAI), Ollama, or deterministic fallback."""

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

from backend.app.config import get_settings
from backend.app.services.crypto_service import scrub_pii_for_ai

logger = logging.getLogger(__name__)


@dataclass
class ModelToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ModelReply:
    content: str
    tool_calls: list[ModelToolCall] = field(default_factory=list)
    model_used: str = "deterministic"


class ModelRouter:
    """Selects and invokes the configured LLM backend (Grok API, Ollama, or deterministic)."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_llm_configured(self) -> bool:
        if not self.settings.ai_enabled:
            return False
        if self.settings.ai_provider in ("grok", "groq"):
            return bool(self.settings.grok_api_key.strip())
        if self.settings.ai_provider == "ollama":
            return True
        return False

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: Optional[list[dict[str, Any]]] = None,
        preferred_model: Optional[str] = None,
    ) -> ModelReply:
        provider = self.settings.ai_provider.lower().strip()
        if not self.settings.ai_enabled or provider == "deterministic":
            return ModelReply(content="", tool_calls=[], model_used="deterministic")

        if provider in ("grok", "groq"):
            api_key = self.settings.grok_api_key.strip()
            if not api_key:
                return ModelReply(content="", tool_calls=[], model_used="deterministic")
            base_url = self.settings.grok_base_url
            if api_key.startswith("gsk_") and "api.x.ai" in base_url:
                base_url = "https://api.groq.com/openai/v1"
            model = preferred_model or self.settings.grok_model
            if "groq.com" in base_url and model.startswith("grok-"):
                model = self.settings.grok_model
            scrubbed_messages: list[dict[str, Any]] = []
            for m in messages:
                content = m.get("content")
                if isinstance(content, str):
                    clean_txt, _ = scrub_pii_for_ai(content)
                    scrubbed_messages.append({**m, "content": clean_txt})
                else:
                    scrubbed_messages.append(m)
            return await self._call_openai_compatible(
                base_url=base_url,
                api_key=api_key,
                model=model,
                messages=scrubbed_messages,
                tools=tools,
            )

        if provider == "ollama":
            model = preferred_model or self.settings.ollama_model
            return await self._call_ollama(
                base_url=self.settings.ollama_base_url,
                model=model,
                messages=messages,
                tools=tools,
            )

        return ModelReply(content="", tool_calls=[], model_used="deterministic")

    async def _call_openai_compatible(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, Any]],
        tools: Optional[list[dict[str, Any]]],
    ) -> ModelReply:
        import json

        url = f"{base_url.rstrip('/')}/chat/completions"
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.3,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=self.settings.ai_request_timeout_seconds) as client:
            resp = await client.post(url, json=payload, headers=headers)
            if resp.status_code == 429:
                import asyncio

                retry_after = float(resp.headers.get("retry-after", "1.5") or "1.5")
                await asyncio.sleep(min(max(retry_after, 0.5), 4.0))
                resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()

        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        content = msg.get("content") or ""
        parsed_calls: list[ModelToolCall] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception:
                args = {}
            parsed_calls.append(
                ModelToolCall(
                    id=tc.get("id") or "call_1",
                    name=fn.get("name") or "",
                    arguments=args,
                )
            )
        return ModelReply(content=content, tool_calls=parsed_calls, model_used=data.get("model") or model)

    async def _call_ollama(
        self,
        *,
        base_url: str,
        model: str,
        messages: list[dict[str, Any]],
        tools: Optional[list[dict[str, Any]]],
    ) -> ModelReply:
        url = f"{base_url.rstrip('/')}/api/chat"
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools

        async with httpx.AsyncClient(timeout=self.settings.ai_request_timeout_seconds) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()

        msg = data.get("message") or {}
        content = msg.get("content") or ""
        parsed_calls: list[ModelToolCall] = []
        for idx, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            parsed_calls.append(
                ModelToolCall(
                    id=f"ollama_{idx}",
                    name=fn.get("name") or "",
                    arguments=fn.get("arguments") or {},
                )
            )
        return ModelReply(content=content, tool_calls=parsed_calls, model_used=model)

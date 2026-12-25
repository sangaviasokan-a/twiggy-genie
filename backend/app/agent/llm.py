"""Provider-agnostic tool-calling LLM client.

Supported providers (all via HTTPS, chosen by ``LLM_PROVIDER``):
  * ``openai``    — OpenAI Chat Completions
  * ``sarvam``    — Sarvam AI (OpenAI-compatible endpoint)
  * ``gemini``    — Google Gemini OpenAI-compatible endpoint
  * ``anthropic`` — Anthropic Messages API
  * ``offline``   — no network; the deterministic planner is used instead

Nothing here is exercised without an API key. When ``LLM_PROVIDER=offline``
(the default) the agent uses ``agent.planner``, which needs no network at all.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.config import settings

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "sarvam": "https://api.sarvam.ai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "anthropic": "https://api.anthropic.com/v1",
}

# Used only when LLM_MODEL is left empty. Gemini's model IDs change often, so
# set LLM_MODEL explicitly if this one has been retired for your key.
DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "gemini": "gemini-2.5-flash",
}


@dataclass
class LLMToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMReply:
    content: str = ""
    tool_calls: list[LLMToolCall] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_calls)


class LLMError(RuntimeError):
    pass


class LLMClient:
    """Base interface."""

    provider: str = "offline"

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMReply:  # pragma: no cover
        raise NotImplementedError


class OpenAICompatibleClient(LLMClient):
    def __init__(self, provider: str, api_key: str, model: str, base_url: str | None = None):
        self.provider = provider
        self.api_key = api_key
        self.model = model
        self.base_url = (base_url or DEFAULT_BASE_URLS[provider]).rstrip("/")

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMReply:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
        }
        if tools:
            payload["tools"] = [{"type": "function", "function": t} for t in tools]
            payload["tool_choice"] = "auto"

        try:
            with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
                response = client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise LLMError(f"{self.provider} request failed: {exc}") from exc

        if response.status_code >= 400:
            raise LLMError(f"{self.provider} returned {response.status_code}: {response.text[:400]}")

        data = response.json()
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        calls: list[LLMToolCall] = []
        for i, call in enumerate(message.get("tool_calls") or []):
            fn = call.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                args = {}
            calls.append(LLMToolCall(id=call.get("id") or f"call_{i}", name=fn.get("name", ""), arguments=args))
        return LLMReply(content=message.get("content") or "", tool_calls=calls, raw=data)


class AnthropicClient(LLMClient):
    provider = "anthropic"

    def __init__(self, api_key: str, model: str, base_url: str | None = None):
        self.api_key = api_key
        self.model = model
        self.base_url = (base_url or DEFAULT_BASE_URLS["anthropic"]).rstrip("/")

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMReply:
        system_parts = [m["content"] for m in messages if m["role"] == "system"]
        converted: list[dict] = []
        for m in messages:
            if m["role"] == "system":
                continue
            if m["role"] == "tool":
                converted.append({
                    "role": "user",
                    "content": [{
                        "type": "tool_result",
                        "tool_use_id": m.get("tool_call_id", ""),
                        "content": m.get("content", ""),
                    }],
                })
            elif m["role"] == "assistant" and m.get("tool_calls"):
                blocks: list[dict] = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": m["content"]})
                for call in m["tool_calls"]:
                    blocks.append({
                        "type": "tool_use",
                        "id": call["id"],
                        "name": call["name"],
                        "input": call.get("arguments", {}),
                    })
                converted.append({"role": "assistant", "content": blocks})
            else:
                converted.append({"role": m["role"], "content": m.get("content", "")})

        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": 1024,
            "messages": converted,
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)
        if tools:
            payload["tools"] = [
                {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "input_schema": t.get("parameters", {"type": "object", "properties": {}}),
                }
                for t in tools
            ]

        try:
            with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
                response = client.post(
                    f"{self.base_url}/messages",
                    headers={
                        "x-api-key": self.api_key,
                        "anthropic-version": "2023-06-01",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise LLMError(f"anthropic request failed: {exc}") from exc

        if response.status_code >= 400:
            raise LLMError(f"anthropic returned {response.status_code}: {response.text[:400]}")

        data = response.json()
        text_parts: list[str] = []
        calls: list[LLMToolCall] = []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text_parts.append(block.get("text", ""))
            elif block.get("type") == "tool_use":
                calls.append(LLMToolCall(id=block.get("id", ""), name=block.get("name", ""),
                                         arguments=block.get("input") or {}))
        return LLMReply(content="\n".join(text_parts).strip(), tool_calls=calls, raw=data)


def resolve_model(provider: str) -> str:
    """Explicit LLM_MODEL wins; otherwise fall back to the provider's default."""
    model = (settings.llm_model or "").strip()
    if model:
        return model
    if provider in DEFAULT_MODELS:
        return DEFAULT_MODELS[provider]
    raise LLMError(
        f"LLM_MODEL must be set explicitly for provider '{provider}'."
    )


def build_client() -> LLMClient | None:
    """Return a configured client, or None when running offline."""
    if not settings.llm_enabled:
        return None
    provider = settings.llm_provider.lower()
    model = resolve_model(provider)
    if provider == "anthropic":
        return AnthropicClient(settings.llm_api_key, model, settings.llm_base_url or None)
    if provider in {"openai", "sarvam", "gemini"}:
        return OpenAICompatibleClient(
            provider, settings.llm_api_key, model, settings.llm_base_url or None
        )
    raise LLMError(f"Unsupported LLM_PROVIDER '{settings.llm_provider}'")


def openai_tool_specs() -> list[dict]:
    """Tool specs in OpenAI function-calling format, derived from TOOL_SCHEMAS."""
    from app.services.tools import TOOL_SCHEMAS

    return [
        {
            "name": name,
            "description": spec["description"],
            "parameters": spec["input_schema"],
        }
        for name, spec in TOOL_SCHEMAS.items()
    ]

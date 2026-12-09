import json
import re
from dataclasses import dataclass

import httpx

from app.core.config import get_settings


@dataclass
class LLMResult:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    provider: str = "openai"


def extract_json(text: str):
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?", "", cleaned).strip()
        cleaned = re.sub(r"```$", "", cleaned).strip()
    object_at = cleaned.find("{")
    array_at = cleaned.find("[")
    if object_at == -1 and array_at == -1:
        raise ValueError("Model did not return JSON")
    if array_at != -1 and (object_at == -1 or array_at < object_at):
        start, end = array_at, cleaned.rfind("]")
    else:
        start, end = object_at, cleaned.rfind("}")
    if end < start:
        raise ValueError("Model did not return JSON")
    return json.loads(cleaned[start : end + 1])


def llm_cost(input_tokens: int, output_tokens: int) -> float:
    settings = get_settings()
    return (
        input_tokens * settings.llm_input_cost_per_million / 1_000_000
        + output_tokens * settings.llm_output_cost_per_million / 1_000_000
    )


class OpenAICompatibleLLM:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        client: httpx.Client | None = None,
        provider: str = "openai",
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.client = client or httpx.Client(timeout=90)
        self._owns_client = client is None
        self.provider = provider

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def complete(self, system: str, user: str) -> LLMResult:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if self.provider == "gemini":
            headers["x-goog-api-key"] = self.api_key
        response = self.client.post(
            f"{self.base_url}/chat/completions",
            headers=headers,
            json={
                "model": self.model,
                "temperature": 0.7,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
        if response.status_code >= 400:
            detail = response.text[:300]
            raise RuntimeError(f"LLM request failed ({response.status_code}) at {response.url}: {detail}")
        payload = response.json()
        message = payload["choices"][0]["message"]
        content = message.get("content")
        if isinstance(content, list):
            text = "".join(
                part.get("text", "") if isinstance(part, dict) else str(part) for part in content
            )
        else:
            text = str(content or "")
        usage = payload.get("usage") or {}
        return LLMResult(
            text=text,
            input_tokens=int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or usage.get("output_tokens") or 0),
            model=self.model,
            provider=self.provider,
        )


class GeminiLLM:
    """Native Gemini generateContent client. Used when the OpenAI key is empty."""

    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None):
        self.api_key = api_key
        self.model = model
        self.provider = "gemini"
        self.client = client or httpx.Client(timeout=90)
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def complete(self, system: str, user: str) -> LLMResult:
        response = self.client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            headers={"x-goog-api-key": self.api_key},
            json={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {"temperature": 0.7},
            },
        )
        if response.status_code >= 400:
            detail = response.text[:300]
            raise RuntimeError(f"Gemini request failed ({response.status_code}): {detail}")
        payload = response.json()
        parts = ((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
        usage = payload.get("usageMetadata") or {}
        return LLMResult(
            text=text,
            input_tokens=int(usage.get("promptTokenCount") or 0),
            output_tokens=int(usage.get("candidatesTokenCount") or 0),
            model=self.model,
            provider=self.provider,
        )


def maybe_llm() -> OpenAICompatibleLLM | GeminiLLM | None:
    """OpenAI stays the primary text client. Gemini is used only when that key is empty."""
    settings = get_settings()
    if settings.openai_api_key:
        return OpenAICompatibleLLM(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            model=settings.openai_model,
            provider="openai",
        )
    if settings.gemini_api_key:
        return GeminiLLM(api_key=settings.gemini_api_key, model=settings.gemini_model)
    return None

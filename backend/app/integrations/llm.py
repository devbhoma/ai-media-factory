import json
import hashlib
import logging
import re
import time
from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.core.tenant import ai_routes, ai_settings
from app.integrations.ai_tasks import CLOUD_ONLY, LOCAL_FIRST, LOCAL_ONLY, STORY_TASKS
from app.integrations.prices import text_price
from app.modules.work.context import checkpoint

logger = logging.getLogger(__name__)

# Statuses worth retrying: rate limits and temporary provider outages ("model overloaded").
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
RETRY_DELAYS = (2.0, 6.0, 15.0)  # seconds between attempts; tests set this to zeros
MAX_RETRY_AFTER = 30.0


class LLMError(RuntimeError):
    """A writing-model call failed. `message` is safe to show to users; it names the cause and what to do."""

    def __init__(self, message: str, *, provider: str, status: int | None = None, retryable: bool = False, detail: str = ""):
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.status = status
        self.retryable = retryable
        self.detail = detail


_PROVIDER_NAMES = {"openai": "OpenAI", "gemini": "Gemini"}
_KEY_SETTING = {"openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}
_MODEL_SETTING = {"openai": "OPENAI_MODEL", "gemini": "GEMINI_MODEL"}


def _provider_message(provider: str, model: str, status: int | None, detail: str) -> str:
    name = _PROVIDER_NAMES.get(provider, provider)
    if status is None:
        return f"Could not reach {name} ({detail}). Check the network connection and try again."
    if status == 402:
        return f"{name} credit is used up (HTTP 402). Top it up in Google AI Studio, or let the local model take over in Settings."
    if status == 429:
        return f"{name} rate limit or quota reached (HTTP 429). Wait a minute and try again, or check your plan's quota."
    if status in (500, 502, 503, 504):
        return f"{name} is overloaded or temporarily unavailable (HTTP {status}). This is usually brief; try again in a minute."
    if status in (401, 403):
        return f"{name} rejected the API key (HTTP {status}). Check {_KEY_SETTING.get(provider, 'the API key')}."
    if status == 404:
        return f"{name} could not find the model \"{model}\" (HTTP 404). Check {_MODEL_SETTING.get(provider, 'the model name')}."
    return f"{name} rejected the request (HTTP {status}): {detail[:160]}"


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return min(MAX_RETRY_AFTER, float(response.headers.get("retry-after", "")))
    except ValueError:
        return None


def _post(client: httpx.Client, url: str, *, provider: str, model: str, headers: dict, body: dict) -> dict:
    """POST with retries on rate limits, provider overloads, timeouts and dropped connections."""

    attempts = len(RETRY_DELAYS) + 1
    for attempt in range(attempts):
        last = attempt == attempts - 1
        try:
            response = client.post(url, headers=headers, json=body)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            if last:
                raise LLMError(_provider_message(provider, model, None, type(exc).__name__), provider=provider,
                               retryable=True, detail=str(exc)[:300]) from exc
            logger.warning("%s call failed (%s); retry %d/%d", provider, type(exc).__name__, attempt + 1, attempts - 1)
            time.sleep(RETRY_DELAYS[attempt])
            continue
        if response.status_code < 400:
            return response.json()
        detail = response.text[:300]
        retryable = response.status_code in RETRYABLE_STATUS
        if not retryable or last:
            raise LLMError(_provider_message(provider, model, response.status_code, detail), provider=provider,
                           status=response.status_code, retryable=retryable, detail=detail)
        wait = _retry_after(response) or RETRY_DELAYS[attempt]
        logger.warning("%s returned HTTP %d; retry %d/%d in %.0fs", provider, response.status_code, attempt + 1, attempts - 1, wait)
        time.sleep(wait)
    raise AssertionError("unreachable")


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


# For a Gemini model missing from the price table: a Flash model's 2027 price, so the estimate errs high.
UNKNOWN_GEMINI_PRICE = (1.50, 7.50)


def llm_cost(input_tokens: int, output_tokens: int, provider: str | None = None, model: str | None = None) -> float:
    """Estimated USD for one call. Gemini models use the price table (prices.py); rates set in .env win over it."""

    if provider == "ollama":
        return 0.0
    settings = get_settings()
    table = text_price(model or settings.gemini_model) if provider == "gemini" else None
    if provider == "gemini" and model and model == settings.gemini_story_model and model != settings.gemini_model \
            and settings.gemini_story_input_cost_per_million is not None:
        rate_in = settings.gemini_story_input_cost_per_million
        rate_out = settings.gemini_story_output_cost_per_million or rate_in
    elif provider == "gemini" and settings.gemini_input_cost_per_million is not None:
        rate_in = settings.gemini_input_cost_per_million
        rate_out = settings.gemini_output_cost_per_million if settings.gemini_output_cost_per_million is not None else rate_in
    elif provider == "gemini":
        if table is None:
            logger.warning("No price known for %s: add it to app/integrations/prices.py", model)
        rate_in, rate_out = table or UNKNOWN_GEMINI_PRICE
    else:
        rate_in, rate_out = settings.llm_input_cost_per_million, settings.llm_output_cost_per_million
    return input_tokens * rate_in / 1_000_000 + output_tokens * rate_out / 1_000_000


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

    def complete(self, system: str, user: str, *, temperature: float = 0.7) -> LLMResult:
        checkpoint()
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if self.provider == "gemini":
            headers["x-goog-api-key"] = self.api_key
        payload = _post(
            self.client,
            f"{self.base_url}/chat/completions",
            provider=self.provider,
            model=self.model,
            headers=headers,
            body={
                "model": self.model,
                "temperature": temperature,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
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

    def complete(self, system: str, user: str, *, images: list[bytes] | None = None, temperature: float = 0.7) -> LLMResult:
        """Text reply. `images` (JPEG bytes) are shown to the model before the text: used by the picture check."""
        checkpoint()
        import base64

        parts: list[dict] = [{"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(raw).decode()}}
                             for raw in (images or [])]
        parts.append({"text": user})
        payload = _post(
            self.client,
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            provider=self.provider,
            model=self.model,
            headers={"x-goog-api-key": self.api_key},
            body={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"temperature": temperature},
            },
        )
        candidate = (payload.get("candidates") or [{}])[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts if isinstance(part, dict))
        if not text.strip():
            reason = candidate.get("finishReason") or (payload.get("promptFeedback") or {}).get("blockReason") or "empty reply"
            raise LLMError(f"Gemini returned no text ({reason}). Try again, or rephrase the topic if it keeps happening.",
                           provider=self.provider, retryable=True, detail=str(reason))
        usage = payload.get("usageMetadata") or {}
        return LLMResult(
            text=text,
            input_tokens=int(usage.get("promptTokenCount") or 0),
            # Thinking tokens are billed as output but counted separately.
            output_tokens=int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0),
            model=self.model,
            provider=self.provider,
        )


EMBED_DIMENSIONS = 256


def gemini_embed(api_key: str, model: str, texts: list[str], *, client: httpx.Client | None = None) -> list[list[float]]:
    """Meaning vectors for texts (any language), one per text, normalised to length 1."""

    if not texts:
        return []
    own = client is None
    client = client or httpx.Client(timeout=60)
    try:
        payload = _post(
            client,
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents",
            provider="gemini", model=model, headers={"x-goog-api-key": api_key},
            body={"requests": [{"model": f"models/{model}", "content": {"parts": [{"text": text[:2000]}]},
                                "taskType": "SEMANTIC_SIMILARITY", "outputDimensionality": EMBED_DIMENSIONS}
                               for text in texts]},
        )
    finally:
        if own:
            client.close()
    vectors = []
    for item in payload.get("embeddings") or []:
        values = [float(v) for v in item.get("values") or []]
        norm = sum(v * v for v in values) ** 0.5 or 1.0
        vectors.append([round(v / norm, 6) for v in values])
    if len(vectors) != len(texts):
        raise LLMError("Gemini returned the wrong number of embeddings", provider="gemini", retryable=True)
    return vectors


class FallbackLLM:
    """The story model, falling back to the default model when the provider is overloaded or rate-limited.

    A stronger model is often busier; a busy model must not stop a script that the default model can write."""

    def __init__(self, primary, fallback):
        self.primary = primary
        self.fallback = fallback
        self.model = primary.model
        self.provider = primary.provider
        # Rate limits belong to one key, so a rest applies to this model with this key only (other users unaffected).
        key = getattr(primary, "api_key", "") or ""
        self._rest_key = f"{primary.model}:{hashlib.sha256(key.encode()).hexdigest()[:12]}"

    COOLDOWN_S = 300
    _resting: dict[str, float] = {}  # "model:key fingerprint" -> monotonic time until which it is skipped

    @property
    def answered_locally(self) -> bool:
        return any(getattr(client, "answered_locally", False) for client in (self.primary, self.fallback))

    def complete(self, system: str, user: str, **options) -> LLMResult:
        if time.monotonic() < self._resting.get(self._rest_key, 0.0):
            return self.fallback.complete(system, user, **options)
        try:
            return self.primary.complete(system, user, **options)
        except LLMError as exc:
            if not exc.retryable and exc.status != 402:  # 402: credit used up, the other model may still answer
                raise
            # Don't spend the retry wait on every call while the busy model recovers.
            FallbackLLM._resting[self._rest_key] = time.monotonic() + self.COOLDOWN_S
            logger.warning("%s unavailable (%s); using %s for the next %d s", self.primary.model, exc.message,
                           self.fallback.model, self.COOLDOWN_S)
            return self.fallback.complete(system, user, **options)

    def close(self) -> None:
        for client in (self.primary, self.fallback):
            client.close()


def _cloud_llm(settings, story: bool):
    """OpenAI stays the primary cloud text client. Gemini is used only when that key is empty."""

    if settings.openai_api_key:
        def openai(model: str):
            return OpenAICompatibleLLM(api_key=settings.openai_api_key, base_url=settings.openai_base_url, model=model, provider="openai")

        if story and settings.openai_story_model and settings.openai_story_model != settings.openai_model:
            return FallbackLLM(openai(settings.openai_story_model), openai(settings.openai_model))
        return openai(settings.openai_model)
    if settings.gemini_api_key:
        if story and settings.gemini_story_model and settings.gemini_story_model != settings.gemini_model:
            return FallbackLLM(GeminiLLM(api_key=settings.gemini_api_key, model=settings.gemini_story_model),
                               GeminiLLM(api_key=settings.gemini_api_key, model=settings.gemini_model))
        return GeminiLLM(api_key=settings.gemini_api_key, model=settings.gemini_model)
    return None


def maybe_llm(task: str = "default"):
    """The model for one task (integrations/ai_tasks.py), or None when none is set up.

    Without a route the task goes to the cloud, exactly as before local models existed."""

    settings = ai_settings()
    mode = ai_routes().get(task, CLOUD_ONLY)
    cloud = None if mode == LOCAL_ONLY else _cloud_llm(settings, task in STORY_TASKS)
    if mode == CLOUD_ONLY or not settings.local_llm_enabled:
        return cloud
    from app.integrations.ollama import OllamaLLM

    local = OllamaLLM(settings=settings)
    if cloud is None:
        return local
    return FallbackLLM(local, cloud) if mode == LOCAL_FIRST else FallbackLLM(cloud, local)

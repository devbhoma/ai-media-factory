"""Text models on this Mac through Ollama: no key and no cost per call.

The server is a separate process (`make ollama`), listening on this computer only. A model is loaded on the
first call and shares memory with the picture model, so every call holds the GPU lock.
"""

from __future__ import annotations

import base64
import logging

import httpx

from app.core.config import get_settings
from app.core.gpu import GpuBusy, GpuLock
from app.integrations.llm import LLMError, LLMResult
from app.modules.work.context import checkpoint

logger = logging.getLogger(__name__)


def installed_models(settings=None, *, timeout: float = 2.0) -> list[dict]:
    """Models on disk; empty when the server is not running."""
    settings = settings or get_settings()
    try:
        reply = httpx.get(f"{settings.local_llm_url}/api/tags", timeout=timeout)
        reply.raise_for_status()
        return [{"name": row["name"], "gb": round((row.get("size") or 0) / 1e9, 1)} for row in reply.json().get("models") or []]
    except (httpx.HTTPError, ValueError, KeyError):
        return []


def unload(settings=None) -> None:
    """Free the text model's memory. Quiet when nothing is loaded or the server is off."""
    settings = settings or get_settings()
    url = getattr(settings, "local_llm_url", "")
    if not url:
        return
    try:
        loaded = httpx.get(f"{url}/api/ps", timeout=2).json().get("models") or []
        for row in loaded:
            httpx.post(f"{url}/api/generate", json={"model": row["name"], "keep_alive": 0}, timeout=30)
    except (httpx.HTTPError, ValueError, KeyError):
        pass


def wants_json_object(system: str, user: str) -> bool:
    """Ollama can hold a model to valid JSON, but only to an object; lists are asked for in plain text."""
    asked = f"{system}\n{user}"
    return "JSON" in asked and "JSON array" not in asked


class OllamaLLM:
    provider = "ollama"

    def __init__(self, model: str | None = None, *, settings=None, client: httpx.Client | None = None):
        self.settings = settings or get_settings()
        self.model = model or self.settings.local_llm_model
        self.client = client or httpx.Client(timeout=httpx.Timeout(self.settings.local_llm_timeout_s, connect=3))
        self._owns_client = client is None
        self.answered_locally = False

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def complete(self, system: str, user: str, *, images: list[bytes] | None = None, temperature: float = 0.7) -> LLMResult:
        from app.modules.image_generation.local import _Worker

        checkpoint()
        if _Worker.loaded():
            _Worker.unload()  # this process's own picture model; another process's is waited for below
        gpu = GpuLock(self.settings.gpu_lock_path or None)
        message = {"role": "user", "content": user}
        if images:
            message["images"] = [base64.b64encode(raw).decode() for raw in images]
        try:
            gpu.acquire("writing text", self.settings.gpu_wait_s)
            response = self.client.post(f"{self.settings.local_llm_url}/api/chat", json={
                "model": self.model,
                "messages": [{"role": "system", "content": system}, message],
                "stream": False,
                # Long replies from a small model often miss a comma or a bracket somewhere.
                **({"format": "json"} if wants_json_object(system, user) else {}),
                "think": False,
                "keep_alive": f"{self.settings.local_model_idle_s}s",
                # Without num_ctx a long prompt is cut at the server's default, without an error.
                "options": {"num_ctx": self.settings.local_llm_context, "temperature": temperature},
            })
        except GpuBusy as exc:
            raise LLMError(str(exc), provider=self.provider, retryable=True) from exc
        except httpx.TimeoutException as exc:
            raise LLMError(f"The local model took longer than {self.settings.local_llm_timeout_s // 60} minutes.",
                           provider=self.provider, retryable=True) from exc
        except httpx.HTTPError as exc:
            raise LLMError("The local text model is not running. Start it with `make ollama`.",
                           provider=self.provider, retryable=True, detail=str(exc)[:300]) from exc
        finally:
            gpu.release()
        if response.status_code >= 400:
            raise LLMError(f"The local text model failed (HTTP {response.status_code}): {response.text[:160]}",
                           provider=self.provider, status=response.status_code, retryable=True, detail=response.text[:300])
        payload = response.json()
        text = str((payload.get("message") or {}).get("content") or "")
        if not text.strip() or payload.get("done_reason") == "length":
            raise LLMError("The local model's answer was empty or cut off.", provider=self.provider, retryable=True)
        self.answered_locally = True
        return LLMResult(text=text, input_tokens=int(payload.get("prompt_eval_count") or 0),
                         output_tokens=int(payload.get("eval_count") or 0), model=self.model, provider=self.provider)

"""AI model providers: the catalogue, a connection test, and one call that uses the default model.

Nothing in the drawing pipeline calls a model yet. `complete()` is the single entry point a step
will use; it refuses to send drawing images unless the AI data policy allows it (Settings), since
the drawings belong to the client.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import Any

import httpx

TIMEOUT = 20.0


@dataclass(frozen=True)
class ProviderSpec:
    key: str
    label: str
    kind: str                      # openai (OpenAI-compatible) / gemini / azure / anthropic
    base_url: str | None
    default_model: str | None
    suggested_models: list[str] = field(default_factory=list)
    key_url: str = ""
    note: str = ""
    needs: list[str] = field(default_factory=list)      # extra fields: base_url, deployment, api_version


PROVIDERS: dict[str, ProviderSpec] = {p.key: p for p in [
    ProviderSpec("openai", "OpenAI", "openai", "https://api.openai.com/v1", "gpt-4o", ["gpt-4o", "gpt-4o-mini"],
                 "https://platform.openai.com/api-keys", "GPT models through the OpenAI API."),
    ProviderSpec("gemini", "Google Gemini", "gemini", "https://generativelanguage.googleapis.com/v1beta", None, [],
                 "https://aistudio.google.com/apikey", "Gemini models through the Gemini API. Test the key to list models."),
    ProviderSpec("copilot", "Microsoft Copilot (Azure OpenAI)", "azure", None, None, [],
                 "https://portal.azure.com",
                 "Copilot has no public model API; Microsoft's route for applications is Azure OpenAI. "
                 "Give your resource endpoint and the name of a deployed model.",
                 ["base_url", "deployment", "api_version"]),
    ProviderSpec("grok", "xAI Grok", "openai", "https://api.x.ai/v1", None, [],
                 "https://console.x.ai", "Grok models through the xAI API. Test the key to list models."),
    ProviderSpec("muse", "Meta Muse Spark", "openai", "https://api.meta.ai/v1", "muse-spark-1.1", ["muse-spark-1.1"],
                 "https://dev.meta.ai", "Muse Spark through Meta's Model API (public preview, US developers)."),
    ProviderSpec("anthropic", "Anthropic Claude", "anthropic", None, "claude-opus-5-5",
                 ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
                 "https://platform.claude.com", "Claude models through the Anthropic API."),
]}


class ProviderError(Exception):
    """A provider call failed; the message is safe to show (it never contains the key)."""


@dataclass
class ProviderConfig:
    key: str
    api_key: str
    model: str | None
    base_url: str | None
    options: dict[str, Any]

    @property
    def spec(self) -> ProviderSpec:
        return PROVIDERS[self.key]

    @property
    def url(self) -> str:
        return (self.base_url or self.spec.base_url or "").rstrip("/")


def _explain(resp: httpx.Response) -> str:
    if resp.status_code in (401, 403):
        return f"the key was rejected ({resp.status_code})"
    if resp.status_code == 404:
        return "not found (404): check the endpoint, deployment or model name"
    if resp.status_code == 429:
        return "rate limited or out of credit (429)"
    try:
        body = resp.json()
        msg = (body.get("error") or {}).get("message") if isinstance(body.get("error"), dict) else body.get("error")
    except ValueError:
        msg = None
    return f"error {resp.status_code}" + (f": {str(msg)[:200]}" if msg else "")


def _get(url: str, headers: dict[str, str], params: dict[str, str] | None = None) -> dict[str, Any]:
    try:
        resp = httpx.get(url, headers=headers, params=params, timeout=TIMEOUT)
    except httpx.HTTPError as exc:
        raise ProviderError(f"could not reach {httpx.URL(url).host}: {type(exc).__name__}") from None
    if resp.status_code >= 400:
        raise ProviderError(_explain(resp))
    return resp.json()


def _post(url: str, headers: dict[str, str], body: dict[str, Any], params: dict[str, str] | None = None) -> dict[str, Any]:
    try:
        resp = httpx.post(url, headers=headers, params=params, json=body, timeout=120.0)
    except httpx.HTTPError as exc:
        raise ProviderError(f"could not reach {httpx.URL(url).host}: {type(exc).__name__}") from None
    if resp.status_code >= 400:
        raise ProviderError(_explain(resp))
    return resp.json()


def _azure(cfg: ProviderConfig) -> tuple[str, str]:
    if not cfg.base_url:
        raise ProviderError("set the Azure OpenAI endpoint (https://<resource>.openai.azure.com)")
    return cfg.url, cfg.options.get("api_version") or "2024-10-21"


def list_models(cfg: ProviderConfig) -> list[str]:
    """Check the key by listing the models it can use. Spends no tokens and sends no drawing data."""
    kind = cfg.spec.kind
    if kind == "openai":
        data = _get(f"{cfg.url}/models", {"Authorization": f"Bearer {cfg.api_key}"})
        return sorted(m["id"] for m in data.get("data", []) if m.get("id"))
    if kind == "gemini":
        data = _get(f"{cfg.url}/models", {"x-goog-api-key": cfg.api_key}, {"pageSize": "200"})
        return sorted(m["name"].removeprefix("models/") for m in data.get("models", [])
                      if "generateContent" in (m.get("supportedGenerationMethods") or []))
    if kind == "azure":
        url, version = _azure(cfg)
        data = _get(f"{url}/openai/models", {"api-key": cfg.api_key}, {"api-version": version})
        return sorted(m["id"] for m in data.get("data", []) if m.get("id"))
    if kind == "anthropic":
        import anthropic

        client = anthropic.Anthropic(api_key=cfg.api_key, max_retries=0, timeout=TIMEOUT)
        try:
            return sorted(m.id for m in client.models.list())
        except anthropic.AuthenticationError:
            raise ProviderError("the key was rejected (401)") from None
        except anthropic.PermissionDeniedError:
            raise ProviderError("the key has no access (403)") from None
        except anthropic.RateLimitError:
            raise ProviderError("rate limited or out of credit (429)") from None
        except anthropic.APIConnectionError:
            raise ProviderError("could not reach api.anthropic.com") from None
        except anthropic.APIStatusError as exc:
            raise ProviderError(f"error {exc.status_code}") from None
    raise ProviderError(f"unknown provider kind {kind}")


def complete(cfg: ProviderConfig, prompt: str, image_png: bytes | None = None, max_tokens: int = 2048) -> str:
    """One prompt (and optionally one PNG image) to the configured model; returns its text answer."""
    kind = cfg.spec.kind
    model = cfg.model or cfg.spec.default_model
    if not model and kind != "azure":
        raise ProviderError("choose a model first")
    b64 = base64.b64encode(image_png).decode() if image_png else None

    if kind in ("openai", "azure"):
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        if b64:
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
        body: dict[str, Any] = {"messages": [{"role": "user", "content": content}]}
        if kind == "openai":
            body["model"] = model
            data = _post(f"{cfg.url}/chat/completions", {"Authorization": f"Bearer {cfg.api_key}"}, body)
        else:
            url, version = _azure(cfg)
            deployment = cfg.options.get("deployment") or model
            if not deployment:
                raise ProviderError("set the Azure deployment name")
            data = _post(f"{url}/openai/deployments/{deployment}/chat/completions", {"api-key": cfg.api_key},
                         body, {"api-version": version})
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            raise ProviderError("the model returned no answer") from None

    if kind == "gemini":
        parts: list[dict[str, Any]] = [{"text": prompt}]
        if b64:
            parts.append({"inline_data": {"mime_type": "image/png", "data": b64}})
        data = _post(f"{cfg.url}/models/{model}:generateContent", {"x-goog-api-key": cfg.api_key},
                     {"contents": [{"parts": parts}]})
        try:
            return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError, TypeError):
            raise ProviderError("the model returned no answer (it may have been blocked)") from None

    if kind == "anthropic":
        import anthropic

        client = anthropic.Anthropic(api_key=cfg.api_key, max_retries=2)
        blocks: list[dict[str, Any]] = []
        if b64:
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}})
        blocks.append({"type": "text", "text": prompt})
        try:
            if model in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"):
                # on a policy decline, the API re-runs the request on a fallback model it chooses
                resp = client.beta.messages.create(model=model, max_tokens=max_tokens,
                                                   betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                                                   messages=[{"role": "user", "content": blocks}])
            else:
                resp = client.messages.create(model=model, max_tokens=max_tokens,
                                              messages=[{"role": "user", "content": blocks}])
        except anthropic.AuthenticationError:
            raise ProviderError("the key was rejected (401)") from None
        except anthropic.RateLimitError:
            raise ProviderError("rate limited or out of credit (429)") from None
        except anthropic.APIConnectionError:
            raise ProviderError("could not reach api.anthropic.com") from None
        except anthropic.APIStatusError as exc:
            raise ProviderError(f"error {exc.status_code}") from None
        if resp.stop_reason == "refusal":
            raise ProviderError("the model declined this request")
        return "".join(b.text for b in resp.content if b.type == "text")

    raise ProviderError(f"unknown provider kind {kind}")

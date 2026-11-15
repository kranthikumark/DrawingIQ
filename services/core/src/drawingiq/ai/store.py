"""Provider settings in the database: what the API shows (never a key), and the default model."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from drawingiq.ai import secrets
from drawingiq.ai.providers import PROVIDERS, ProviderConfig, ProviderError, complete, list_models
from drawingiq.models import AIProvider, AppSetting

POLICY_KEY = "ai_policy"
DEFAULT_POLICY = {"allow_drawing_data": False}


def _row(s: Session, key: str) -> AIProvider:
    if key not in PROVIDERS:
        raise KeyError(key)
    row = s.get(AIProvider, key)
    if row is None:
        row = AIProvider(provider=key, enabled=True, is_default=False, options={}, models_available=[],
                         status="untested", updated_at=datetime.now(UTC))
        s.add(row)
    return row


def public(row: AIProvider | None, key: str) -> dict[str, Any]:
    spec = PROVIDERS[key]
    return {
        "provider": key, "label": spec.label, "kind": spec.kind, "note": spec.note, "key_url": spec.key_url,
        "needs": spec.needs, "default_base_url": spec.base_url, "default_model": spec.default_model,
        "suggested_models": spec.suggested_models,
        "configured": bool(row and row.api_key_enc),
        "key_hint": row.key_hint if row else None,
        "enabled": row.enabled if row else True,
        "is_default": bool(row and row.is_default),
        "model": row.model if row else None,
        "base_url": row.base_url if row else None,
        "options": (row.options if row else {}) or {},
        "status": row.status if row else "untested",
        "status_detail": row.status_detail if row else None,
        "models_available": (row.models_available if row else []) or [],
        "checked_at": row.checked_at.isoformat() if row and row.checked_at else None,
    }


def all_public(s: Session) -> list[dict[str, Any]]:
    rows = {r.provider: r for r in s.scalars(select(AIProvider))}
    return [public(rows.get(k), k) for k in PROVIDERS]


def update(s: Session, key: str, data: dict[str, Any]) -> AIProvider:
    row = _row(s, key)
    if data.get("clear_key"):
        row.api_key_enc, row.key_hint = None, None
        row.status, row.status_detail, row.models_available = "untested", None, []
        if row.is_default:
            row.is_default = False
    api_key = (data.get("api_key") or "").strip()
    if api_key:
        row.api_key_enc, row.key_hint = secrets.encrypt(api_key), secrets.hint(api_key)
        row.status, row.status_detail = "untested", None
    for field in ("model", "base_url"):
        if field in data:
            row.__setattr__(field, (data[field] or "").strip() or None)
    if "options" in data and isinstance(data["options"], dict):
        row.options = {k: str(v).strip() for k, v in data["options"].items() if str(v or "").strip()}
    if "enabled" in data:
        row.enabled = bool(data["enabled"])
        if not row.enabled:
            row.is_default = False
    return row


def set_default(s: Session, key: str | None) -> None:
    for r in s.scalars(select(AIProvider)):
        r.is_default = r.provider == key
    if key:
        row = _row(s, key)
        if not row.api_key_enc:
            raise ValueError("add an API key before making this provider the default")
        row.is_default, row.enabled = True, True


def config(row: AIProvider) -> ProviderConfig:
    if not row.api_key_enc:
        raise ProviderError("no API key stored for this provider")
    return ProviderConfig(row.provider, secrets.decrypt(row.api_key_enc), row.model, row.base_url, row.options or {})


def test(s: Session, key: str) -> AIProvider:
    row = _row(s, key)
    try:
        models = list_models(config(row))
        row.status, row.models_available = "ok", models[:300]
        row.status_detail = f"Key accepted; {len(models)} models available" if models else "Key accepted"
    except (ProviderError, ValueError) as exc:
        row.status, row.status_detail = "failed", str(exc)
    row.checked_at = datetime.now(UTC)
    return row


def default_provider(s: Session) -> AIProvider | None:
    return s.scalars(select(AIProvider).where(AIProvider.is_default.is_(True), AIProvider.enabled.is_(True))).first()


def policy(s: Session) -> dict[str, Any]:
    row = s.get(AppSetting, POLICY_KEY)
    return {**DEFAULT_POLICY, **(row.value if row else {})}


def set_policy(s: Session, value: dict[str, Any]) -> dict[str, Any]:
    row = s.get(AppSetting, POLICY_KEY) or AppSetting(key=POLICY_KEY, value={})
    row.value = {**policy(s), **{k: bool(v) for k, v in value.items() if k in DEFAULT_POLICY}}
    s.add(row)
    return row.value


def ask(s: Session, prompt: str, image_png: bytes | None = None, provider: str | None = None) -> dict[str, Any]:
    """Send a prompt to the default model (or a named provider). Drawing images only when the policy allows."""
    if image_png is not None and not policy(s)["allow_drawing_data"]:
        raise ProviderError("sending drawing data to an AI model is switched off in Settings")
    row = s.get(AIProvider, provider) if provider else default_provider(s)
    if row is None:
        raise ProviderError("no default AI model is set: choose one in Settings")
    model = (row.model or PROVIDERS[row.provider].default_model or "").lower()
    if image_png is not None and "contributor" in model:
        # contributor tiers let the provider train on what is sent: never for client drawings
        raise ProviderError(f"{model} lets the provider train on your inputs; choose a standard model for drawing data")
    answer = complete(config(row), prompt, image_png)
    return {"provider": row.provider, "label": PROVIDERS[row.provider].label,
            "model": row.model or PROVIDERS[row.provider].default_model or row.options.get("deployment"),
            "answer": answer}

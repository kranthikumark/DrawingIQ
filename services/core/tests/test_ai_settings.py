"""AI provider settings: keys stored encrypted and never returned, defaults, the data policy, and the
provider calls (HTTP faked: no network, no real keys)."""

import json

import httpx
import pytest

from drawingiq.ai import providers as P
from drawingiq.ai import secrets


class FakeResp:
    def __init__(self, status: int, body: dict):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


@pytest.fixture
def fake_http(monkeypatch):
    calls = []

    def get(url, headers=None, params=None, timeout=None):
        calls.append(("GET", url, headers, params, None))
        if "bad" in (headers or {}).get("Authorization", "") + (headers or {}).get("api-key", ""):
            return FakeResp(401, {"error": {"message": "invalid key"}})
        if "googleapis" in url:
            return FakeResp(200, {"models": [
                {"name": "models/gemini-x-pro", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/embed-1", "supportedGenerationMethods": ["embedContent"]}]})
        return FakeResp(200, {"data": [{"id": "model-b"}, {"id": "model-a"}]})

    def post(url, headers=None, params=None, json=None, timeout=None):
        calls.append(("POST", url, headers, params, json))
        if "googleapis" in url:
            return FakeResp(200, {"candidates": [{"content": {"parts": [{"text": "hello "}, {"text": "there"}]}}]})
        return FakeResp(200, {"choices": [{"message": {"content": "an answer"}}]})

    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(httpx, "post", post)
    return calls


def test_keys_are_encrypted_and_only_the_last_characters_shown():
    token = secrets.encrypt("sk-secret-value-1234")
    assert "secret" not in token and secrets.decrypt(token) == "sk-secret-value-1234"
    assert secrets.hint("sk-secret-value-1234") == "1234" and secrets.hint("short") == ""


def test_settings_api_never_returns_a_key(client):
    d = client.put("/settings/ai/providers/grok", json={"api_key": "xai-TOPSECRET-9876", "model": "grok-x"}).json()
    assert "TOPSECRET" not in json.dumps(d)
    g = next(p for p in d["providers"] if p["provider"] == "grok")
    assert (g["configured"], g["key_hint"], g["model"], g["status"]) == (True, "9876", "grok-x", "untested")
    assert [p["provider"] for p in d["providers"]] == ["openai", "gemini", "copilot", "grok", "muse", "anthropic"]


def test_default_needs_a_key_and_clearing_the_key_clears_the_default(client):
    assert client.put("/settings/ai/default", json={"provider": "gemini"}).status_code == 400
    client.put("/settings/ai/providers/muse", json={"api_key": "meta-key-for-tests-0000"})
    assert client.put("/settings/ai/default", json={"provider": "muse"}).json()["default"] == "muse"
    d = client.put("/settings/ai/providers/muse", json={"clear_key": True}).json()
    assert d["default"] is None
    assert client.put("/settings/ai/providers/nope", json={}).status_code == 404


def test_connection_test_lists_models_and_reports_a_rejected_key(client, fake_http):
    client.put("/settings/ai/providers/openai", json={"api_key": "sk-good-key-1111"})
    o = next(p for p in client.post("/settings/ai/providers/openai/test").json()["providers"] if p["provider"] == "openai")
    assert o["status"] == "ok" and o["models_available"] == ["model-a", "model-b"]
    assert fake_http[-1][1] == "https://api.openai.com/v1/models"
    client.put("/settings/ai/providers/openai", json={"api_key": "sk-bad-key-2222"})
    o = next(p for p in client.post("/settings/ai/providers/openai/test").json()["providers"] if p["provider"] == "openai")
    assert o["status"] == "failed" and "rejected" in o["status_detail"]


def test_gemini_lists_only_generating_models(fake_http):
    cfg = P.ProviderConfig("gemini", "g-key", None, None, {})
    assert P.list_models(cfg) == ["gemini-x-pro"]
    assert fake_http[-1][2] == {"x-goog-api-key": "g-key"}          # the key goes in a header, not the URL


def test_azure_needs_an_endpoint_and_calls_the_deployment(fake_http):
    with pytest.raises(P.ProviderError, match="endpoint"):
        P.list_models(P.ProviderConfig("copilot", "k", None, None, {}))
    cfg = P.ProviderConfig("copilot", "az-key", None, "https://res.openai.azure.com/", {"deployment": "gpt-prod"})
    assert P.complete(cfg, "hi") == "an answer"
    _method, url, headers, params, _body = fake_http[-1]
    assert url == "https://res.openai.azure.com/openai/deployments/gpt-prod/chat/completions"
    assert headers == {"api-key": "az-key"} and params == {"api-version": "2024-10-21"}


def test_openai_compatible_and_gemini_completions_send_the_image(fake_http):
    cfg = P.ProviderConfig("muse", "m-key", None, None, {})
    assert P.complete(cfg, "what is this?", b"\x89PNG fake") == "an answer"
    body = fake_http[-1][4]
    assert body["model"] == "muse-spark-1.1" and fake_http[-1][1] == "https://api.meta.ai/v1/chat/completions"
    assert body["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    g = P.ProviderConfig("gemini", "g-key", "gemini-x-pro", None, {})
    assert P.complete(g, "hi") == "hello there"


def test_drawing_images_are_refused_while_the_policy_is_off(client, fake_http):
    from drawingiq.ai import store
    from drawingiq.db import SessionLocal

    client.put("/settings/ai/providers/openai", json={"api_key": "sk-good-key-3333", "model": "model-a"})
    client.put("/settings/ai/default", json={"provider": "openai"})
    with SessionLocal() as s:
        assert store.policy(s)["allow_drawing_data"] is False
        with pytest.raises(P.ProviderError, match="switched off"):
            store.ask(s, "read this crop", image_png=b"png")
        assert store.ask(s, "text only")["answer"] == "an answer"
    assert client.put("/settings/ai/policy", json={"allow_drawing_data": True}).json()["policy"]["allow_drawing_data"]
    with SessionLocal() as s:
        assert store.ask(s, "read this crop", image_png=b"png")["provider"] == "openai"
    client.put("/settings/ai/policy", json={"allow_drawing_data": False})


def test_try_endpoint_reports_a_missing_default(client):
    client.put("/settings/ai/default", json={"provider": None})
    r = client.post("/settings/ai/try", json={"prompt": "hello"})
    assert r.status_code == 400 and "no default" in r.json()["detail"]


def test_drawing_images_never_go_to_a_contributor_model(client, fake_http):
    from drawingiq.ai import store
    from drawingiq.db import SessionLocal

    client.put("/settings/ai/providers/muse", json={"api_key": "meta-key-for-tests-5555",
                                                    "model": "muse-spark-1.3-contributor"})
    client.put("/settings/ai/default", json={"provider": "muse"})
    client.put("/settings/ai/policy", json={"allow_drawing_data": True})
    with SessionLocal() as s:
        with pytest.raises(P.ProviderError, match="train on your inputs"):
            store.ask(s, "read this crop", image_png=b"png")
        assert store.ask(s, "text only")["answer"] == "an answer"      # text-only prompts are allowed
    client.put("/settings/ai/policy", json={"allow_drawing_data": False})

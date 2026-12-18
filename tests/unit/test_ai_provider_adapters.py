"""Unit tests for AI provider adapters (httpx.MockTransport, no network)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.ai.providers.base import (
    ConnectionTestResult,
    ProviderAuthError,
    ProviderModelNotFoundError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from app.ai.providers.cloudflare_provider import CloudflareProvider
from app.ai.providers.cohere_provider import CohereProvider
from app.ai.providers.gemini_provider import GoogleGeminiProvider
from app.ai.providers.ollama_provider import OllamaProvider
from app.ai.providers.openai_compatible_provider import OpenAICompatibleProvider


def _json_response(status: int, payload: dict | list, *, headers: dict | None = None) -> httpx.Response:
    return httpx.Response(status, json=payload, headers=headers or {})


MESSAGES = [{"role": "user", "content": "hi"}]


def test_openai_compatible_complete_and_list_models() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v1/chat/completions":
            body = json.loads(request.content.decode())
            assert body["model"] == "gpt-test"
            assert body["messages"][-1]["content"] == "hi"
            return _json_response(200, {"choices": [{"message": {"content": "hello"}}]})
        if request.url.path == "/v1/models":
            return _json_response(200, {"data": [{"id": "gpt-test"}, {"id": "gpt-other"}]})
        return _json_response(404, {"error": {"message": "not found"}})

    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        model="gpt-test",
        api_key="secret-key",
        transport=httpx.MockTransport(handler),
    )

    assert provider.complete(MESSAGES) == "hello"
    models = provider.list_models()
    assert {m.id for m in models} == {"gpt-test", "gpt-other"}
    assert seen[0].headers["authorization"] == "Bearer secret-key"


def test_openai_compatible_test_connection_reports_models() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return _json_response(200, {"data": [{"id": "m1"}]})
        if request.url.path == "/v1/chat/completions":
            return _json_response(200, {"choices": [{"message": {"content": "OK"}}]})
        return _json_response(404, {})

    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        model="m1",
        api_key="k",
        transport=httpx.MockTransport(handler),
    )
    result = provider.test_connection()
    assert isinstance(result, ConnectionTestResult)
    assert result.ok is True
    assert result.status == "connected"
    assert result.models_found == 1


def test_openai_compatible_maps_auth_and_rate_limit() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "auth" in str(request.url):
            return _json_response(401, {"error": {"message": "bad key"}})
        return _json_response(429, {"error": {"message": "slow down"}}, headers={"retry-after": "7"})

    auth_provider = OpenAICompatibleProvider(
        base_url="https://auth.test/v1",
        model="m",
        api_key="bad",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ProviderAuthError):
        auth_provider.complete(MESSAGES)

    rl_provider = OpenAICompatibleProvider(
        base_url="https://limit.test/v1",
        model="m",
        api_key="k",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ProviderRateLimitError):
        rl_provider.complete(MESSAGES)


def test_openai_compatible_model_not_found() -> None:
    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        model="missing",
        api_key="k",
        transport=httpx.MockTransport(lambda r: _json_response(404, {"error": {"message": "model missing"}})),
    )
    with pytest.raises(ProviderModelNotFoundError):
        provider.complete(MESSAGES)


def test_openai_compatible_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("boom", request=request)

    provider = OpenAICompatibleProvider(
        base_url="https://example.test/v1",
        model="m",
        api_key="k",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(ProviderTimeoutError):
        provider.complete(MESSAGES)


def test_ollama_lists_models_from_native_api() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return _json_response(200, {"models": [{"name": "llama3:latest"}, {"name": "qwen2:7b"}]})
        if request.url.path == "/v1/chat/completions":
            return _json_response(200, {"choices": [{"message": {"content": "local hi"}}]})
        return _json_response(404, {})

    provider = OllamaProvider(base_url="http://localhost:11434", model="llama3:latest", transport=httpx.MockTransport(handler))
    assert [m.id for m in provider.list_models()] == ["llama3:latest", "qwen2:7b"]
    assert provider.complete(MESSAGES) == "local hi"


def test_gemini_complete_and_list_models() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/v1beta/models":
            return _json_response(200, {"models": [{"name": "models/gemini-2.0-flash", "displayName": "Gemini 2.0 Flash"}]})
        if request.url.path.endswith(":generateContent"):
            body = json.loads(request.content.decode())
            assert body["contents"][0]["parts"][0]["text"] == "hi"
            return _json_response(200, {"candidates": [{"content": {"parts": [{"text": "gemini hello"}]}}]})
        return _json_response(404, {})

    provider = GoogleGeminiProvider(model="gemini-2.0-flash", api_key="g-key", transport=httpx.MockTransport(handler))
    assert [m.id for m in provider.list_models()] == ["gemini-2.0-flash"]
    assert provider.complete(MESSAGES) == "gemini hello"
    assert all("key=" not in str(r.url) for r in seen)
    assert any(r.headers.get("x-goog-api-key") == "g-key" for r in seen)


def test_cohere_complete_and_list_models() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return _json_response(200, {"models": [{"name": "command-r-plus"}]})
        if request.url.path == "/v2/chat":
            body = json.loads(request.content.decode())
            assert body["model"] == "command-r-plus"
            return _json_response(200, {"message": {"content": [{"type": "text", "text": "cohere hello"}]}})
        return _json_response(404, {})

    provider = CohereProvider(model="command-r-plus", api_key="c-key", transport=httpx.MockTransport(handler))
    assert provider.list_models()[0].id == "command-r-plus"
    assert provider.complete(MESSAGES) == "cohere hello"


def test_cloudflare_requires_account_id_and_lists_models() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.startswith("/client/v4/accounts/acc123")
        if request.url.path.endswith("/ai/models/search"):
            return _json_response(200, {"result": [{"name": "@cf/meta/llama-3.1-8b-instruct"}]})
        if request.url.path.endswith("/ai/v1/chat/completions"):
            return _json_response(200, {"choices": [{"message": {"content": "cf hello"}}]})
        return _json_response(404, {})

    provider = CloudflareProvider(account_id="acc123", model="@cf/meta/llama-3.1-8b-instruct", api_key="token", transport=httpx.MockTransport(handler))
    assert provider.list_models()[0].id == "@cf/meta/llama-3.1-8b-instruct"
    assert provider.complete(MESSAGES) == "cf hello"

    bad = CloudflareProvider(account_id="", model="m", api_key="token", transport=httpx.MockTransport(handler))
    with pytest.raises(Exception):
        bad.list_models()

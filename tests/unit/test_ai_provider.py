"""Unit tests for the AI provider layer and prompt builder (no network, no keys)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.ai.prompts import DEFAULT_SYSTEM_PROMPT, build_messages, clean_history
from app.ai.providers.base import (
    ProviderAuthError,
    ProviderConnectionError,
    ProviderNotConfiguredError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)
from app.ai.providers.groq_provider import API_KEY_ENV, GroqProvider


class _FakeCompletions:
    def __init__(self, result=None, error=None, recorder=None):
        self._result = result
        self._error = error
        self._recorder = recorder

    def create(self, **kwargs):
        if self._recorder is not None:
            self._recorder.append(kwargs)
        if self._error is not None:
            raise self._error
        return self._result


def _fake_client(result=None, error=None, recorder=None):
    created: list[tuple[str, float, int]] = []

    def factory(api_key, timeout, max_retries):
        created.append((api_key, timeout, max_retries))
        completions = _FakeCompletions(result=result, error=error, recorder=recorder)
        return SimpleNamespace(
            chat=SimpleNamespace(completions=completions),
            _created=created,
        )

    return factory, created


def _response(text):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


# ----------------------------------------------------------------------- prompts
def test_build_messages_prepends_system_and_appends_user():
    history = [
        {"role": "user", "content": "こんにちは"},
        {"role": "assistant", "content": "こんにちは！"},
    ]
    messages = build_messages(history, "元気ですか？")
    assert messages[0] == {"role": "system", "content": DEFAULT_SYSTEM_PROMPT}
    assert messages[1:] == history + [{"role": "user", "content": "元気ですか？"}]


def test_clean_history_filters_invalid_entries_and_trims():
    history = [
        {"role": "system", "content": "should be dropped"},
        {"role": "user", "content": "   "},
        {"role": "user", "content": "one"},
        {"role": "assistant", "content": "two"},
        {"role": "tool", "content": "nope"},
        "not a dict",
        {"role": "user", "content": "three"},
    ]
    assert clean_history(history, max_messages=2) == [
        {"role": "assistant", "content": "two"},
        {"role": "user", "content": "three"},
    ]


def test_build_messages_without_user_text_is_for_regenerate():
    history = [{"role": "user", "content": "retry me"}]
    messages = build_messages(history, None)
    assert messages[-1] == {"role": "user", "content": "retry me"}
    assert len(messages) == 2


# ------------------------------------------------------------------------ groq
def test_groq_not_configured_without_key(monkeypatch):
    monkeypatch.delenv(API_KEY_ENV, raising=False)
    provider = GroqProvider()
    assert provider.is_configured() is False
    with pytest.raises(ProviderNotConfiguredError) as excinfo:
        provider.complete([{"role": "user", "content": "hi"}])
    assert "GROQ_API_KEY" in str(excinfo.value)
    hint = provider.missing_configuration_message()
    assert hint == str(excinfo.value)
    assert "GROQ_API_KEY" in hint and ".env" in hint and "restart" in hint.lower()


def test_groq_complete_returns_text_and_uses_expected_arguments(monkeypatch):
    monkeypatch.delenv(API_KEY_ENV, raising=False)
    recorder: list[dict] = []
    factory, created = _fake_client(result=_response("  こんにちは！  "), recorder=recorder)
    provider = GroqProvider(api_key="test-key", client_factory=factory, timeout=12.0, max_retries=0)
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}]

    assert provider.complete(messages) == "こんにちは！"
    assert created == [("test-key", 12.0, 0)]
    assert recorder[0]["model"] == "openai/gpt-oss-20b"
    assert recorder[0]["messages"] == messages
    # Client is reused across calls.
    assert provider.complete(messages) == "こんにちは！"
    assert len(created) == 1


def test_groq_reads_key_from_environment(monkeypatch):
    monkeypatch.setenv(API_KEY_ENV, "env-test-key")
    factory, created = _fake_client(result=_response("ok"))
    provider = GroqProvider(client_factory=factory)
    assert provider.is_configured() is True
    assert provider.complete([{"role": "user", "content": "hi"}]) == "ok"
    assert created[0][0] == "env-test-key"


def test_groq_empty_content_is_an_error():
    factory, _ = _fake_client(result=_response("   "))
    provider = GroqProvider(api_key="k", client_factory=factory)
    with pytest.raises(ProviderResponseError):
        provider.complete([{"role": "user", "content": "hi"}])


def test_groq_maps_sdk_exceptions():
    import groq

    request = SimpleNamespace(method="POST", url="https://api.groq.com/openai/v1/chat/completions")

    cases = [
        (groq.AuthenticationError("x", response=_Resp_with(401), body=None), ProviderAuthError),
        (groq.PermissionDeniedError("x", response=_Resp_with(403), body=None), ProviderAuthError),
        (groq.RateLimitError("x", response=_Resp_with(429), body=None), ProviderRateLimitError),
        (groq.BadRequestError("x", response=_Resp_with(400), body=None), ProviderResponseError),
        (groq.NotFoundError("x", response=_Resp_with(404), body=None), ProviderResponseError),
        (groq.InternalServerError("x", response=_Resp_with(500), body=None), ProviderResponseError),
    ]
    for exc, expected in cases:
        factory, _ = _fake_client(error=exc)
        provider = GroqProvider(api_key="k", client_factory=factory)
        with pytest.raises(expected):
            provider.complete([{"role": "user", "content": "hi"}])

    # Timeout / connection errors are raised without HTTP response objects.
    factory, _ = _fake_client(error=groq.APITimeoutError(request=request))
    with pytest.raises(ProviderTimeoutError):
        GroqProvider(api_key="k", client_factory=factory).complete([{"role": "user", "content": "hi"}])

    factory, _ = _fake_client(error=groq.APIConnectionError(request=request))
    with pytest.raises(ProviderConnectionError):
        GroqProvider(api_key="k", client_factory=factory).complete([{"role": "user", "content": "hi"}])


def test_groq_maps_unknown_errors_to_generic_provider_error():
    factory, _ = _fake_client(error=RuntimeError("boom"))
    provider = GroqProvider(api_key="k", client_factory=factory)
    with pytest.raises(ProviderResponseError):
        provider.complete([{"role": "user", "content": "hi"}])


def _Resp_with(status: int):
    import httpx

    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return httpx.Response(status, request=request)

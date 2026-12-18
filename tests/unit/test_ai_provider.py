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


def test_build_messages_injects_non_empty_memories_into_system_prompt():
    messages = build_messages(
        [],
        "What is my name?",
        memories=["my name is hari", "   ", "prefers short replies"],
    )
    system = messages[0]
    assert system["role"] == "system"
    assert system["content"].startswith(DEFAULT_SYSTEM_PROMPT)
    assert "- my name is hari" in system["content"]
    assert "- prefers short replies" in system["content"]
    assert "- \n" not in system["content"]


def test_build_messages_with_empty_memories_keeps_system_prompt_unchanged():
    messages = build_messages([], "hi", memories=["", "  "])
    assert messages[0] == {"role": "system", "content": DEFAULT_SYSTEM_PROMPT}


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


# --------------------------------------------------------------- streaming
class _FakeStream:
    def __init__(self, items, error=None, recorder=None):
        self._items = list(items)
        self._error = error
        self._recorder = recorder
        self.closed = False
        self.yielded = 0

    def __iter__(self):
        for item in self._items:
            if self._recorder is not None:
                self._recorder.append(item)
            if isinstance(item, Exception):
                raise item
            self.yielded += 1
            yield item
        if self._error is not None:
            raise self._error

    def close(self):
        self.closed = True


class _FakeStreamCompletions:
    def __init__(self, stream, recorder):
        self._stream = stream
        self._recorder = recorder

    def create(self, **kwargs):
        self._recorder.append(kwargs)
        return self._stream


def _fake_stream_client(chunks=None, *, stream_error=None, create_error=None):
    created: list[tuple[str, float, int]] = []
    kwargs_recorder: list[dict] = []
    stream = _FakeStream(chunks or [], error=stream_error, recorder=None)

    def factory(api_key, timeout, max_retries):
        created.append((api_key, timeout, max_retries))
        completions = _FakeStreamCompletions(stream, kwargs_recorder)
        if create_error is not None:
            completions.create = lambda **kwargs: (_ for _ in ()).throw(create_error)
        return SimpleNamespace(
            chat=SimpleNamespace(completions=completions),
            _created=created,
        )

    return factory, created, kwargs_recorder, stream


def _chunk(text):
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text))])


def test_groq_stream_chat_yields_deltas_with_stream_flag_and_closes():
    chunks = [
        _chunk("こん"),
        SimpleNamespace(choices=[]),
        SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None))]),
        _chunk("にちは"),
        _chunk("。"),
    ]
    factory, created, kwargs_recorder, stream = _fake_stream_client(chunks)
    provider = GroqProvider(api_key="test-key", client_factory=factory, timeout=7.0, max_retries=0)
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}]

    assert list(provider.stream_chat(messages)) == ["こん", "にちは", "。"]
    assert created == [("test-key", 7.0, 0)]
    assert kwargs_recorder[0]["model"] == "openai/gpt-oss-20b"
    assert kwargs_recorder[0]["messages"] == messages
    assert kwargs_recorder[0]["stream"] is True
    assert stream.closed is True


def test_groq_stream_chat_stops_on_cancel_and_closes_stream():
    import threading

    chunks = [_chunk("one "), _chunk("two "), _chunk("three")]
    factory, created, _kwargs, stream = _fake_stream_client(chunks)
    provider = GroqProvider(api_key="k", client_factory=factory)
    cancel = threading.Event()
    received = []
    gen = provider.stream_chat([{"role": "user", "content": "hi"}], cancel_event=cancel)
    try:
        first = next(gen)
        received.append(first)
        cancel.set()
        # The generator stops before consuming further chunks.
        with pytest.raises(StopIteration):
            next(gen)
    finally:
        gen.close()
    assert received == ["one "]
    assert stream.closed is True

    # Cancelled before the generator is consumed -> nothing is yielded/called.
    cancel2 = threading.Event()
    cancel2.set()
    factory2, created2, kwargs2, stream2 = _fake_stream_client([_chunk("never")])
    provider2 = GroqProvider(api_key="k", client_factory=factory2)
    assert list(provider2.stream_chat([{"role": "user", "content": "hi"}], cancel_event=cancel2)) == []
    assert stream2.closed is False


def test_groq_stream_chat_empty_stream_is_response_error():
    factory, _created, _kwargs, stream = _fake_stream_client([])
    provider = GroqProvider(api_key="k", client_factory=factory)
    with pytest.raises(ProviderResponseError) as excinfo:
        list(provider.stream_chat([{"role": "user", "content": "hi"}]))
    assert "empty response" in str(excinfo.value).lower()
    assert stream.closed is True


def test_groq_stream_chat_maps_errors_and_closes_stream():
    import groq
    import httpx

    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    rate = groq.RateLimitError("x", response=_Resp_with(429), body=None)
    factory, _created, _kwargs, stream = _fake_stream_client([_chunk("partial")], stream_error=rate)
    provider = GroqProvider(api_key="k", client_factory=factory)
    received = []
    with pytest.raises(ProviderRateLimitError):
        for delta in provider.stream_chat([{"role": "user", "content": "hi"}]):
            received.append(delta)
    assert received == ["partial"]
    assert stream.closed is True

    factory2, _created2, _kwargs2, stream2 = _fake_stream_client(create_error=RuntimeError("boom"))
    provider2 = GroqProvider(api_key="k", client_factory=factory2)
    with pytest.raises(ProviderResponseError):
        list(provider2.stream_chat([{"role": "user", "content": "hi"}]))
    assert stream2.closed is False  # stream was never created


def test_provider_default_stream_chat_falls_back_to_complete():
    import threading

    from app.ai.providers.base import ChatProvider

    class LegacyProvider(ChatProvider):
        name = "Legacy"

        def __init__(self):
            self.calls = 0

        def is_configured(self):
            return True

        def complete(self, messages):
            self.calls += 1
            return "  legacy reply  "

    provider = LegacyProvider()
    assert list(provider.stream_chat([{"role": "user", "content": "hi"}])) == ["  legacy reply  "]
    assert provider.calls == 1

    cancel = threading.Event()
    cancel.set()
    assert list(provider.stream_chat([{"role": "user", "content": "hi"}], cancel_event=cancel)) == []
    assert provider.calls == 1


def _Resp_with(status: int):
    import httpx

    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return httpx.Response(status, request=request)

"""Smoke + integration tests for the Stage 3 desktop UI wired to a fake engine.

Run headless with the Qt "offscreen" platform. No pytest-qt dependency: we drive
Qt directly with QApplication.processEvents() and small wait loops. The tests
never open real audio, AI or TTS resources: a ``FakeAssistant`` is injected
through the real ``EngineBridge``.
"""

from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app.core.events import (
    AssistantState,
    ErrorOccurred,
    MicStatusChanged,
    ReplyDelta,
    ReplyFinished,
    ReplyStarted,
    StateChanged,
    TimingEvent,
    UserUtterance,
    WakeStateChanged,
    WakeWordDetected,
)
from app.interface.bridge import EngineBridge
from app.interface.components.confirm_dialog import ConfirmDialog
from app.interface.components.waveform import STATE_ORDER, VOICE_STATES
from app.interface.main_window import PAGE_KEYS, PAGE_META, MainWindow, configure_application
from app.interface.themes.manager import ThemeManager

STOP_ENABLED = ("thinking", "generating_speech", "speaking")
RETRY_VISIBLE = ("error", "offline")


class FakeAssistant:
    """Implements the Assistant API the bridge/UI uses; events are emitted manually."""

    def __init__(self) -> None:
        self.listeners: list = []
        self.calls: list[tuple] = []
        self.history_provider = None
        self.shutdown_count = 0

    # listener/history API
    def add_listener(self, listener) -> None:
        self.listeners.append(listener)

    def remove_listener(self, listener) -> None:
        if listener in self.listeners:
            self.listeners.remove(listener)

    def set_history_provider(self, provider) -> None:
        self.history_provider = provider

    # commands
    def start_session(self) -> None:
        self.calls.append(("start_session",))

    def stop_session(self) -> None:
        self.calls.append(("stop_session",))

    def restart_session(self) -> None:
        self.calls.append(("restart_session",))

    def send_text(self, text, history=None, *, speak=False) -> None:
        self.calls.append(
            ("send_text", text, [dict(item) for item in (history or [])], bool(speak))
        )

    def regenerate(self, history=None, *, speak=False) -> None:
        self.calls.append(
            ("regenerate", [dict(item) for item in (history or [])], bool(speak))
        )

    def warmup_tts(self) -> None:
        self.calls.append(("warmup_tts",))

    def stop_response(self) -> None:
        self.calls.append(("stop_response",))

    def set_muted(self, muted) -> None:
        self.calls.append(("set_muted", bool(muted)))

    def set_wake_word_enabled(self, enabled) -> None:
        self.calls.append(("set_wake_word_enabled", bool(enabled)))

    def set_wake_phrase(self, phrase) -> None:
        self.calls.append(("set_wake_phrase", str(phrase)))

    def set_continuous_listen(self, enabled) -> None:
        self.calls.append(("set_continuous_listen", bool(enabled)))

    def push_to_talk(self) -> None:
        self.calls.append(("push_to_talk",))

    def shutdown(self) -> None:
        self.shutdown_count += 1
        self.calls.append(("shutdown",))

    # test helpers
    def emit(self, event) -> None:
        for listener in list(self.listeners):
            listener(event)

    def named(self, name: str) -> list[tuple]:
        return [call for call in self.calls if call[0] == name]


@pytest.fixture(scope="session")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    configure_application(app)
    yield app


@pytest.fixture()
def fake_assistant():
    return FakeAssistant()


@pytest.fixture()
def window(qt_app, fake_assistant):
    theme = ThemeManager("dark", qt_app)
    theme.apply(qt_app)
    bridge = EngineBridge(fake_assistant)
    win = MainWindow(theme, bridge=bridge)
    win.show()
    qt_app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    # Flush deferred deletes so earlier windows don't pile up and slow later tests.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qt_app.processEvents()


def wait_until(predicate, timeout_ms: int = 8000) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    QApplication.processEvents()
    return bool(predicate())


def buttons_with_icon(root, icon_name: str) -> list[QPushButton]:
    return [
        button
        for button in root.findChildren(QPushButton)
        if button.property("_icon_name") == icon_name
    ]


# ---------------------------------------------------------------- shell / nav
def test_window_shell_and_navigation(window, qt_app):
    assert window.windowTitle() == "Personal AI"
    assert window.minimumWidth() == 960
    assert window.minimumHeight() == 640
    assert window.width() >= 960 and window.height() >= 640

    assert window.current_page_key() == "chat"
    assert window.sidebar().button_for("chat").isChecked()
    assert window.top_bar()._title.text() == "Chat"

    for key in PAGE_KEYS:
        window.sidebar().button_for(key).click()
        qt_app.processEvents()
        assert window.current_page_key() == key
        assert window.sidebar().button_for(key).isChecked()
        assert window.top_bar()._title.text() == PAGE_META[key][0]
        assert window.top_bar()._subtitle.text() == PAGE_META[key][1]
        assert window._stack.currentWidget() is window.page(key)


def test_shortcuts_registered(window):
    sequences = {shortcut.key().toString() for shortcut in window._shortcuts}
    assert "Ctrl+N" in sequences
    for index in range(1, len(PAGE_KEYS) + 1):
        assert f"Ctrl+{index}" in sequences


def test_live_status_labels_replace_preview_text(window, qt_app):
    assert window.top_bar()._status.text() == "Chat & voice live"
    sidebar_text = " ".join(label.text() for label in window.sidebar().findChildren(QLabel))
    assert "UI preview" not in sidebar_text
    assert "demo data" not in sidebar_text.lower()
    # Sidebar now shows dynamic AI provider status; accept either configured or unconfigured state
    assert any(keyword in sidebar_text for keyword in ("Local voice", "Unconfigured", "Groq", "OpenAI", "Custom"))
    chat_text = " ".join(label.text() for label in window.chat_page().findChildren(QLabel))
    assert "Stage 3" not in " ".join(
        label.text() for label in window.chat_page()._empty.findChildren(QLabel)
    )
    assert "Voice mode" in " ".join(
        label.text() for label in window.chat_page()._empty.findChildren(QLabel)
    )
    assert "Stage 3" not in window.chat_page().composer()._mic_btn.toolTip()
    assert chat_text is not None


def test_closing_window_shuts_down_engine(qt_app):
    fake = FakeAssistant()
    bridge = EngineBridge(fake)
    theme = ThemeManager("dark", qt_app)
    win = MainWindow(theme, bridge=bridge)
    win.show()
    qt_app.processEvents()
    win.close()
    qt_app.processEvents()
    assert fake.shutdown_count == 1
    assert ("shutdown",) in fake.calls
    win.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qt_app.processEvents()


# --------------------------------------------------------------------- themes
def test_theme_toggle_and_settings_sync(window, qt_app):
    theme = window.theme_manager()
    settings = window.settings_page()
    assert theme.mode == "dark"
    assert settings.theme_combo().currentIndex() == 0

    window.top_bar().theme_button().click()
    qt_app.processEvents()
    assert theme.mode == "light"
    assert settings.theme_combo().currentIndex() == 1
    assert theme.palette.bg_base in qt_app.styleSheet()
    assert theme.palette.bg_base == "#F4F6FB"

    # Switching from the Settings combo syncs back to the top bar.
    settings.theme_combo().setCurrentIndex(0)
    qt_app.processEvents()
    assert theme.mode == "dark"
    assert theme.palette.bg_base in qt_app.styleSheet()

    # Every page and custom-painted widget survives a theme change.
    for key in PAGE_KEYS:
        window.show_page(key, animate=False)
        qt_app.processEvents()
        window.top_bar().theme_button().click()
        qt_app.processEvents()
    assert theme.mode in ("dark", "light")


def test_theme_switch_after_bubbles_deleted(window, qt_app):
    """Regression: deleted chat bubbles must not keep live theme signal slots."""
    import sys

    chat = window.chat_page()
    chat.new_conversation()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qt_app.processEvents()

    errors: list = []
    old_hook = sys.excepthook
    sys.excepthook = lambda *args: errors.append(args)
    try:
        window.top_bar().theme_button().click()
        qt_app.processEvents()
        window.show_page("voice", animate=False)
        qt_app.processEvents()
        window.voice_page().set_state("speaking")
        qt_app.processEvents()
        window.top_bar().theme_button().click()
        qt_app.processEvents()
        window.show_page("chat", animate=False)
        qt_app.processEvents()
    finally:
        sys.excepthook = old_hook
    assert errors == []
    assert window.theme_manager().mode == "dark"


def test_repeated_animated_page_switches(window, qt_app):
    """Regression: the page-fade animation deletes itself; later switches must not touch it."""
    import sys

    errors: list = []
    old_hook = sys.excepthook
    sys.excepthook = lambda *args: errors.append(args)
    try:
        window.show_page("voice")
        assert wait_until(lambda: window._fade_anim is None, 1500)
        window.show_page("memory")
        assert wait_until(lambda: window._fade_anim is None, 1500)
        # Rapid switching while a fade is still running must also be safe.
        window.show_page("history")
        window.show_page("activity")
        assert wait_until(lambda: window._fade_anim is None, 1500)
        qt_app.processEvents()
    finally:
        sys.excepthook = old_hook
    assert errors == []
    assert window.current_page_key() == "activity"
    assert window._stack.graphicsEffect() is None


# ----------------------------------------------------------------------- chat
def test_chat_starts_on_new_conversation_and_loads_history_on_request(window, qt_app):
    chat = window.chat_page()
    # App now restores the most recent conversation on startup (persistence feature).
    # The mock store has conversations, so one should be loaded.
    assert chat._conversation_id is not None
    assert len(chat._entries) > 0
    assert chat._empty_wrap.isHidden()
    # History should be synced to bridge
    assert len(window.bridge().snapshot_history()) > 0

    # Can still explicitly load a specific conversation
    chat.load_conversation(window.store().conversations[0].id)
    qt_app.processEvents()
    assert len(chat._entries) == 6
    roles = [message.role for message, _bubble in chat._entries]
    assert roles == ["user", "assistant", "user", "assistant", "user", "assistant"]
    # Japanese, English and Nepali text exists in the mock conversations.
    all_text = " ".join(
        [conversation.title for conversation in window.store().conversations]
        + [message.content for conversation in window.store().conversations for message in conversation.messages]
    )
    assert "日本語" in all_text
    assert "ネパール" in all_text
    assert "नेपाली" in all_text
    assert "dinner" in all_text
    # Retry is only offered on the latest assistant message.
    retry_buttons = buttons_with_icon(chat, "retry")
    assert sum(1 for button in retry_buttons if button.isVisible()) == 1
    # History was pushed into the bridge for voice turns / engine requests.
    assert window.bridge().snapshot_history() == chat.history()
    assert len(chat.history()) == 6


def test_chat_send_reply_copy_and_retry(window, qt_app, fake_assistant):
    chat = window.chat_page()
    composer = chat.composer()

    window.sidebar().new_conversation_requested.emit()
    qt_app.processEvents()
    assert chat._conversation_id is None
    assert chat._empty_wrap.isVisible()
    assert window.bridge().snapshot_history() == []

    composer._input.setPlainText("こんにちは、調子はどうですか？")
    assert composer.send_button().isEnabled()
    composer.send_button().click()
    qt_app.processEvents()

    # User bubble is added optimistically; prior history (without the new message) is sent.
    assert fake_assistant.named("send_text")[-1] == (
        "send_text",
        "こんにちは、調子はどうですか？",
        [],
        False,
    )
    assert len(window.store().conversations) == 6
    assert window.store().conversations[0].title == "こんにちは、調子はどうですか？"
    assert composer.is_busy()
    assert composer.start_stop_button().isVisible()
    assert not composer.send_button().isVisible()
    assert len(chat._entries) == 1
    assert window.bridge().snapshot_history() == [{"role": "user", "content": "こんにちは、調子はどうですか？"}]

    # ReplyStarted creates a hidden placeholder bubble.
    fake_assistant.emit(ReplyStarted())
    qt_app.processEvents()
    assert len(chat._entries) == 2
    placeholder = chat._entries[-1][1]
    assert placeholder.isHidden()
    assert composer.is_busy()

    # ReplyDelta appends streamed deltas to the placeholder bubble (Stage 4).
    fake_assistant.emit(ReplyDelta("こんにちは！元気ですよ。"))
    qt_app.processEvents()
    assert not placeholder.isHidden()
    assert placeholder._text.text() == "こんにちは！元気ですよ。"

    # ReplyFinished finalizes the bubble and clears the busy state.
    fake_assistant.emit(ReplyFinished("こんにちは！元気ですよ。", False))
    qt_app.processEvents()
    assert not composer.is_busy()
    assert composer.send_button().isVisible()
    assistant_message, assistant_bubble = chat._entries[-1]
    assert assistant_message.role == "assistant"
    assert assistant_message.content == "こんにちは！元気ですよ。"
    assert assistant_bubble._text.text() == assistant_message.content
    retry_btn = buttons_with_icon(assistant_bubble, "retry")[0]
    assert retry_btn.isVisible()
    assert window.bridge().snapshot_history() == [
        {"role": "user", "content": "こんにちは、調子はどうですか？"},
        {"role": "assistant", "content": "こんにちは！元気ですよ。"},
    ]

    # Copy the assistant reply to the clipboard.
    copy_btn = buttons_with_icon(assistant_bubble, "copy")[0]
    copy_btn.click()
    qt_app.processEvents()
    assert QApplication.clipboard().text() == assistant_message.content

    # Retry removes the last assistant bubble and asks the engine to regenerate.
    retry_btn.click()
    qt_app.processEvents()
    assert composer.is_busy()
    assert len(chat._entries) == 1
    assert fake_assistant.named("regenerate")[-1] == (
        "regenerate",
        [{"role": "user", "content": "こんにちは、調子はどうですか？"}],
        False,
    )
    fake_assistant.emit(ReplyStarted())
    fake_assistant.emit(ReplyDelta("やり直しの返事です。"))
    fake_assistant.emit(ReplyFinished("やり直しの返事です。", False))
    qt_app.processEvents()
    assert not composer.is_busy()
    assert len(chat._entries) == 2
    assert chat._entries[-1][0].content == "やり直しの返事です。"


def test_chat_text_turn_passes_existing_history(window, qt_app, fake_assistant):
    chat = window.chat_page()
    chat.load_conversation(window.store().conversations[0].id)
    qt_app.processEvents()
    composer = chat.composer()
    history_before = chat.history()
    assert len(history_before) == 6

    composer._input.setPlainText("追加の質問です")
    composer.send_button().click()
    qt_app.processEvents()

    assert fake_assistant.named("send_text")[-1] == (
        "send_text",
        "追加の質問です",
        history_before,
        False,
    )
    assert len(window.bridge().snapshot_history()) == 7
    assert window.bridge().snapshot_history()[-1] == {"role": "user", "content": "追加の質問です"}


def test_chat_stop_requests_cancel_and_removes_empty_placeholder(window, qt_app, fake_assistant):
    chat = window.chat_page()
    composer = chat.composer()

    chat.new_conversation()
    qt_app.processEvents()
    composer._input.setPlainText("Stop this reply early please")
    composer.send_button().click()
    qt_app.processEvents()
    assert composer.is_busy()

    fake_assistant.emit(ReplyStarted())
    qt_app.processEvents()
    assert len(chat._entries) == 2
    assert chat._entries[-1][1].isHidden()

    composer.start_stop_button().click()
    qt_app.processEvents()
    assert fake_assistant.named("stop_response") == [("stop_response",)]
    # Still busy until the engine confirms the cancellation.
    assert composer.is_busy()

    fake_assistant.emit(ReplyFinished("", True))
    qt_app.processEvents()
    assert not composer.is_busy()
    assert composer.send_button().isVisible()
    # The empty placeholder was removed; the user message stays.
    assert len(chat._entries) == 1
    assert chat.history() == [{"role": "user", "content": "Stop this reply early please"}]
    assert window.bridge().snapshot_history() == chat.history()


def test_chat_streaming_deltas_append_to_bubble(window, qt_app, fake_assistant):
    chat = window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    qt_app.processEvents()
    composer._input.setPlainText("streamed please")
    composer.send_button().click()
    qt_app.processEvents()

    fake_assistant.emit(ReplyStarted())
    fake_assistant.emit(ReplyDelta("こん"))
    fake_assistant.emit(ReplyDelta("にちは。"))
    fake_assistant.emit(ReplyDelta("元気？"))
    qt_app.processEvents()
    assert len(chat._entries) == 2
    message, bubble = chat._entries[-1]
    assert message.content == "こんにちは。元気？"
    assert bubble._text.text() == "こんにちは。元気？"
    assert not bubble.isHidden()
    assert composer.is_busy()

    fake_assistant.emit(ReplyFinished("こんにちは。元気？", False))
    qt_app.processEvents()
    assert not composer.is_busy()
    assert chat.history()[-1] == {"role": "assistant", "content": "こんにちは。元気？"}
    assert window.bridge().snapshot_history() == chat.history()


def test_chat_cancelled_partial_reply_is_kept(window, qt_app, fake_assistant):
    chat = window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    qt_app.processEvents()
    composer._input.setPlainText("partial please")
    composer.send_button().click()
    qt_app.processEvents()

    fake_assistant.emit(ReplyStarted())
    fake_assistant.emit(ReplyDelta("途中までの返事"))
    fake_assistant.emit(ReplyFinished("途中までの返事", True))
    qt_app.processEvents()

    assert not composer.is_busy()
    assert len(chat._entries) == 2
    message, bubble = chat._entries[-1]
    assert message.content == "途中までの返事"
    assert bubble._text.text() == "途中までの返事"
    assert not bubble.isHidden()
    assert chat.history()[-1] == {"role": "assistant", "content": "途中までの返事"}


def test_chat_error_bubble_is_shown_but_not_sent_as_history(window, qt_app, fake_assistant):
    chat = window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    qt_app.processEvents()
    composer._input.setPlainText("エラーになる質問")
    composer.send_button().click()
    qt_app.processEvents()

    fake_assistant.emit(ReplyStarted())
    qt_app.processEvents()
    message_text = "Groq rate limit reached. Wait a moment and try again."
    fake_assistant.emit(ErrorOccurred(message_text))
    fake_assistant.emit(ReplyFinished("", True))
    qt_app.processEvents()

    assert not composer.is_busy()
    assert len(chat._entries) == 2
    message, bubble = chat._entries[-1]
    assert not bubble.isHidden()
    assert bubble._text.text() == message_text
    # The error text is display-only: provider history stays clean.
    assert message.content == ""
    assert chat.history() == [{"role": "user", "content": "エラーになる質問"}]
    assert window.bridge().snapshot_history() == chat.history()
    # Retry is offered on the error bubble and re-sends the user message.
    retry_btn = buttons_with_icon(bubble, "retry")[0]
    assert retry_btn.isVisible()
    retry_btn.click()
    qt_app.processEvents()
    assert len(chat._entries) == 1
    assert fake_assistant.named("regenerate")[-1] == (
        "regenerate",
        [{"role": "user", "content": "エラーになる質問"}],
        False,
    )
    assert composer.is_busy()


def test_chat_error_without_pending_reply_is_ignored(window, qt_app, fake_assistant):
    chat = window.chat_page()
    entries_before = len(chat._entries)
    fake_assistant.emit(ErrorOccurred("Groq API key is missing. Add GROQ_API_KEY to the .env file and restart Personal AI."))
    qt_app.processEvents()
    assert len(chat._entries) == entries_before
    assert not chat.composer().is_busy()


def test_chat_new_conversation_cancels_pending_reply(window, qt_app, fake_assistant):
    chat = window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    qt_app.processEvents()
    composer._input.setPlainText("pending")
    composer.send_button().click()
    fake_assistant.emit(ReplyStarted())
    qt_app.processEvents()
    assert composer.is_busy()

    window.sidebar().new_conversation_requested.emit()
    qt_app.processEvents()
    assert fake_assistant.named("stop_response") == [("stop_response",)]
    assert not composer.is_busy()
    assert chat._entries == []
    assert chat._empty_wrap.isVisible()
    assert window.bridge().snapshot_history() == []

    # A late finish for the cancelled reply must not leak into the new conversation.
    fake_assistant.emit(ReplyFinished("late", False))
    qt_app.processEvents()
    assert chat._entries == []
    assert not composer.is_busy()


def test_chat_voice_utterance_and_reply_share_timeline(window, qt_app, fake_assistant):
    chat = window.chat_page()
    chat.new_conversation()
    qt_app.processEvents()

    window.show_page("voice", animate=False)
    qt_app.processEvents()
    assert fake_assistant.named("start_session") == [("start_session",)]

    # Simulates events coming from the engine while the Voice page is open.
    fake_assistant.emit(UserUtterance("こんにちは", "ja", "voice"))
    qt_app.processEvents()
    assert chat._conversation_id is not None
    assert chat._conversation_id != "conv-1"
    assert len(chat._entries) == 1
    assert chat._entries[0][0].role == "user"
    assert window.bridge().snapshot_history() == [{"role": "user", "content": "こんにちは"}]

    fake_assistant.emit(ReplyStarted())
    fake_assistant.emit(ReplyDelta("やあ、元気だよ。"))
    fake_assistant.emit(ReplyFinished("やあ、元気だよ。", False))
    qt_app.processEvents()
    assert len(chat._entries) == 2
    assert chat._entries[-1][1]._text.text() == "やあ、元気だよ。"
    assert chat._entries[-1][1].isHidden() is False
    assert window.bridge().snapshot_history() == [
        {"role": "user", "content": "こんにちは"},
        {"role": "assistant", "content": "やあ、元気だよ。"},
    ]
    assert not chat.composer().is_busy()

    window.voice_page()._chat_btn.click()
    qt_app.processEvents()
    assert window.current_page_key() == "chat"
    # Navigating away from voice no longer stops the session (keeps TTS alive).
    assert fake_assistant.named("stop_session") == []
    assert len(chat._entries) == 2


def test_chat_voice_mode_button_opens_voice_page(window, qt_app, fake_assistant):
    window.chat_page().composer()._voice_btn.click()
    qt_app.processEvents()
    assert window.current_page_key() == "voice"
    assert fake_assistant.named("start_session") == [("start_session",)]
    window.voice_page()._chat_btn.click()
    qt_app.processEvents()
    assert window.current_page_key() == "chat"
    # Navigating away keeps the voice session alive so in-progress TTS is not cut off.
    assert fake_assistant.named("stop_session") == []
    # Switching between non-voice pages never starts/stops the session.
    window.show_page("history", animate=False)
    window.show_page("settings", animate=False)
    qt_app.processEvents()
    assert len(fake_assistant.named("start_session")) == 1
    assert len(fake_assistant.named("stop_session")) == 0


def test_composer_reply_mode_toggle_and_tts_warmup(window, qt_app, fake_assistant):
    composer = window.chat_page().composer()
    button = composer.speak_button()

    # Default: typed replies are text only; nothing is pre-loaded.
    assert composer.speak_replies() is False
    assert not button.isChecked()
    assert button.text() == "Text only"
    assert button.property("_icon_name") == "volume-x"
    assert fake_assistant.named("warmup_tts") == []

    button.click()
    qt_app.processEvents()
    assert composer.speak_replies() is True
    assert button.text() == "Text + voice"
    assert button.property("_icon_name") == "volume-2"
    assert fake_assistant.named("warmup_tts") == [("warmup_tts",)]

    button.click()
    qt_app.processEvents()
    assert composer.speak_replies() is False
    assert button.text() == "Text only"
    assert button.property("_icon_name") == "volume-x"
    # Switching back to text-only does not restart the worker.
    assert fake_assistant.named("warmup_tts") == [("warmup_tts",)]


def test_chat_text_plus_voice_keeps_busy_until_speech_finishes(window, qt_app, fake_assistant):
    chat = window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    qt_app.processEvents()

    composer.speak_button().click()
    qt_app.processEvents()
    composer._input.setPlainText("声で答えて")
    composer.send_button().click()
    qt_app.processEvents()

    assert fake_assistant.named("send_text")[-1] == ("send_text", "声で答えて", [], True)
    assert composer.is_busy()
    assert not composer.speak_button().isEnabled()

    fake_assistant.emit(ReplyStarted())
    fake_assistant.emit(ReplyDelta("もちろんです。"))
    fake_assistant.emit(ReplyFinished("もちろんです。", False))
    qt_app.processEvents()

    # The text reply is final and already in history, but the engine is still speaking.
    message, bubble = chat._entries[-1]
    assert message.content == "もちろんです。"
    assert bubble._text.text() == "もちろんです。"
    assert chat.history()[-1] == {"role": "assistant", "content": "もちろんです。"}
    assert composer.is_busy()
    assert composer.start_stop_button().isVisible()
    assert not composer.send_button().isVisible()
    assert not composer.speak_button().isEnabled()

    # Generating speech / speaking are still part of the same turn.
    for state in ("generating_speech", "speaking"):
        fake_assistant.emit(StateChanged(AssistantState(state)))
        qt_app.processEvents()
        assert composer.is_busy()

    # Stop during the spoken reply asks the engine to cancel.
    composer.start_stop_button().click()
    qt_app.processEvents()
    assert fake_assistant.named("stop_response") == [("stop_response",)]
    assert composer.is_busy()

    fake_assistant.emit(StateChanged(AssistantState.INTERRUPTED))
    qt_app.processEvents()
    assert not composer.is_busy()
    assert composer.send_button().isVisible()
    assert composer.speak_button().isEnabled()
    # The reply mode stays selected for the next message.
    assert composer.speak_replies() is True
    assert len(chat._entries) == 2


def test_chat_text_plus_voice_returns_to_idle_and_retry_keeps_mode(
    window, qt_app, fake_assistant
):
    chat = window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    qt_app.processEvents()
    composer.speak_button().click()
    qt_app.processEvents()

    composer._input.setPlainText("質問です")
    composer.send_button().click()
    qt_app.processEvents()
    fake_assistant.emit(ReplyStarted())
    fake_assistant.emit(ReplyDelta("返事です"))
    fake_assistant.emit(ReplyFinished("返事です", False))
    qt_app.processEvents()
    assert composer.is_busy()
    for state in ("generating_speech", "speaking"):
        fake_assistant.emit(StateChanged(AssistantState(state)))
        qt_app.processEvents()
        assert composer.is_busy()
    fake_assistant.emit(StateChanged(AssistantState.IDLE))
    qt_app.processEvents()
    assert not composer.is_busy()
    assert composer.send_button().isVisible()
    assert composer.speak_button().isEnabled()

    # Retry also asks for the spoken reply while the toggle is on.
    retry_btn = buttons_with_icon(chat._entries[-1][1], "retry")[0]
    retry_btn.click()
    qt_app.processEvents()
    assert fake_assistant.named("regenerate")[-1] == (
        "regenerate",
        [{"role": "user", "content": "質問です"}],
        True,
    )
    assert composer.is_busy()


def test_chat_text_plus_voice_error_releases_composer(window, qt_app, fake_assistant):
    chat = window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    qt_app.processEvents()
    composer.speak_button().click()
    qt_app.processEvents()

    composer._input.setPlainText("音声で失敗する質問")
    composer.send_button().click()
    qt_app.processEvents()
    fake_assistant.emit(ReplyStarted())
    fake_assistant.emit(ReplyDelta("返事は届いた"))
    fake_assistant.emit(ReplyFinished("返事は届いた", False))
    qt_app.processEvents()
    assert composer.is_busy()

    # Speech generation fails after the text reply was already delivered.
    error_text = "Speech generation failed. Please try again."
    fake_assistant.emit(ErrorOccurred(error_text))
    fake_assistant.emit(StateChanged(AssistantState.ERROR, error_text))
    qt_app.processEvents()
    assert not composer.is_busy()
    assert composer.send_button().isVisible()
    assert len(chat._entries) == 2
    assert chat._entries[-1][0].content == "返事は届いた"
    assert chat._entries[-1][1]._text.text() == "返事は届いた"
    assert chat.history()[-1] == {"role": "assistant", "content": "返事は届いた"}

    # The empty trailing state back to idle keeps the composer usable.
    fake_assistant.emit(StateChanged(AssistantState.IDLE))
    qt_app.processEvents()
    assert not composer.is_busy()


# ---------------------------------------------------------------------- voice
def test_voice_page_has_no_preview_state_controls(window, qt_app):
    voice = window.voice_page()
    assert not hasattr(voice, "_state_buttons")
    assert not hasattr(voice, "_state_group")
    # No button on the page uses a voice-state label.
    state_labels = {info["label"] for info in VOICE_STATES.values()}
    button_texts = {button.text() for button in voice.findChildren(QPushButton)}
    assert button_texts.isdisjoint(state_labels)
    assert voice._mute_btn.text() == "Mute microphone"
    assert voice._stop_btn.text() == "Stop speaking"
    assert voice._retry_btn.text() == "Try again"
    assert voice._chat_btn.text() == "Switch to chat"
    assert voice._retry_btn.isHidden()
    assert not voice._stop_btn.isEnabled()


def test_voice_page_renders_engine_states(window, qt_app, fake_assistant):
    window.show_page("voice", animate=False)
    qt_app.processEvents()
    voice = window.voice_page()
    waveform = voice.waveform()
    assert set(STATE_ORDER) == set(VOICE_STATES)

    for key in STATE_ORDER:
        fake_assistant.emit(StateChanged(AssistantState(key)))
        qt_app.processEvents()
        info = VOICE_STATES[key]
        assert voice.state == key
        assert voice._state_pill.text() == info["label"]
        assert voice._title.text() == info["title"]
        assert voice._description.text() == info["description"]
        assert voice._stop_btn.isEnabled() == (key in STOP_ENABLED)
        assert voice._retry_btn.isHidden() == (key not in RETRY_VISIBLE)
        if info["animated"] and voice.isVisible():
            assert waveform.is_animating(), key
        elif not info["animated"]:
            assert not waveform.is_animating(), key

    # The ERROR state shows the engine's detail message instead of the generic text.
    detail = "Groq API key is missing. Add GROQ_API_KEY to the .env file in the project folder and restart Personal AI."
    fake_assistant.emit(StateChanged(AssistantState.ERROR, detail))
    qt_app.processEvents()
    assert voice.state == "error"
    assert voice._description.text() == detail
    assert not waveform.is_animating()
    assert not voice._retry_btn.isHidden()

    # States also arrive while another page is visible.
    window.show_page("chat", animate=False)
    qt_app.processEvents()
    fake_assistant.emit(StateChanged(AssistantState.LISTENING))
    qt_app.processEvents()
    assert voice.state == "listening"
    assert not waveform.is_animating()  # page hidden -> animation timer stopped


def test_voice_controls_send_engine_commands(window, qt_app, fake_assistant):
    window.show_page("voice", animate=False)
    qt_app.processEvents()
    voice = window.voice_page()

    # Try again (visible on error/offline) restarts the session.
    fake_assistant.emit(StateChanged(AssistantState.ERROR, "Microphone unavailable"))
    qt_app.processEvents()
    assert not voice._retry_btn.isHidden()
    voice._retry_btn.click()
    qt_app.processEvents()
    assert fake_assistant.named("restart_session") == [("restart_session",)]

    # Stop speaking / Stop reply sends stop_response when active.
    fake_assistant.emit(StateChanged(AssistantState.SPEAKING))
    qt_app.processEvents()
    assert voice._stop_btn.isEnabled()
    voice._stop_btn.click()
    qt_app.processEvents()
    assert fake_assistant.named("stop_response") == [("stop_response",)]

    fake_assistant.emit(StateChanged(AssistantState.THINKING))
    qt_app.processEvents()
    assert voice._stop_btn.isEnabled()

    # Mute toggles push the state to the engine; clicking does not change local state by timer.
    assert not voice.is_muted()
    voice._mute_btn.click()
    qt_app.processEvents()
    assert voice.is_muted()
    assert "muted" in voice._mute_btn.text().lower()
    assert fake_assistant.named("set_muted") == [("set_muted", True)]
    voice._mute_shortcut.activated.emit()
    qt_app.processEvents()
    assert not voice.is_muted()
    assert fake_assistant.named("set_muted") == [("set_muted", True), ("set_muted", False)]


def test_voice_wake_controls_and_mic_indicator(window, qt_app, fake_assistant):
    window.show_page("voice", animate=False)
    qt_app.processEvents()
    voice = window.voice_page()

    # The engine is the source of truth for the live microphone indicator.
    assert voice.mic_status_text() == "Microphone off"
    fake_assistant.emit(MicStatusChanged(True, False, "Listening for Hey Jarvis"))
    qt_app.processEvents()
    assert voice.is_mic_active()
    assert voice.mic_status_text() == "Microphone active"
    assert "Hey Jarvis" in voice.mic_pill().toolTip()
    fake_assistant.emit(MicStatusChanged(False, True, "Microphone muted"))
    qt_app.processEvents()
    assert not voice.is_mic_active()
    assert voice.mic_status_text() == "Microphone muted"

    # Wake state updates the toggle, phrase selector and chip together.
    fake_assistant.emit(WakeStateChanged(True, "alexa", "Alexa", True, ""))
    qt_app.processEvents()
    assert voice.is_wake_enabled()
    assert voice.wake_phrase_key() == "alexa"
    assert voice.wake_selector().currentData() == "alexa"
    assert "Alexa" in voice._wake_chip.text()
    fake_assistant.emit(WakeStateChanged(False, "alexa", "Alexa", True, ""))
    qt_app.processEvents()
    assert not voice.is_wake_enabled()
    assert not voice.wake_toggle().isChecked()
    assert voice._wake_chip.text() == "Wake word: Off"
    fake_assistant.emit(WakeStateChanged(True, "hey_mycroft", "Hey Mycroft", False, "model missing"))
    qt_app.processEvents()
    assert voice.wake_phrase_key() == "hey_mycroft"
    assert "unavailable" in voice._wake_chip.text()

    # UI controls push the same commands the engine uses.
    voice.wake_toggle().click()
    qt_app.processEvents()
    assert fake_assistant.named("set_wake_word_enabled") == [
        ("set_wake_word_enabled", False)
    ]
    voice.wake_selector().setCurrentIndex(voice.wake_selector().findData("hey_rhasspy"))
    qt_app.processEvents()
    assert fake_assistant.named("set_wake_phrase") == [("set_wake_phrase", "hey_rhasspy")]
    voice.push_to_talk_button().click()
    qt_app.processEvents()
    assert fake_assistant.named("push_to_talk") == [("push_to_talk",)]

    fake_assistant.emit(WakeWordDetected("Hey Rhasspy", 0.88))
    qt_app.processEvents()
    assert voice.last_detected_wake() == ("Hey Rhasspy", 0.88)
    assert "Hey Rhasspy" in voice.mic_pill().toolTip()


def test_voice_waveform_animation_tracks_visibility(window, qt_app, fake_assistant):
    voice = window.voice_page()
    waveform = voice.waveform()

    # Idle: no animation timer while visible.
    window.show_page("voice", animate=False)
    qt_app.processEvents()
    fake_assistant.emit(StateChanged(AssistantState.IDLE))
    qt_app.processEvents()
    assert not waveform.is_animating()

    fake_assistant.emit(StateChanged(AssistantState.LISTENING))
    qt_app.processEvents()
    assert waveform.is_animating()

    # Timer stops when the page is hidden, resumes when shown again.
    window.show_page("chat", animate=False)
    qt_app.processEvents()
    assert not waveform.is_animating()
    window.show_page("voice", animate=False)
    qt_app.processEvents()
    assert waveform.is_animating()

    fake_assistant.emit(StateChanged(AssistantState.INTERRUPTED))
    qt_app.processEvents()
    assert not waveform.is_animating()


# -------------------------------------------------------------------- history
def test_history_search_rename_delete(window, qt_app, monkeypatch):
    window.show_page("history", animate=False)
    qt_app.processEvents()
    history = window.history_page()
    store = window.store()

    total = len(store.conversations)
    assert len(history.cards()) == total
    assert history._count.text() == f"{total} conversations"

    history.search_box().setText("नेपाली")
    qt_app.processEvents()
    assert len(history.cards()) == 1
    assert history._count.text() == f"1 of {total} conversations"

    history.search_box().setText("zzz-no-match")
    qt_app.processEvents()
    assert len(history.cards()) == 0
    assert history._empty_no_results.isVisible()

    history.search_box().clear()
    qt_app.processEvents()
    assert len(history.cards()) == total

    # Rename via the dialog (patched to return a fixed value).
    target_id = store.conversations[0].id
    monkeypatch.setattr(
        "app.interface.pages.history_page.TextInputDialog.get_text",
        staticmethod(lambda *args, **kwargs: "Renamed conversation"),
    )
    history._rename(target_id)
    qt_app.processEvents()
    assert store.get_conversation(target_id).title == "Renamed conversation"

    # Delete via the confirmation dialog (patched to accept).
    monkeypatch.setattr(ConfirmDialog, "ask", staticmethod(lambda *args, **kwargs: True))
    history._delete(target_id)
    qt_app.processEvents()
    assert store.get_conversation(target_id) is None
    assert len(history.cards()) == total - 1


def test_history_open_conversation_switches_to_chat(window, qt_app):
    window.show_page("history", animate=False)
    qt_app.processEvents()
    history = window.history_page()
    store = window.store()
    conversation = store.conversations[1]

    history.open_requested.emit(conversation.id)
    qt_app.processEvents()
    assert window.current_page_key() == "chat"
    assert window.chat_page()._conversation_id == conversation.id
    assert len(window.chat_page()._entries) == len(conversation.messages)
    assert window.bridge().snapshot_history() == window.chat_page().history()


# --------------------------------------------------------------------- memory
def test_memory_toggle_crud_and_settings_sync(window, qt_app, monkeypatch):
    window.show_page("memory", animate=False)
    qt_app.processEvents()
    memory = window.memory_page()
    settings = window.settings_page()
    store = window.store()

    assert store.memory_enabled
    assert len(memory.memory_cards()) == len(store.memories) == 4

    # Turning memory off on the Memory page disables it everywhere.
    memory.toggle_switch().click()
    qt_app.processEvents()
    assert not store.memory_enabled
    assert memory._off_banner.isVisible()
    assert not settings.memory_toggle().isChecked()
    assert not memory._add_btn.isEnabled()

    # Turning it back on from the Settings page syncs back to Memory.
    settings.memory_toggle().click()
    qt_app.processEvents()
    assert store.memory_enabled
    assert memory.toggle_switch().isChecked()
    assert not memory._off_banner.isVisible()

    # Add, edit and delete memories (dialogs patched).
    monkeypatch.setattr(
        "app.interface.pages.memory_page.TextInputDialog.get_text",
        staticmethod(lambda *args, **kwargs: "Prefers short answers in the morning."),
    )
    memory._add_memory()
    qt_app.processEvents()
    assert len(store.memories) == 5
    assert len(memory.memory_cards()) == 5

    memory_id = store.memories[0].id
    memory._edit_memory(memory_id)
    qt_app.processEvents()
    assert store.memories[0].content == "Prefers short answers in the morning."

    monkeypatch.setattr(ConfirmDialog, "ask", staticmethod(lambda *args, **kwargs: True))
    memory._delete_memory(memory_id)
    qt_app.processEvents()
    assert len(store.memories) == 4


# ------------------------------------------------------------------- activity
def test_activity_page_live_metrics_and_errors(window, qt_app):
    window.show_page("activity", animate=False)
    qt_app.processEvents()
    activity = window.activity_page()
    assert activity.isVisible()
    from PySide6.QtWidgets import QFrame, QLabel

    metric_cards = [w for w in activity.findChildren(QFrame) if w.property("card") == "true"]
    # Seven metric cards + model status card + recent errors card.
    assert len(metric_cards) == 9

    # No synthetic values before the first turn.
    assert all(label.text() == "—" for label in activity._metric_values.values())

    snapshot = window.bridge().engine_status_snapshot()
    assert snapshot["ai_ready"] is False
    assert snapshot["stt_model"] == "base"

    activity.on_timing_event(
        TimingEvent(
            turn_id=1,
            first_audio_s=1.25,
            stt_s=0.4,
            first_token_s=0.3,
            text_complete_s=1.1,
            total_s=2.75,
            ram_mb=612.4,
            cpu_percent=18.6,
        )
    )
    qt_app.processEvents()
    assert activity._metric_values["first_audio"].text() == "1.25"
    assert activity._metric_values["ram"].text() == "612"
    assert activity._metric_values["cpu"].text() == "19"

    activity.on_error(" Microphone disconnected. Reconnect it and try again. ")
    qt_app.processEvents()
    error_labels = [
        w.text()
        for w in activity.findChildren(QLabel)
        if "Microphone disconnected" in w.text()
    ]
    assert len(error_labels) == 1

    activity.set_timings_visible(False)
    assert activity._metrics_host.isVisible() is False


# ------------------------------------------------------------------- settings
def test_settings_sections(window, qt_app):
    window.show_page("settings", animate=False)
    qt_app.processEvents()
    settings = window.settings_page()
    assert settings.current_section() == "general"
    for key in ("ai", "voice", "performance", "privacy", "general"):
        settings._section_buttons[key].click()
        qt_app.processEvents()
        assert settings.current_section() == key
        assert settings._section_buttons[key].isChecked()

    # The Performance toggle now controls the Activity metric cards.
    settings._timing_toggle.setChecked(False)
    qt_app.processEvents()
    assert window.activity_page()._metrics_host.isHidden() is True
    settings._timing_toggle.setChecked(True)
    qt_app.processEvents()
    assert window.activity_page()._metrics_host.isHidden() is False


def test_settings_wake_controls_and_mic_status(window, qt_app, fake_assistant):
    window.show_page("settings", animate=False)
    qt_app.processEvents()
    settings = window.settings_page()
    settings._section_buttons["voice"].click()
    qt_app.processEvents()

    # Both the Voice section and the Privacy section show the same state.
    assert settings.wake_toggle().isChecked()
    fake_assistant.emit(WakeStateChanged(True, "alexa", "Alexa", True, ""))
    qt_app.processEvents()
    assert settings.wake_selector().currentData() == "alexa"
    fake_assistant.emit(MicStatusChanged(True, False, "Listening for Alexa"))
    qt_app.processEvents()
    assert settings.privacy_mic_status_text() == "Microphone active"
    fake_assistant.emit(MicStatusChanged(False, True, "Microphone muted"))
    qt_app.processEvents()
    assert settings.privacy_mic_status_text() == "Microphone muted"

    settings.wake_toggle().click()
    qt_app.processEvents()
    assert fake_assistant.named("set_wake_word_enabled") == [
        ("set_wake_word_enabled", False)
    ]
    assert not settings._privacy_wake_toggle.isChecked()

    # The privacy toggle is the same command, not a separate local setting.
    settings._privacy_wake_toggle.click()
    qt_app.processEvents()
    assert fake_assistant.named("set_wake_word_enabled")[-1] == (
        "set_wake_word_enabled",
        True,
    )
    assert settings.wake_toggle().isChecked()

    settings.wake_selector().setCurrentIndex(settings.wake_selector().findData("hey_jarvis"))
    qt_app.processEvents()
    assert fake_assistant.named("set_wake_phrase") == [("set_wake_phrase", "hey_jarvis")]


def test_voice_and_settings_continuous_listen_controls_sync(window, qt_app, fake_assistant):
    window.show_page("voice", animate=False)
    qt_app.processEvents()
    voice = window.voice_page()
    settings = window.settings_page()

    # Default is off on both pages.
    assert not voice.is_continuous_listen()
    assert not voice._continuous_toggle.isChecked()
    assert not settings._continuous_listen.isChecked()

    voice_signals: list[bool] = []
    settings_signals: list[bool] = []
    voice.continuous_listen_changed.connect(voice_signals.append)
    settings.continuous_listen_changed.connect(settings_signals.append)

    # Toggling ON from Voice page updates chip, syncs Settings toggle and forwards to engine once.
    voice._continuous_toggle.click()
    qt_app.processEvents()
    assert voice.is_continuous_listen()
    assert " · continuous" in voice._wake_chip.text()
    assert "?" not in voice._wake_chip.text()
    assert settings._continuous_listen.isChecked()
    assert voice_signals == [True]
    assert settings_signals == []
    assert fake_assistant.named("set_continuous_listen") == [("set_continuous_listen", True)]

    # Disabling wake word hides the continuous suffix in the chip.
    fake_assistant.emit(WakeStateChanged(False, "hey_jarvis", "Hey Jarvis", True, ""))
    qt_app.processEvents()
    assert voice._wake_chip.text() == "Wake word: Off"
    fake_assistant.emit(WakeStateChanged(True, "hey_jarvis", "Hey Jarvis", True, ""))
    qt_app.processEvents()
    assert " · continuous" in voice._wake_chip.text()

    # Toggling OFF from Settings syncs back to Voice page and forwards to engine exactly once.
    window.show_page("settings", animate=False)
    settings._section_buttons["voice"].click()
    qt_app.processEvents()
    settings._continuous_listen.click()
    qt_app.processEvents()
    assert not settings._continuous_listen.isChecked()
    assert not voice.is_continuous_listen()
    assert "continuous" not in voice._wake_chip.text()
    assert voice_signals == [True]
    assert settings_signals == [False]
    assert fake_assistant.named("set_continuous_listen") == [
        ("set_continuous_listen", True),
        ("set_continuous_listen", False),
    ]


def test_settings_delete_history_clears_everything(window, qt_app, monkeypatch):
    window.chat_page().load_conversation(window.store().conversations[0].id)
    window.show_page("settings", animate=False)
    qt_app.processEvents()
    settings = window.settings_page()
    store = window.store()

    settings.show_section("privacy")
    qt_app.processEvents()
    assert settings.delete_button().isEnabled()

    # Declining keeps the conversations.
    monkeypatch.setattr(ConfirmDialog, "ask", staticmethod(lambda *args, **kwargs: False))
    settings.delete_button().click()
    qt_app.processEvents()
    assert len(store.conversations) == 5

    # Accepting removes them, and the chat page falls back to a new conversation.
    monkeypatch.setattr(ConfirmDialog, "ask", staticmethod(lambda *args, **kwargs: True))
    settings.delete_button().click()
    qt_app.processEvents()
    assert store.conversations == []
    assert not settings.delete_button().isEnabled()
    assert window.chat_page()._conversation_id is None
    assert not window.chat_page()._empty_wrap.isHidden()
    assert window.chat_page()._entries == []
    assert window.bridge().snapshot_history() == []

    # History page shows its empty state too.
    window.show_page("history", animate=False)
    qt_app.processEvents()
    history = window.history_page()
    assert history.cards() == []
    assert history._empty_no_conversations.isVisible()


# --------------------------------------------------------------- misc checks
def test_no_animation_timers_when_idle(window, qt_app):
    window.show_page("chat", animate=False)
    qt_app.processEvents()
    voice = window.voice_page()
    assert not voice.waveform().is_animating()
    chat = window.chat_page()
    assert not hasattr(chat, "_typing_timer")
    assert not hasattr(chat, "_delay_timer")


def test_ui_does_not_import_services_or_audio():
    import app.interface.bridge as bridge_module
    import app.interface.main_window as mw

    for module in (mw, bridge_module):
        source = open(module.__file__, encoding="utf-8").read()
        for forbidden in ("sounddevice", "faster_whisper", "groq", "kokoro", "sqlite3"):
            assert forbidden not in source.lower(), (module.__name__, forbidden)


def test_core_and_services_are_pyside6_free():
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "app"
    checked = 0
    for folder in ("core", "ai", "voice", "storage", "translation"):
        for path in (root / folder).rglob("*.py"):
            checked += 1
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                else:
                    continue
                for name in names:
                    assert not name.startswith(("PySide6", "PySide")), (
                        f"{path} must not import {name}"
                    )
    assert checked > 0

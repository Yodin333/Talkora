"""Smoke tests for the Stage 2 desktop UI preview.

Run headless with the Qt "offscreen" platform. No pytest-qt dependency: we drive
Qt directly with QApplication.processEvents() and small wait loops.
"""

from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication, QPushButton

from app.interface.components.confirm_dialog import ConfirmDialog
from app.interface.components.waveform import STATE_ORDER, VOICE_STATES
from app.interface.main_window import PAGE_KEYS, PAGE_META, MainWindow, configure_application
from app.interface.themes.manager import ThemeManager


@pytest.fixture(scope="session")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    configure_application(app)
    yield app


@pytest.fixture()
def window(qt_app):
    theme = ThemeManager("dark", qt_app)
    theme.apply(qt_app)
    win = MainWindow(theme)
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
def test_chat_initial_mock_conversation(window, qt_app):
    chat = window.chat_page()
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


def test_chat_send_demo_reply_copy_and_retry(window, qt_app):
    chat = window.chat_page()
    composer = chat.composer()

    window.sidebar().new_conversation_requested.emit()
    qt_app.processEvents()
    assert chat._conversation_id is None
    assert chat._empty_wrap.isVisible()

    composer._input.setPlainText("こんにちは、調子はどうですか？")
    assert composer.send_button().isEnabled()
    composer.send_button().click()
    qt_app.processEvents()

    assert len(window.store().conversations) == 6
    assert window.store().conversations[0].title == "こんにちは、調子はどうですか？"
    assert composer.is_busy()
    assert composer.start_stop_button().isVisible()

    # Wait for the simulated stream to finish.
    assert wait_until(lambda: not composer.is_busy(), 12000)
    assert len(chat._entries) == 2
    assistant_message, assistant_bubble = chat._entries[-1]
    assert assistant_message.role == "assistant"
    assert assistant_message.content
    assert assistant_bubble._text.text() == assistant_message.content

    # Copy the assistant reply to the clipboard.
    copy_btn = buttons_with_icon(assistant_bubble, "copy")[0]
    copy_btn.click()
    qt_app.processEvents()
    assert QApplication.clipboard().text() == assistant_message.content

    # Retry removes the last assistant bubble and streams a new reply.
    retry_btn = buttons_with_icon(assistant_bubble, "retry")[0]
    retry_btn.click()
    qt_app.processEvents()
    assert composer.is_busy()
    assert len(chat._entries) == 1
    assert wait_until(lambda: not composer.is_busy(), 12000)
    assert len(chat._entries) == 2
    assert chat._entries[-1][0].role == "assistant"


def test_chat_stop_keeps_partial_reply(window, qt_app):
    chat = window.chat_page()
    composer = chat.composer()

    chat.new_conversation()
    qt_app.processEvents()
    composer._input.setPlainText("Stop this reply early please")
    composer.send_button().click()
    qt_app.processEvents()
    assert composer.is_busy()

    # Wait until streaming has started and produced some text.
    assert wait_until(lambda: len(chat._entries) == 2 and bool(chat._entries[-1][0].content), 5000)
    composer.start_stop_button().click()
    qt_app.processEvents()

    assert not composer.is_busy()
    assert composer.send_button().isVisible()
    partial = chat._entries[-1][0].content
    assert partial and len(partial) < len(chat._stream_text or partial) + 1
    # Nothing new arrives after stopping.
    assert not wait_until(lambda: len(chat._entries[-1][0].content) > len(partial), 500)


def test_chat_voice_mode_button_opens_voice_page(window, qt_app):
    window.chat_page().composer()._voice_btn.click()
    qt_app.processEvents()
    assert window.current_page_key() == "voice"
    window.voice_page()._chat_btn.click()
    qt_app.processEvents()
    assert window.current_page_key() == "chat"


# ---------------------------------------------------------------------- voice
def test_voice_states_and_waveform_timer(window, qt_app):
    window.show_page("voice", animate=False)
    qt_app.processEvents()
    voice = window.voice_page()
    waveform = voice.waveform()

    assert len(voice._state_buttons) == 10
    assert set(STATE_ORDER) == set(VOICE_STATES)

    # Idle: no animation timer while visible.
    voice.set_state("idle")
    qt_app.processEvents()
    assert not waveform.is_animating()

    for key in STATE_ORDER:
        voice.set_state(key)
        qt_app.processEvents()
        info = VOICE_STATES[key]
        assert voice.state == key
        assert voice._state_pill.text() == info["label"]
        assert voice._title.text() == info["title"]
        assert voice._stop_btn.isEnabled() == (key in ("generating_speech", "speaking"))
        assert voice._state_buttons[key].isChecked()
        if info["animated"] and voice.isVisible():
            assert waveform.is_animating(), key
        elif not info["animated"]:
            assert not waveform.is_animating(), key

    # Stop speaking from "speaking" interrupts and then returns to idle.
    voice.set_state("speaking")
    voice._stop_btn.click()
    qt_app.processEvents()
    assert voice.state == "interrupted"
    assert not waveform.is_animating()
    assert wait_until(lambda: voice.state == "idle", 3000)

    # Timer stops when the page is hidden.
    voice.set_state("listening")
    qt_app.processEvents()
    assert waveform.is_animating()
    window.show_page("chat", animate=False)
    qt_app.processEvents()
    assert not waveform.is_animating()


def test_voice_mute_and_shortcut(window, qt_app):
    window.show_page("voice", animate=False)
    qt_app.processEvents()
    voice = window.voice_page()
    assert not voice.is_muted()
    voice._mute_btn.click()
    qt_app.processEvents()
    assert voice.is_muted()
    assert "muted" in voice._mute_btn.text().lower()
    voice._mute_shortcut.activated.emit()
    qt_app.processEvents()
    assert not voice.is_muted()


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
def test_activity_page_sample_cards(window, qt_app):
    window.show_page("activity", animate=False)
    qt_app.processEvents()
    activity = window.activity_page()
    assert activity.isVisible()
    from PySide6.QtWidgets import QFrame

    metric_cards = [w for w in activity.findChildren(QFrame) if w.property("card") == "true"]
    # Six metric cards + model status card + recent errors card.
    assert len(metric_cards) == 8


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


def test_settings_delete_history_clears_everything(window, qt_app, monkeypatch):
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
    assert not chat._typing_timer.isActive()
    assert not chat._delay_timer.isActive()


def test_ui_does_not_import_services_or_audio():
    import app.interface.main_window as mw

    source = open(mw.__file__, encoding="utf-8").read()
    for forbidden in ("sounddevice", "faster_whisper", "groq", "kokoro", "sqlite3"):
        assert forbidden not in source.lower()

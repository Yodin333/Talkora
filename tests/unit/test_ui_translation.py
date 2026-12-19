"""UI tests for the offline Translation page (fake translation service).

Run headless with the Qt "offscreen" platform. The page talks to the fake
translation manager only through the real ``EngineBridge``.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app.interface.bridge import EngineBridge
from app.interface.components.confirm_dialog import ConfirmDialog
from app.interface.main_window import PAGE_META, PAGE_KEYS, MainWindow, configure_application
from app.interface.themes.manager import ThemeManager
from app.translation.translation_manager import (
    ModelInstallProgress,
    ModelOperationFinished,
    ModelStatusChanged,
    SpeechStateChanged,
    TranslationCompleted,
    TranslationFailed,
    TranslationStarted,
)
from app.translation.catalog import CatalogPackage, CatalogSnapshot
from app.translation.translator import InstallProgress, ModelStatus


# ----------------------------------------------------------------------- fakes
def missing_statuses() -> tuple[ModelStatus, ...]:
    return (
        ModelStatus("en", "ja", "missing"),
        ModelStatus("ja", "en", "missing"),
    )


def statuses_with(installed: tuple[str, str] | None = None) -> tuple[ModelStatus, ...]:
    result = []
    for pair in (("en", "ja"), ("ja", "en")):
        if pair == installed:
            result.append(
                ModelStatus(pair[0], pair[1], "installed", version="1.1", path="fake")
            )
        else:
            result.append(ModelStatus(pair[0], pair[1], "missing"))
    return tuple(result)


class FakeTranslation:
    def __init__(self, statuses=None) -> None:
        self.listeners: list = []
        self.calls: list[tuple] = []
        self.statuses = missing_statuses() if statuses is None else tuple(statuses)
        self._counter = 0

    # manager API used through EngineBridge
    def add_listener(self, listener) -> None:
        if listener not in self.listeners:
            self.listeners.append(listener)

    def remove_listener(self, listener) -> None:
        if listener in self.listeners:
            self.listeners.remove(listener)

    def translate(self, text, source="auto", target="ja"):
        self._counter += 1
        request_id = f"tr-{self._counter}"
        self.calls.append(("translate", text, source, target))
        return request_id

    def speak_translation(self, text, lang) -> None:
        self.calls.append(("speak_translation", text, lang))

    def stop_speech(self) -> None:
        self.calls.append(("stop_speech",))

    def discard_speech(self) -> None:
        self.calls.append(("discard_speech",))

    def install_model(self, from_code, to_code, package=None) -> None:
        self.calls.append(("install_model", from_code, to_code, package))

    def cancel_install(self, from_code, to_code) -> None:
        self.calls.append(("cancel_install", from_code, to_code))

    def remove_model(self, from_code, to_code) -> None:
        self.calls.append(("remove_model", from_code, to_code))

    def refresh_models(self) -> None:
        self.calls.append(("refresh_models",))

    def model_statuses(self):
        return tuple(self.statuses)

    # test helpers
    def emit(self, event) -> None:
        for listener in list(self.listeners):
            listener(event)

    def named(self, name: str) -> list[tuple]:
        return [call for call in self.calls if call[0] == name]


class FakeAssistant:
    def __init__(self, translation=None) -> None:
        self.translation = translation
        self.listeners: list = []
        self.calls: list[tuple] = []
        self.history_provider = None

    def add_listener(self, listener) -> None:
        self.listeners.append(listener)

    def remove_listener(self, listener) -> None:
        if listener in self.listeners:
            self.listeners.remove(listener)

    def set_history_provider(self, provider) -> None:
        self.history_provider = provider

    def start_session(self) -> None:
        self.calls.append(("start_session",))

    def stop_session(self) -> None:
        self.calls.append(("stop_session",))

    def restart_session(self) -> None:
        self.calls.append(("restart_session",))

    def send_text(self, text, history=None, *, speak=False) -> None:
        self.calls.append(("send_text", text, bool(speak)))

    def regenerate(self, history=None, *, speak=False) -> None:
        self.calls.append(("regenerate", bool(speak)))

    def warmup_tts(self) -> None:
        self.calls.append(("warmup_tts",))

    def stop_response(self) -> None:
        self.calls.append(("stop_response",))

    def set_muted(self, muted) -> None:
        self.calls.append(("set_muted", bool(muted)))

    def shutdown(self) -> None:
        self.calls.append(("shutdown",))


class Stack:
    def __init__(self, qt_app, translation, assistant, bridge, theme, window) -> None:
        self.qt_app = qt_app
        self.translation = translation
        self.assistant = assistant
        self.bridge = bridge
        self.theme = theme
        self.window = window


@pytest.fixture(scope="session")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    configure_application(app)
    yield app


@pytest.fixture()
def make_stack(qt_app):
    created: list[Stack] = []

    def factory(*, with_translation: bool = True, statuses=None, translation=None) -> Stack:
        if not with_translation:
            fake_translation = None
        elif translation is not None:
            fake_translation = translation
        else:
            fake_translation = FakeTranslation(statuses=statuses)
        assistant = FakeAssistant(fake_translation)
        theme = ThemeManager("dark", qt_app)
        theme.apply(qt_app)
        bridge = EngineBridge(assistant)
        window = MainWindow(theme, bridge=bridge)
        window.show()
        qt_app.processEvents()
        stack = Stack(qt_app, fake_translation, assistant, bridge, theme, window)
        created.append(stack)
        return stack

    yield factory
    for stack in created:
        stack.window.close()
        stack.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        stack.qt_app.processEvents()
    created.clear()


def show_translation(stack: Stack):
    stack.window.show_page("translation", animate=False)
    stack.qt_app.processEvents()
    return stack.window.translation_page()


def complete_translation(
    stack: Stack,
    page,
    *,
    source_text="Hello",
    translated="こんにちは",
    from_code="en",
    to_code="ja",
) -> str:
    page._input.setPlainText(source_text)
    stack.qt_app.processEvents()
    page._translate_btn.click()
    stack.qt_app.processEvents()
    request_id = page._pending_request_id
    assert request_id
    stack.translation.emit(TranslationStarted(request_id, from_code, to_code))
    stack.translation.emit(
        TranslationCompleted(
            request_id, source_text, translated, from_code, to_code, 0.12
        )
    )
    stack.qt_app.processEvents()
    return request_id


def combo_data(combo) -> list[str]:
    return [str(combo.itemData(index)) for index in range(combo.count())]


def combo_texts(combo) -> list[str]:
    return [combo.itemText(index) for index in range(combo.count())]


# ---------------------------------------------------------------- shell / nav
def test_translation_page_navigation_and_sidebar_entry(make_stack):
    stack = make_stack()
    win = stack.window
    assert PAGE_KEYS[:3] == ("chat", "voice", "translation")
    assert PAGE_META["translation"] == (
        "Translation",
        "Offline English ↔ Japanese translation and speech",
    )
    button = win.sidebar().button_for("translation")
    assert button.text() == "Translation"
    assert button.property("_icon_name") == "languages"

    button.click()
    stack.qt_app.processEvents()
    assert win.current_page_key() == "translation"
    assert win.top_bar()._title.text() == "Translation"
    assert win.top_bar()._subtitle.text() == PAGE_META["translation"][1]
    assert win._stack.currentWidget() is win.translation_page()
    # Entering the page refreshes model statuses.
    assert ("refresh_models",) in stack.translation.calls

    sequences = {shortcut.key().toString() for shortcut in win._shortcuts}
    assert "Ctrl+3" in sequences
    for index in range(1, len(PAGE_KEYS) + 1):
        assert f"Ctrl+{index}" in sequences

    sidebar_text = " ".join(label.text() for label in win.sidebar().findChildren(QLabel))
    # Sidebar now shows dynamic AI provider status; check for meaningful content
    assert any(keyword in sidebar_text for keyword in ("Local voice", "Unconfigured", "Groq", "OpenAI", "Custom"))
    # The sidebar with the extra navigation item still fits the minimum height.
    assert win.sidebar().minimumSizeHint().height() <= 640


def test_translation_initial_controls_and_defaults(make_stack):
    stack = make_stack()
    page = show_translation(stack)

    assert combo_data(page._source_combo) == ["auto", "en", "ja"]
    assert combo_texts(page._source_combo) == ["Auto-detect", "English", "日本語"]
    assert page._source_combo.currentData() == "auto"
    assert combo_data(page._target_combo) == ["en", "ja"]
    assert combo_texts(page._target_combo) == ["English", "日本語"]
    assert page._target_combo.currentData() == "ja"

    assert page._char_count.text() == "0 / 2,000"
    assert not page._translate_btn.isEnabled()
    assert page._clear_btn.isEnabled()
    assert page._swap_btn.isEnabled()
    assert page._input.isEnabled()
    assert page.result_text() == ""
    assert page._result_edit.toPlainText() == ""
    assert page._direction_label.isHidden()
    assert not page._copy_btn.isEnabled()
    assert not page._speak_btn.isEnabled()
    assert page._status_row.isHidden()
    assert not page.is_translating()
    assert page.speech_state() == "idle"

    assert set(page._model_rows) == {("en", "ja"), ("ja", "en")}
    for row in page._model_rows.values():
        assert row._status_pill.text() == "Not installed"
        assert row._action_btn.text() == "Install"
        assert row._action_btn.isEnabled()
        assert row._progress.isHidden()
        assert row._stage_label.text().startswith("One-time download")
    assert page._model_unavailable.isHidden()
    assert page._model_notice.isHidden()


def test_translation_missing_service_fallback(make_stack):
    stack = make_stack(with_translation=False)
    win = stack.window
    page = show_translation(stack)
    assert stack.bridge.has_translation() is False
    assert not page._available
    assert not page._model_unavailable.isHidden()
    assert "not available" in page._model_unavailable.text()
    assert page._models_rows_container.isHidden()

    page._input.setPlainText("Hello")
    stack.qt_app.processEvents()
    assert not page._translate_btn.isEnabled()
    page._input.submit_requested.emit()
    stack.qt_app.processEvents()
    assert not page._status_row.isHidden()
    assert "not available" in page._status_label.text()
    assert page._status_label.property("notice") == "error"

    # Leaving/entering and theme switching must stay safe without a service.
    win.show_page("chat", animate=False)
    stack.qt_app.processEvents()
    win.show_page("translation", animate=False)
    stack.qt_app.processEvents()
    win.top_bar().theme_button().click()
    stack.qt_app.processEvents()
    assert stack.theme.mode == "light"


def test_translation_unavailable_when_statuses_empty(make_stack):
    fake = FakeTranslation(statuses=())
    stack = make_stack(translation=fake)
    page = show_translation(stack)
    assert page._available is True
    assert not page._model_unavailable.isHidden()
    assert "model status could not be read" in page._model_unavailable.text()
    assert page._models_rows_container.isHidden()


# ------------------------------------------------------------- translate flow
def test_translate_flow_shows_loading_then_text_result_without_speech(make_stack):
    stack = make_stack()
    page = show_translation(stack)

    page._input.setPlainText("Hello")
    stack.qt_app.processEvents()
    assert page._char_count.text() == "5 / 2,000"
    assert page._translate_btn.isEnabled()

    page._translate_btn.click()
    stack.qt_app.processEvents()
    assert stack.translation.named("translate") == [
        ("translate", "Hello", "auto", "ja")
    ]
    assert page.is_translating()
    assert page._pending_request_id == "tr-1"
    assert not page._input.isEnabled()
    assert not page._translate_btn.isEnabled()
    assert not page._swap_btn.isEnabled()
    assert page._input.isEnabled() is False
    assert not page._status_row.isHidden()
    assert not page._status_progress.isHidden()
    assert page._status_progress.minimum() == 0
    assert page._status_progress.maximum() == 0
    assert page._status_label.text() == "Translating…"
    assert page._status_label.property("status") == "loading"

    stack.translation.emit(TranslationStarted("tr-1", "en", "ja"))
    stack.qt_app.processEvents()
    assert page.is_translating()

    stack.translation.emit(
        TranslationCompleted("tr-1", "Hello", "こんにちは", "en", "ja", 0.12)
    )
    stack.qt_app.processEvents()
    assert not page.is_translating()
    assert page.result_text() == "こんにちは"
    assert page._result_edit.toPlainText() == "こんにちは"
    assert not page._direction_label.isHidden()
    assert page._direction_label.text() == "English → 日本語"
    assert page._status_row.isHidden()
    assert page._input.isEnabled()
    assert page._translate_btn.isEnabled()
    assert page._copy_btn.isEnabled()
    assert page._speak_btn.isEnabled()
    assert page.speech_state() == "idle"
    # Text-first: result is shown, never spoken automatically.
    assert stack.translation.named("speak_translation") == []

    # Stale events for other request ids are ignored.
    stack.translation.emit(
        TranslationCompleted("tr-999", "Other", "違う", "en", "ja", 0.1)
    )
    stack.translation.emit(TranslationFailed("tr-999", "Stale error", "failed"))
    stack.qt_app.processEvents()
    assert page.result_text() == "こんにちは"
    assert page._status_row.isHidden()


def test_translate_failure_shows_error_and_unlocks(make_stack):
    stack = make_stack()
    page = show_translation(stack)
    page._input.setPlainText("Hello")
    page._translate_btn.click()
    stack.qt_app.processEvents()
    request_id = page._pending_request_id

    message = (
        "The English → 日本語 (Japanese) offline translation model is not installed. "
        "Install it once in Offline models below; after that this direction works without internet."
    )
    stack.translation.emit(TranslationFailed(request_id, message, "missing_model"))
    stack.qt_app.processEvents()
    assert not page.is_translating()
    assert page.result_text() == ""
    assert page._result_edit.toPlainText() == ""
    assert page._direction_label.isHidden()
    assert not page._status_row.isHidden()
    assert page._status_progress.isHidden()
    assert page._status_label.text() == message
    assert page._status_label.property("notice") == "error"
    assert not page._copy_btn.isEnabled()
    assert not page._speak_btn.isEnabled()
    assert page._input.isEnabled()
    assert page._translate_btn.isEnabled()


def test_new_translation_clears_previous_result_and_clear_discards(make_stack):
    stack = make_stack()
    page = show_translation(stack)
    complete_translation(stack, page)
    assert page.result_text() == "こんにちは"
    assert page._speak_btn.isEnabled()

    page._input.setPlainText("Bye")
    stack.qt_app.processEvents()
    page._translate_btn.click()
    stack.qt_app.processEvents()
    assert page.is_translating()
    assert page.result_text() == ""
    assert page._direction_label.isHidden()
    assert not page._copy_btn.isEnabled()
    assert not page._speak_btn.isEnabled()
    assert page._status_label.text() == "Translating…"
    first_request_id = page._pending_request_id

    # Clear while translating drops the pending request and discards speech.
    page._clear_btn.click()
    stack.qt_app.processEvents()
    assert not page.is_translating()
    assert page._pending_request_id is None
    assert page._input.toPlainText() == ""
    assert page.result_text() == ""
    assert page._status_row.isHidden()
    assert page._input.isEnabled()
    assert not page._translate_btn.isEnabled()
    assert ("discard_speech",) in stack.translation.calls

    # A late completion for the cleared request must not appear.
    stack.translation.emit(
        TranslationCompleted(first_request_id, "Bye", "さようなら", "en", "ja", 0.1)
    )
    stack.qt_app.processEvents()
    assert page.result_text() == ""
    assert page._status_row.isHidden()


def test_ctrl_enter_submits_and_character_limit_is_enforced(make_stack):
    stack = make_stack()
    page = show_translation(stack)
    page._input.setPlainText("Hello")
    stack.qt_app.processEvents()

    event = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_Return,
        Qt.KeyboardModifier.ControlModifier,
    )
    page._input.keyPressEvent(event)
    stack.qt_app.processEvents()
    assert len(stack.translation.named("translate")) == 1
    assert page.is_translating()

    page._clear_btn.click()
    stack.qt_app.processEvents()
    page._input.setPlainText("a" * 2001)
    stack.qt_app.processEvents()
    assert page._char_count.text() == "2,001 / 2,000"
    assert page._char_count.property("over") == "true"
    assert not page._translate_btn.isEnabled()

    page._input.submit_requested.emit()
    stack.qt_app.processEvents()
    assert len(stack.translation.named("translate")) == 1
    assert not page._status_row.isHidden()
    assert "limit is 2,000 characters" in page._status_label.text()
    assert page._status_label.property("notice") == "error"


def test_swap_languages_and_move_result_to_input(make_stack):
    stack = make_stack()
    page = show_translation(stack)
    complete_translation(stack, page)
    assert page.result_text() == "こんにちは"

    page._swap_btn.click()
    stack.qt_app.processEvents()
    assert page._source_combo.currentData() == "ja"
    assert page._target_combo.currentData() == "en"
    assert page._input.toPlainText() == "こんにちは"
    assert page.result_text() == ""
    assert page._direction_label.isHidden()
    assert not page._speak_btn.isEnabled()
    assert not page._copy_btn.isEnabled()
    assert ("discard_speech",) in stack.translation.calls
    assert len(stack.translation.named("translate")) == 1

    # Swapping again without a result only swaps the selectors.
    page._swap_btn.click()
    stack.qt_app.processEvents()
    assert page._source_combo.currentData() == "en"
    assert page._target_combo.currentData() == "ja"
    assert page._input.toPlainText() == "こんにちは"

    # Auto-detect swaps to the explicit source that produces a valid pair.
    page._source_combo.setCurrentIndex(page._source_combo.findData("auto"))
    page._target_combo.setCurrentIndex(page._target_combo.findData("en"))
    page._swap_btn.click()
    stack.qt_app.processEvents()
    assert page._source_combo.currentData() == "en"
    assert page._target_combo.currentData() == "ja"

    # Swap is disabled while a request is in flight.
    page._input.setPlainText("Hello")
    page._translate_btn.click()
    stack.qt_app.processEvents()
    assert not page._swap_btn.isEnabled()


def test_copy_feedback_and_theme_switch_updates_icons(make_stack):
    stack = make_stack()
    page = show_translation(stack)
    complete_translation(stack, page)
    assert page._swap_btn.property("_icon_name") == "arrow-left-right"
    assert page._translate_btn.property("_icon_name") == "languages"
    assert page._speak_btn.property("_icon_name") == "volume-2"
    assert page._copy_btn.property("_icon_name") == "copy"
    assert page._model_rows[("en", "ja")]._action_btn.property("_icon_name") == "download"

    page._copy_btn.click()
    stack.qt_app.processEvents()
    assert QApplication.clipboard().text() == "こんにちは"
    assert page._copy_btn.text() == "Copied"
    assert page._copy_btn.property("_icon_name") == "check"

    # Theme re-polish on slow/offscreen machines can take longer than the
    # 1.2 s copied-feedback reset; stop the timer so this test checks icon
    # refresh during copy feedback, not machine speed.
    page._copy_timer.stop()
    stack.window.top_bar().theme_button().click()
    stack.qt_app.processEvents()
    assert stack.theme.mode == "light"
    assert page._copy_btn.text() == "Copied"
    assert page._copy_btn.property("_icon_name") == "check"
    assert page._swap_btn.property("_icon_name") == "arrow-left-right"
    assert page._speak_btn.property("_icon_name") == "volume-2"
    assert page._model_rows[("ja", "en")]._action_btn.property("_icon_name") == "download"

    page._reset_copy_feedback()
    assert page._copy_btn.text() == "Copy"
    assert page._copy_btn.property("_icon_name") == "copy"
    stack.window.top_bar().theme_button().click()
    stack.qt_app.processEvents()
    assert stack.theme.mode == "dark"
    assert page._copy_btn.property("_icon_name") == "copy"


def test_speak_button_is_click_only_with_loading_and_error_states(make_stack):
    stack = make_stack()
    page = show_translation(stack)
    complete_translation(stack, page)
    assert stack.translation.named("speak_translation") == []

    page._speak_btn.click()
    stack.qt_app.processEvents()
    assert stack.translation.named("speak_translation") == [
        ("speak_translation", "こんにちは", "ja")
    ]
    assert page.speech_state() == "generating"
    assert not page._status_row.isHidden()
    assert page._status_label.text() == "Generating speech…"
    assert not page._status_progress.isHidden()
    assert not page._speak_btn.isEnabled()
    assert page._copy_btn.isEnabled()

    stack.translation.emit(SpeechStateChanged("speaking", ""))
    stack.qt_app.processEvents()
    assert page.speech_state() == "speaking"
    assert page._status_label.text() == "Playing audio…"
    assert not page._speak_btn.isEnabled()

    stack.translation.emit(SpeechStateChanged("idle", ""))
    stack.qt_app.processEvents()
    assert page.speech_state() == "idle"
    assert page._status_row.isHidden()
    assert page._speak_btn.isEnabled()

    # Clicking again replays the speech.
    page._speak_btn.click()
    stack.qt_app.processEvents()
    assert len(stack.translation.named("speak_translation")) == 2

    stack.translation.emit(SpeechStateChanged("error", "Could not play audio."))
    stack.qt_app.processEvents()
    assert page.speech_state() == "error"
    assert not page._status_row.isHidden()
    assert page._status_progress.isHidden()
    assert page._status_label.text() == "Could not play audio."
    assert page._status_label.property("notice") == "error"
    assert page._speak_btn.isEnabled()


def test_speak_uses_result_language_for_english_target(make_stack):
    stack = make_stack()
    page = show_translation(stack)
    page._source_combo.setCurrentIndex(page._source_combo.findData("ja"))
    page._target_combo.setCurrentIndex(page._target_combo.findData("en"))
    complete_translation(
        stack,
        page,
        source_text="こんにちは",
        translated="Hello",
        from_code="ja",
        to_code="en",
    )
    assert page._direction_label.text() == "日本語 → English"
    page._speak_btn.click()
    stack.qt_app.processEvents()
    assert stack.translation.named("speak_translation") == [
        ("speak_translation", "Hello", "en")
    ]


def test_speech_events_during_translation_do_not_replace_loading_status(make_stack):
    stack = make_stack()
    page = show_translation(stack)
    page._input.setPlainText("Hello")
    page._translate_btn.click()
    stack.qt_app.processEvents()
    request_id = page._pending_request_id
    assert page._status_label.text() == "Translating…"

    stack.translation.emit(SpeechStateChanged("idle", ""))
    stack.translation.emit(SpeechStateChanged("error", "Old speech error"))
    stack.qt_app.processEvents()
    assert page._status_label.text() == "Translating…"
    assert page._status_label.property("status") == "loading"
    assert not page._status_progress.isHidden()

    stack.translation.emit(
        TranslationCompleted(request_id, "Hello", "こんにちは", "en", "ja", 0.1)
    )
    stack.qt_app.processEvents()
    assert page._status_row.isHidden()
    assert page.result_text() == "こんにちは"


def test_leaving_translation_page_stops_speech_but_keeps_cache(make_stack):
    stack = make_stack()
    win = stack.window
    page = show_translation(stack)
    complete_translation(stack, page)
    page._speak_btn.click()
    stack.qt_app.processEvents()
    assert page.speech_state() == "generating"

    win.show_page("chat", animate=False)
    stack.qt_app.processEvents()
    assert ("stop_speech",) in stack.translation.calls
    assert stack.translation.named("discard_speech") == []

    stack.translation.emit(SpeechStateChanged("idle", ""))
    stack.qt_app.processEvents()
    assert page.speech_state() == "idle"

    refresh_count = len(stack.translation.named("refresh_models"))
    win.show_page("translation", animate=False)
    stack.qt_app.processEvents()
    assert len(stack.translation.named("refresh_models")) == refresh_count + 1


# ------------------------------------------------------------------ model ops
def test_model_install_progress_cancel_success_and_remove(make_stack, monkeypatch):
    stack = make_stack()
    page = show_translation(stack)
    en_ja = page._model_rows[("en", "ja")]
    ja_en = page._model_rows[("ja", "en")]

    # Start install -> progress states.
    en_ja._action_btn.click()
    stack.qt_app.processEvents()
    assert stack.translation.named("install_model") == [("install_model", "en", "ja", None)]
    assert en_ja._mode == "installing"
    assert en_ja._action_btn.text() == "Cancel"
    assert not ja_en._action_btn.isEnabled()
    assert not en_ja._progress.isHidden()
    assert en_ja._progress.minimum() == 0 and en_ja._progress.maximum() == 0
    assert en_ja._stage_label.text() == "Starting download…"

    stack.translation.emit(
        ModelInstallProgress(InstallProgress("en", "ja", "connecting", 0, 120_000_000))
    )
    stack.qt_app.processEvents()
    assert en_ja._stage_label.text() == "Connecting to model server…"
    assert en_ja._progress.maximum() == 0

    stack.translation.emit(
        ModelInstallProgress(
            InstallProgress("en", "ja", "downloading", 60_000_000, 120_000_000)
        )
    )
    stack.qt_app.processEvents()
    assert en_ja._progress.maximum() == 100
    assert en_ja._progress.value() == 50
    assert "Downloading 50%" in en_ja._stage_label.text()
    assert "/" in en_ja._stage_label.text()

    stack.translation.emit(
        ModelInstallProgress(
            InstallProgress("en", "ja", "downloading", 120_000_000, 120_000_000)
        )
    )
    stack.translation.emit(
        ModelInstallProgress(
            InstallProgress("en", "ja", "verifying", 120_000_000, 120_000_000)
        )
    )
    stack.qt_app.processEvents()
    assert en_ja._stage_label.text() == "Verifying model archive…"
    assert en_ja._progress.value() == 100

    stack.translation.emit(
        ModelInstallProgress(
            InstallProgress("en", "ja", "installing", 120_000_000, 120_000_000)
        )
    )
    stack.qt_app.processEvents()
    assert en_ja._stage_label.text() == "Installing model files…"

    # Status refreshes during an active install must not reset the active row.
    stack.translation.emit(ModelStatusChanged(missing_statuses()))
    stack.qt_app.processEvents()
    assert en_ja._mode == "installing"
    assert en_ja._action_btn.text() == "Cancel"
    assert not ja_en._action_btn.isEnabled()

    # Cancel.
    en_ja._action_btn.click()
    stack.qt_app.processEvents()
    assert stack.translation.named("cancel_install") == [("cancel_install", "en", "ja")]
    assert en_ja._status_pill.text() == "Cancelling"
    assert en_ja._stage_label.text() == "Cancelling download…"
    assert not en_ja._action_btn.isEnabled()
    stack.translation.emit(
        ModelInstallProgress(
            InstallProgress("en", "ja", "downloading", 70_000_000, 120_000_000)
        )
    )
    stack.qt_app.processEvents()
    assert en_ja._stage_label.text() == "Cancelling download…"

    stack.translation.emit(
        ModelOperationFinished(
            "install",
            "en",
            "ja",
            False,
            "Model installation was cancelled.",
            True,
            missing_statuses(),
        )
    )
    stack.qt_app.processEvents()
    assert en_ja._mode == "idle"
    assert en_ja._status_pill.text() == "Not installed"
    assert en_ja._action_btn.text() == "Install"
    assert en_ja._action_btn.isEnabled()
    assert ja_en._action_btn.isEnabled()
    assert en_ja._progress.isHidden()
    assert not page._model_notice.isHidden()
    assert "cancelled" in page._model_notice.text().lower()
    assert page._model_notice.property("notice") == "warning"

    # Successful install.
    en_ja._action_btn.click()
    stack.qt_app.processEvents()
    installed = statuses_with(("en", "ja"))
    stack.translation.emit(
        ModelOperationFinished(
            "install",
            "en",
            "ja",
            True,
            "The English → 日本語 (Japanese) offline model installed. It works without internet now.",
            False,
            installed,
        )
    )
    stack.qt_app.processEvents()
    assert en_ja._status_pill.text() == "Installed"
    assert en_ja._status_pill.tone() == "success"
    assert "version 1.1" in en_ja._stage_label.text()
    assert en_ja._action_btn.text() == "Remove"
    assert en_ja._action_btn.property("_icon_name") == "trash"
    assert page._model_notice.property("notice") == "success"
    assert "installed" in page._model_notice.text()
    assert ja_en._action_btn.text() == "Install"
    assert ja_en._action_btn.isEnabled()

    # Remove asks for confirmation first.
    monkeypatch.setattr(ConfirmDialog, "ask", staticmethod(lambda *a, **k: False))
    en_ja._action_btn.click()
    stack.qt_app.processEvents()
    assert stack.translation.named("remove_model") == []
    assert en_ja._action_btn.text() == "Remove"

    monkeypatch.setattr(ConfirmDialog, "ask", staticmethod(lambda *a, **k: True))
    en_ja._action_btn.click()
    stack.qt_app.processEvents()
    assert stack.translation.named("remove_model") == [("remove_model", "en", "ja")]
    assert en_ja._mode == "removing"
    assert en_ja._status_pill.text() == "Removing"
    assert not en_ja._action_btn.isEnabled()
    assert not ja_en._action_btn.isEnabled()

    stack.translation.emit(
        ModelOperationFinished(
            "remove",
            "en",
            "ja",
            True,
            "English → 日本語 (Japanese) offline model removed.",
            False,
            missing_statuses(),
        )
    )
    stack.qt_app.processEvents()
    assert en_ja._mode == "idle"
    assert en_ja._status_pill.text() == "Not installed"
    assert en_ja._action_btn.text() == "Install"
    assert en_ja._action_btn.isEnabled()
    assert ja_en._action_btn.isEnabled()
    assert "removed" in page._model_notice.text()
    assert page._model_notice.property("notice") == "success"


def test_model_remove_failure_keeps_installed_state(make_stack, monkeypatch):
    stack = make_stack(statuses=statuses_with(("en", "ja")))
    page = show_translation(stack)
    en_ja = page._model_rows[("en", "ja")]
    assert en_ja._status_pill.text() == "Installed"
    assert en_ja._action_btn.text() == "Remove"

    monkeypatch.setattr(ConfirmDialog, "ask", staticmethod(lambda *a, **k: True))
    en_ja._action_btn.click()
    stack.qt_app.processEvents()
    stack.translation.emit(
        ModelOperationFinished(
            "remove",
            "en",
            "ja",
            False,
            "Could not remove the offline model because its files are in use.",
            False,
            statuses_with(("en", "ja")),
        )
    )
    stack.qt_app.processEvents()
    assert en_ja._status_pill.text() == "Installed"
    assert en_ja._action_btn.text() == "Remove"
    assert en_ja._action_btn.isEnabled()
    assert not page._model_notice.isHidden()
    assert page._model_notice.property("notice") == "error"
    assert "in use" in page._model_notice.text()


# ------------------------------------------------------------ catalog laziness
def test_catalog_rows_build_lazily_and_page_reentry_is_cheap(make_stack):
    packages = tuple(
        CatalogPackage(
            from_code=f"x{i:02d}",
            to_code="en",
            from_name=f"Language {i:02d}",
            to_name="English",
            version="1.0",
            url=f"https://example.test/{i:02d}_en.argosmodel",
        )
        for i in range(60)
    )
    snapshot = CatalogSnapshot(
        packages=packages,
        cached=True,
        fetched_at="2026-12-18T00:00:00+00:00",
        message="Showing the saved package list.",
    )
    fake = FakeTranslation()
    fake.catalog_snapshot = lambda: snapshot
    stack = make_stack(translation=fake)
    page = show_translation(stack)
    stack.qt_app.processEvents()

    # Opening the page must not build catalog widgets from the cached index.
    assert page._catalog_rows_container.isHidden()
    assert page._catalog_rows == {}
    assert page._catalog_toggle_btn.text() == "Browse models"

    # Explicit browsing builds only one small page and offers "Show more".
    page._catalog_toggle_btn.click()
    stack.qt_app.processEvents()
    assert not page._catalog_rows_container.isHidden()
    assert 0 < len(page._catalog_rows) <= 25
    buttons = page._catalog_rows_container.findChildren(QPushButton)
    assert any("more" in button.text() for button in buttons)

    # Re-entering the page reuses the built rows instead of rebuilding them.
    built_key = page._catalog_built_key
    assert built_key is not None
    stack.window.show_page("chat", animate=False)
    stack.qt_app.processEvents()
    stack.window.show_page("translation", animate=False)
    stack.qt_app.processEvents()
    assert page._catalog_built_key == built_key

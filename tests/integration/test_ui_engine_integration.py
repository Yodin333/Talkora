"""End-to-end integration (with mocks): MainWindow -> EngineBridge -> Assistant.

Unlike ``tests/unit/test_ui_smoke.py`` (which injects a scripted FakeAssistant),
these tests run the **real** Assistant worker thread and the **real**
AudioManager, with fake microphone/playback/VAD/STT/TTS/provider so no hardware,
model or network is touched. They verify the full chain:

    Qt widget -> EngineBridge -> Assistant worker -> events -> queued Qt signals -> widgets
"""

from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from app.core.assistant import Assistant
from app.interface.bridge import EngineBridge
from app.interface.main_window import MainWindow, configure_application
from app.interface.themes.manager import ThemeManager
from app.translation.translation_manager import TranslationManager
from app.voice.audio_manager import AudioManager
from app.voice.errors import TTSError
from tests.unit.test_assistant import (
    SILENCE,
    VAD_CONFIG,
    FakeMic,
    FakePlayback,
    FakeProvider,
    FakeSTT,
    FakeTTS,
    FakeVad,
    wait_until,
)
from tests.unit.test_translation_manager import (
    FakeTranslatorBackend,
    make_installed_statuses,
)


@pytest.fixture(scope="session")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    configure_application(app)
    yield app


class Stack:
    def __init__(
        self,
        qt_app,
        tmp_path,
        replies=None,
        stt_texts=None,
        translate: bool = False,
        installed_pairs=(("en", "ja"), ("ja", "en")),
        wake=None,
        wake_enabled: bool = True,
    ) -> None:
        self.mic = FakeMic()
        self.playback = FakePlayback()
        self.audio = AudioManager(microphone_factory=lambda: self.mic, playback=self.playback)
        self.vad = FakeVad()
        self.stt = FakeSTT(stt_texts)
        self.tts = FakeTTS(tmp_path)
        self.provider = FakeProvider(replies=replies)
        self.wake = wake
        self.history: list[dict] = []
        self.assistant = Assistant(
            audio=self.audio,
            vad=self.vad,
            stt=self.stt,
            tts=self.tts,
            provider=self.provider,
            history_provider=lambda: [dict(item) for item in self.history],
            vad_config=VAD_CONFIG,
            error_display_s=0.15,
            interrupted_display_s=0.08,
            poll_interval_s=0.01,
            wake=wake,
            wake_enabled=wake_enabled,
            push_to_talk_timeout_s=0.5,
            wake_capture_timeout_s=0.5,
        )
        self.translator = None
        self.translation = None
        if translate:
            self.translator = FakeTranslatorBackend(
                statuses=make_installed_statuses(*installed_pairs)
            )
            self.translator.responses.update({"Hello": "こんにちは", "こんにちは": "Hello"})
            self.translation = TranslationManager(
                translator=self.translator,
                audio=self.audio,
                tts=self.tts,
                stop_other_speech=self.assistant.stop_speech_if_active,
                poll_interval_s=0.01,
            )
            self.assistant.attach_translation(self.translation)
        self.bridge = EngineBridge(self.assistant)
        self.theme = ThemeManager("dark", qt_app)
        self.theme.apply(qt_app)
        self.window = MainWindow(self.theme, bridge=self.bridge)
        self.window.chat_page().history_changed.connect(self._remember_history)
        self.window.show()
        qt_app.processEvents()

    def _remember_history(self, history: list) -> None:
        self.history = [dict(item) for item in history]

    def pump_until(self, predicate, timeout: float = 8.0) -> bool:
        if wait_until(lambda: (QApplication.processEvents(), predicate())[1], timeout):
            return True
        QApplication.processEvents()
        return bool(predicate())

    def push_utterance(self, speech_chunks: int = 5, silence_chunks: int = 8, amplitude: float = 0.6) -> None:
        from tests.unit.test_assistant import speech

        for _ in range(speech_chunks):
            self.mic.push(speech(amplitude))
        for _ in range(silence_chunks):
            self.mic.push(SILENCE)

    def close(self) -> None:
        self.window.close()
        self.window.deleteLater()
        # Flush deferred deletes so hidden windows never pile up and slow the
        # theme re-polish of later UI tests in the same pytest process.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.processEvents()


@pytest.fixture()
def make_stack(qt_app, tmp_path):
    created: list[Stack] = []

    def factory(**kwargs) -> Stack:
        stack = Stack(qt_app, tmp_path, **kwargs)
        created.append(stack)
        return stack

    yield factory
    for stack in created:
        stack.close()
    created.clear()


def test_text_turn_end_to_end_through_ui(make_stack):
    stack = make_stack(replies=["こんにちは！元気ですよ。"])
    chat = stack.window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    QApplication.processEvents()

    composer._input.setPlainText("こんにちは、調子はどうですか？")
    composer.send_button().click()
    QApplication.processEvents()

    # Provider received the pre-turn history (empty) + the new user message.
    assert stack.pump_until(lambda: len(stack.provider.calls) == 1)
    assert stack.provider.calls[0][1:] == [{"role": "user", "content": "こんにちは、調子はどうですか？"}]

    # The reply arrives through queued Qt signals and finalises the bubble.
    assert stack.pump_until(lambda: len(chat._entries) == 2 and not composer.is_busy())
    message, bubble = chat._entries[-1]
    assert message.role == "assistant"
    assert message.content == "こんにちは！元気ですよ。"
    assert bubble._text.text() == "こんにちは！元気ですよ。"
    assert not bubble.isHidden()
    assert stack.bridge.snapshot_history() == [
        {"role": "user", "content": "こんにちは、調子はどうですか？"},
        {"role": "assistant", "content": "こんにちは！元気ですよ。"},
    ]
    # Text turns never speak and never open the microphone.
    assert stack.tts.calls == []
    assert stack.mic.started == 0
    assert stack.window.voice_page().state == "idle"

    # Second turn: the conversation history is now sent to the provider.
    stack.provider.replies.append("元気です！")
    composer._input.setPlainText("本当に？")
    composer.send_button().click()
    assert stack.pump_until(lambda: len(chat._entries) == 4 and not composer.is_busy())
    assert stack.provider.calls[1][1:] == [
        {"role": "user", "content": "こんにちは、調子はどうですか？"},
        {"role": "assistant", "content": "こんにちは！元気ですよ。"},
        {"role": "user", "content": "本当に？"},
    ]


def test_text_plus_voice_turn_end_to_end_through_ui(make_stack):
    stack = make_stack(replies=["声に出して答えます。"])
    chat = stack.window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    QApplication.processEvents()

    # Turning the mode on pre-starts the speech worker without loading ASR models.
    composer.speak_button().click()
    QApplication.processEvents()
    assert stack.pump_until(lambda: stack.tts.started)
    assert stack.vad.loaded is False
    assert stack.stt.loaded is False
    assert stack.mic.started == 0

    composer._input.setPlainText("声で答えて")
    composer.send_button().click()
    QApplication.processEvents()

    assert stack.pump_until(
        lambda: stack.playback.playing
        and stack.window.voice_page().state == "speaking"
        and len(chat._entries) == 2
    ), stack.window.voice_page().state
    message, bubble = chat._entries[-1]
    assert message.content == "声に出して答えます。"
    assert bubble._text.text() == "声に出して答えます。"
    assert chat.history()[-1] == {"role": "assistant", "content": "声に出して答えます。"}
    assert stack.provider.calls[0][1:] == [{"role": "user", "content": "声で答えて"}]
    assert stack.tts.calls == [("声に出して答えます。", "jf_alpha", 1.0, "j")]
    assert stack.playback.played and stack.playback.played[0][1] == 24000

    # While the reply is being spoken the composer stays busy with Stop.
    assert composer.is_busy()
    assert composer.start_stop_button().isVisible()
    assert not composer.speak_button().isEnabled()
    wav = stack.tts.paths[0]
    assert wav.exists()

    # Natural end of playback returns the engine to idle and releases the composer.
    stack.playback.finish()
    assert stack.pump_until(lambda: not composer.is_busy())
    assert stack.window.voice_page().state == "idle"
    assert stack.pump_until(lambda: not wav.exists())
    assert stack.mic.started == 0
    assert stack.bridge.snapshot_history() == [
        {"role": "user", "content": "声で答えて"},
        {"role": "assistant", "content": "声に出して答えます。"},
    ]


def test_text_plus_voice_stop_end_to_end_through_ui(make_stack):
    stack = make_stack(replies=["止められる返事"])
    chat = stack.window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    QApplication.processEvents()
    composer.speak_button().click()
    QApplication.processEvents()

    composer._input.setPlainText("話して")
    composer.send_button().click()
    assert stack.pump_until(lambda: stack.playback.playing and composer.is_busy())
    wav = stack.tts.paths[0]

    composer.start_stop_button().click()
    QApplication.processEvents()
    assert stack.pump_until(lambda: stack.playback.stops >= 1 and not composer.is_busy())
    assert stack.pump_until(
        lambda: stack.window.voice_page().state == "idle" and not wav.exists()
    )
    assert stack.mic.started == 0
    assert len(chat._entries) == 2
    assert chat._entries[-1][0].content == "止められる返事"


def test_text_plus_voice_tts_error_end_to_end_through_ui(make_stack):
    stack = make_stack(replies=["返事は届く"])
    stack.tts.error = TTSError("Speech generation failed. Please try again.")
    chat = stack.window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    QApplication.processEvents()
    composer.speak_button().click()
    QApplication.processEvents()

    composer._input.setPlainText("音声で失敗")
    composer.send_button().click()
    assert stack.pump_until(lambda: len(chat._entries) == 2 and not composer.is_busy())
    assert stack.pump_until(lambda: stack.window.voice_page().state == "idle")
    message, bubble = chat._entries[-1]
    assert message.content == "返事は届く"
    assert bubble._text.text() == "返事は届く"
    assert chat.history()[-1] == {"role": "assistant", "content": "返事は届く"}
    assert stack.playback.played == []
    assert stack.mic.started == 0
    assert composer.send_button().isVisible()


def test_voice_turn_end_to_end_through_ui(make_stack):
    stack = make_stack(replies=["やあ、元気だよ。"], stt_texts=["こんにちは"])
    window = stack.window
    voice = window.voice_page()
    chat = window.chat_page()
    chat.new_conversation()
    QApplication.processEvents()

    # Opening Voice mode starts the session and the engine opens the microphone.
    window.show_page("voice", animate=False)
    assert stack.pump_until(lambda: voice.state == "listening" and stack.mic.active)

    stack.push_utterance()
    assert stack.pump_until(
        lambda: voice.state == "speaking" and stack.playback.playing and len(stack.stt.calls) == 1
    ), voice.state

    # Voice utterances and replies share the chat timeline; the provider got the
    # history snapshot taken *before* the UI added the new utterance.
    assert len(chat._entries) == 2
    assert chat._entries[0][0].role == "user"
    assert chat._entries[0][0].content == "こんにちは"
    assert chat._entries[1][0].content == "やあ、元気だよ。"
    assert chat._entries[1][1]._text.text() == "やあ、元気だよ。"
    assert stack.provider.calls[0][1:] == [
        {"role": "user", "content": "こんにちは"},
    ]
    assert stack.tts.calls == [("やあ、元気だよ。", "jf_alpha", 1.0, "j")]
    assert stack.playback.played and stack.playback.played[0][1] == 24000
    assert stack.bridge.snapshot_history() == [
        {"role": "user", "content": "こんにちは"},
        {"role": "assistant", "content": "やあ、元気だよ。"},
    ]

    # Natural playback end -> listening again; the temp WAV is deleted.
    stack.playback.finish()
    assert stack.pump_until(lambda: voice.state == "listening" and not stack.tts.paths[0].exists())

    # Leaving Voice mode no longer stops the session; it stays alive so in-progress
    # TTS is not cut off when switching pages.
    window.show_page("chat", animate=False)
    QApplication.processEvents()
    assert stack.mic.active
    assert chat._entries[1][0].content == "やあ、元気だよ。"


def test_wake_word_end_to_end_through_ui(make_stack):
    from tests.unit.test_assistant_wake import WAKE_PHRASE_CHUNK, FakeWake

    wake = FakeWake()
    stack = make_stack(
        replies=["はい、聞こえています。"],
        stt_texts=["こんにちは"],
        wake=wake,
    )
    window = stack.window
    voice = window.voice_page()

    window.show_page("voice", animate=False)
    assert stack.pump_until(lambda: voice.state == "awaiting_wake" and stack.mic.active)
    assert voice.is_wake_enabled()
    assert "Hey Jarvis" in voice._wake_chip.text()
    assert stack.pump_until(lambda: voice.mic_status_text() == "Microphone active")

    # Non-wake audio is only scored by the local engine: no STT/VAD capture.
    stack.mic.push(SILENCE)
    assert stack.pump_until(lambda: stack.wake.process_calls >= 1)
    assert voice.state == "awaiting_wake"
    assert stack.stt.calls == []

    # The wake phrase opens normal capture, and the turn returns to waiting.
    stack.mic.push(WAKE_PHRASE_CHUNK)
    assert stack.pump_until(lambda: voice.state == "listening")
    assert stack.pump_until(lambda: voice.last_detected_wake()[0] == "Hey Jarvis")
    stack.push_utterance()
    assert stack.pump_until(
        lambda: voice.state == "speaking" and stack.playback.playing
    )
    stack.playback.finish()
    assert stack.pump_until(lambda: voice.state == "awaiting_wake")
    assert voice.mic_status_text() == "Microphone active"
    assert len(stack.stt.calls) == 1

    # Turning wake off through the page closes the microphone.
    voice.wake_toggle().click()
    assert stack.pump_until(lambda: voice.state == "idle" and not stack.mic.active)
    assert "Wake word is off" in voice._description.text()

    # Push to talk is the fallback and opens the mic for one manual capture.
    voice.push_to_talk_button().click()
    assert stack.pump_until(lambda: voice.state == "listening" and stack.mic.active)
    assert "Push-to-talk" in voice._description.text()


def test_continuous_listen_end_to_end_through_ui(make_stack):
    from tests.unit.test_assistant_wake import WAKE_PHRASE_CHUNK, FakeWake

    wake = FakeWake()
    stack = make_stack(
        replies=["返事一", "返事二", "返事三"],
        stt_texts=["一回目", "二回目", "三回目"],
        wake=wake,
    )
    window = stack.window
    voice = window.voice_page()

    window.show_page("voice", animate=False)
    assert stack.pump_until(lambda: voice.state == "awaiting_wake" and stack.mic.active)
    assert not voice.is_continuous_listen()

    # Enable continuous listening from the Voice page toggle.
    voice._continuous_toggle.click()
    QApplication.processEvents()
    assert voice.is_continuous_listen()
    assert window.settings_page()._continuous_listen.isChecked()
    assert stack.pump_until(lambda: stack.assistant._continuous_listen)

    # Say wake word once -> complete two turns without repeating the wake phrase.
    stack.mic.push(WAKE_PHRASE_CHUNK)
    assert stack.pump_until(lambda: voice.state == "listening" and "Continuous listening" in voice._description.text())
    assert stack.pump_until(lambda: voice.last_detected_wake()[0] == "Hey Jarvis")
    wake_calls_after_trigger = stack.wake.process_calls

    stack.push_utterance()
    assert stack.pump_until(lambda: voice.state == "speaking" and stack.playback.playing and len(stack.stt.calls) == 1)
    stack.playback.finish()
    assert stack.pump_until(lambda: voice.state == "listening" and "Continuous listening" in voice._description.text())

    stack.push_utterance()
    assert stack.pump_until(lambda: voice.state == "speaking" and stack.playback.playing and len(stack.stt.calls) == 2)
    assert stack.wake.process_calls == wake_calls_after_trigger

    # Turn continuous listening OFF during the second turn -> returns to awaiting_wake.
    voice._continuous_toggle.click()
    QApplication.processEvents()
    assert not voice.is_continuous_listen()
    assert not window.settings_page()._continuous_listen.isChecked()
    assert stack.pump_until(lambda: not stack.assistant._continuous_listen)

    stack.playback.finish()
    assert stack.pump_until(lambda: voice.state == "awaiting_wake")
    assert stack.mic.active
    assert len(stack.stt.calls) == 2

    # Re-enable, wake once, then disable while idle waiting: the Voice page detail
    # must stop showing "Continuous listening" immediately, then return to wake wait.
    voice._continuous_toggle.click()
    QApplication.processEvents()
    assert stack.pump_until(lambda: stack.assistant._continuous_listen)
    stack.mic.push(WAKE_PHRASE_CHUNK)
    assert stack.pump_until(
        lambda: voice.state == "listening" and "Continuous listening" in voice._description.text()
    )
    voice._continuous_toggle.click()
    QApplication.processEvents()
    assert stack.pump_until(lambda: not stack.assistant._continuous_listen)
    assert stack.pump_until(
        lambda: voice.state == "listening" and "Continuous listening" not in voice._description.text()
    ), voice._description.text()
    assert stack.pump_until(lambda: voice.state == "awaiting_wake")
    assert len(stack.stt.calls) == 2


def test_voice_barge_in_and_stop_end_to_end_through_ui(make_stack):
    stack = make_stack(
        replies=["最初の返事", "二番目の返事"],
        stt_texts=["最初の発話", "割り込み発話"],
    )
    window = stack.window
    voice = window.voice_page()
    chat = window.chat_page()
    chat.new_conversation()
    QApplication.processEvents()
    window.show_page("voice", animate=False)
    assert stack.pump_until(lambda: voice.state == "listening" and stack.mic.active)

    stack.push_utterance()
    assert stack.pump_until(lambda: voice.state == "speaking" and stack.playback.playing)
    first_wav = stack.tts.paths[0]

    # User interrupts while the assistant is speaking.
    stack.push_utterance(amplitude=0.8)
    assert stack.pump_until(
        lambda: len(stack.playback.played) == 2 and stack.playback.playing and voice.state == "speaking"
    ), voice.state
    assert stack.playback.stops >= 1
    assert stack.pump_until(lambda: not first_wav.exists())
    # The interrupting utterance was captured completely (starts at amplitude 0.8).
    assert len(stack.stt.calls) == 2
    assert abs(float(stack.stt.calls[1][:512].max()) - 0.8) < 1e-3
    assert [m.content for m, _b in chat._entries] == [
        "最初の発話",
        "最初の返事",
        "割り込み発話",
        "二番目の返事",
    ]

    # "Stop speaking" on the Voice page cancels playback and returns to listening.
    voice._stop_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(lambda: voice.state == "listening" and not stack.playback.playing)
    assert stack.mic.active
    assert stack.pump_until(lambda: not stack.tts.paths[1].exists())


# ------------------------------------------------------------------ translation
def _open_translation(stack: Stack):
    stack.window.show_page("translation", animate=False)
    QApplication.processEvents()
    return stack.window.translation_page()


def _translate_hello(stack: Stack):
    page = _open_translation(stack)
    page._input.setPlainText("Hello")
    QApplication.processEvents()
    page._translate_btn.click()
    assert stack.pump_until(
        lambda: page.result_text() == "こんにちは" and not page.is_translating()
    )
    return page


def test_translation_end_to_end_is_text_first_without_groq(make_stack):
    stack = make_stack(replies=["unused"], translate=True)
    window = stack.window
    page = _open_translation(stack)

    page._input.setPlainText("Hello")
    QApplication.processEvents()
    assert page._char_count.text() == "5 / 2,000"
    page._translate_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: page.result_text() == "こんにちは" and not page.is_translating()
    )
    assert page._direction_label.text() == "English → 日本語"
    assert not page._direction_label.isHidden()
    assert page._result_edit.toPlainText() == "こんにちは"
    assert page._status_row.isHidden()
    assert page._speak_btn.isEnabled()
    assert stack.translator.translate_calls == [("Hello", "en", "ja")]
    # Translation is independent from Groq and never touches the microphone.
    assert stack.provider.calls == []
    assert stack.mic.started == 0
    # Text-first: the result never auto-speaks.
    assert stack.tts.calls == []
    assert stack.playback.played == []
    assert page.speech_state() == "idle"

    # Opposite direction via auto-detect.
    page._target_combo.setCurrentIndex(page._target_combo.findData("en"))
    page._input.setPlainText("こんにちは")
    QApplication.processEvents()
    page._translate_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: page.result_text() == "Hello" and not page.is_translating()
    )
    assert stack.translator.translate_calls[-1] == ("こんにちは", "ja", "en")
    assert page._direction_label.text() == "日本語 → English"
    assert stack.provider.calls == []
    assert stack.tts.calls == []
    assert stack.playback.played == []
    assert window.voice_page().state == "idle"


def test_translation_click_speech_shares_worker_and_replays(make_stack):
    stack = make_stack(translate=True)
    page = _translate_hello(stack)
    assert stack.tts.calls == []

    page._speak_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: stack.playback.playing and page.speech_state() == "speaking"
    )
    assert stack.tts.calls == [("こんにちは", "jf_alpha", 1.0, "j")]
    japanese_wav = stack.tts.paths[0]
    assert japanese_wav.exists()
    assert stack.playback.played[-1][1] == 24000

    # Natural end -> idle; the WAV stays cached for replay.
    stack.playback.finish()
    assert stack.pump_until(
        lambda: page.speech_state() == "idle" and not stack.playback.playing
    )
    assert japanese_wav.exists()
    assert len(stack.tts.calls) == 1

    # Clicking Speak again replays from cache without touching the worker.
    stops_before = stack.playback.stops
    page._speak_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: stack.playback.playing and page.speech_state() == "speaking"
    )
    assert len(stack.tts.calls) == 1
    assert len(stack.playback.played) == 2
    assert stack.playback.stops == stops_before

    # A new translation stops speech, clears the old cache and stays text-only.
    page._target_combo.setCurrentIndex(page._target_combo.findData("en"))
    page._input.setPlainText("こんにちは")
    QApplication.processEvents()
    page._translate_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: page.result_text() == "Hello" and not page.is_translating()
    )
    assert stack.pump_until(
        lambda: page.speech_state() == "idle" and not stack.playback.playing
    )
    assert stack.playback.stops >= stops_before + 1
    assert not japanese_wav.exists()
    assert len(stack.tts.calls) == 1
    assert len(stack.playback.played) == 2

    # English result uses the English voice profile on click.
    page._speak_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: len(stack.playback.played) == 3
        and stack.playback.playing
        and page.speech_state() == "speaking"
    )
    assert stack.tts.calls[-1] == ("Hello", "af_heart", 1.0, "a")
    assert len(stack.tts.calls) == 2
    assert stack.provider.calls == []


def test_translation_speech_preempts_assistant_spoken_reply(make_stack):
    stack = make_stack(replies=["声の返事"], translate=True)
    window = stack.window
    page = _translate_hello(stack)

    # Switch to chat and start a spoken text reply.
    window.show_page("chat", animate=False)
    QApplication.processEvents()
    chat = window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    QApplication.processEvents()
    composer.speak_button().click()
    QApplication.processEvents()
    assert stack.pump_until(lambda: stack.tts.started)
    composer._input.setPlainText("話して")
    composer.send_button().click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: stack.playback.playing
        and window.voice_page().state == "speaking"
        and composer.is_busy()
    )
    assistant_wav = stack.tts.paths[0]
    assert assistant_wav.exists()
    assert stack.tts.calls == [("声の返事", "jf_alpha", 1.0, "j")]
    assert len(stack.playback.played) == 1

    # Returning to the translation page does not stop the assistant reply;
    # clicking Speak must stop assistant audio before translation audio starts.
    window.show_page("translation", animate=False)
    QApplication.processEvents()
    page._speak_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: len(stack.playback.played) == 2
        and stack.playback.playing
        and page.speech_state() == "speaking"
        and not composer.is_busy()
    ), (window.voice_page().state, page.speech_state(), stack.playback.playing)
    assert stack.playback.stops >= 1
    assert stack.pump_until(lambda: not assistant_wav.exists())
    translation_wav = stack.tts.paths[1]
    assert translation_wav.exists()
    assert stack.tts.calls == [
        ("声の返事", "jf_alpha", 1.0, "j"),
        ("こんにちは", "jf_alpha", 1.0, "j"),
    ]
    assert stack.provider.calls and len(stack.provider.calls) == 1
    assert chat._entries[-1][0].content == "声の返事"
    assert stack.mic.started == 0


def test_assistant_spoken_reply_preempts_translation_speech(make_stack):
    stack = make_stack(replies=["声の返事"], translate=True)
    window = stack.window
    page = _translate_hello(stack)

    page._speak_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: stack.playback.playing and page.speech_state() == "speaking"
    )
    translation_wav = stack.tts.paths[0]
    assert translation_wav.exists()

    # Start a spoken chat reply while translation audio is playing.
    window.show_page("chat", animate=False)
    QApplication.processEvents()
    chat = window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    QApplication.processEvents()
    composer.speak_button().click()
    QApplication.processEvents()
    assert stack.pump_until(lambda: stack.tts.started)
    composer._input.setPlainText("話して")
    composer.send_button().click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: len(stack.playback.played) == 2
        and stack.playback.playing
        and window.voice_page().state == "speaking"
    ), (window.voice_page().state, page.speech_state(), stack.playback.playing)
    assert stack.playback.stops >= 1
    assert stack.pump_until(lambda: page.speech_state() == "idle")
    assert stack.tts.calls == [
        ("こんにちは", "jf_alpha", 1.0, "j"),
        ("声の返事", "jf_alpha", 1.0, "j"),
    ]
    # Stopping translation speech keeps its replay cache.
    assert translation_wav.exists()
    assistant_wav = stack.tts.paths[1]
    assert stack.playback.played[-1][1] == 24000

    # Natural end of the assistant reply deletes its temp WAV; the translation
    # cache stays and can be replayed without calling the speech worker.
    stack.playback.finish()
    assert stack.pump_until(lambda: not composer.is_busy())
    assert stack.pump_until(lambda: not assistant_wav.exists())
    assert translation_wav.exists()
    assert len(stack.provider.calls) == 1
    assert chat.history()[-1] == {"role": "assistant", "content": "声の返事"}

    window.show_page("translation", animate=False)
    QApplication.processEvents()
    page._speak_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: len(stack.playback.played) == 3
        and stack.playback.playing
        and page.speech_state() == "speaking"
    )
    assert len(stack.tts.calls) == 2


def test_leaving_translation_page_stops_speech_but_keeps_cache(make_stack):
    stack = make_stack(translate=True)
    window = stack.window
    page = _translate_hello(stack)
    page._speak_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: stack.playback.playing and page.speech_state() == "speaking"
    )
    wav = stack.tts.paths[0]
    assert wav.exists()

    # Leaving the page stops translation audio but keeps the replay cache.
    window.show_page("chat", animate=False)
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: page.speech_state() == "idle" and not stack.playback.playing
    )
    assert stack.playback.stops >= 1
    assert wav.exists()
    assert page.result_text() == "こんにちは"

    # Clear discards the cache and deletes the cached WAV.
    page._clear_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(lambda: not wav.exists())
    assert page.result_text() == ""
    assert page._input.toPlainText() == ""
    assert page._status_row.isHidden()
    assert not page._speak_btn.isEnabled()


def test_translation_missing_model_shows_safe_error_without_engine_call(make_stack):
    stack = make_stack(translate=True, installed_pairs=())
    page = _open_translation(stack)
    en_ja = page._model_rows[("en", "ja")]
    assert en_ja._status_pill.text() == "Not installed"

    page._input.setPlainText("Hello")
    QApplication.processEvents()
    page._translate_btn.click()
    QApplication.processEvents()
    assert stack.pump_until(
        lambda: not page.is_translating()
        and not page._status_row.isHidden()
        and "not installed" in page._status_label.text()
    )
    assert "English → 日本語" in page._status_label.text()
    assert "Offline models" in page._status_label.text()
    assert page._status_label.property("notice") == "error"
    assert page.result_text() == ""
    assert not page._speak_btn.isEnabled()
    assert page._input.isEnabled()
    assert page._translate_btn.isEnabled()
    assert stack.translator.translate_calls == []
    assert stack.tts.calls == []
    assert stack.playback.played == []
    assert stack.provider.calls == []
    assert en_ja._status_pill.text() == "Not installed"


def test_streamed_reply_updates_bubble_incrementally_and_forwards_timing(make_stack):
    from app.core.events import TimingEvent

    stack = make_stack()
    timings = []
    stack.bridge.timing.connect(timings.append)

    def stream(messages, *, cancel_event=None):
        yield "こんに"
        yield "ちは。"
        yield "元気？"

    stack.provider.stream_chat = stream
    chat = stack.window.chat_page()
    composer = chat.composer()
    chat.new_conversation()
    QApplication.processEvents()
    composer._input.setPlainText("ストリームで答えて")
    composer.send_button().click()
    QApplication.processEvents()

    # Chunks arrive as separate queued bridge signals; the bubble appends them
    # and ReplyFinished finalizes the exact text/history.
    assert stack.pump_until(
        lambda: len(chat._entries) == 2
        and not composer.is_busy()
        and chat._entries[-1][0].content == "こんにちは。元気？"
    )
    message, bubble = chat._entries[-1]
    assert message.role == "assistant"
    assert message.content == "こんにちは。元気？"
    assert bubble._text.text() == "こんにちは。元気？"
    assert stack.bridge.snapshot_history() == [
        {"role": "user", "content": "ストリームで答えて"},
        {"role": "assistant", "content": "こんにちは。元気？"},
    ]
    assert stack.tts.calls == []
    assert stack.mic.started == 0
    # Per-turn timing reaches the bridge as a queued Qt signal.
    assert stack.pump_until(lambda: len(timings) == 1)
    timing = timings[0]
    assert isinstance(timing, TimingEvent)
    assert timing.turn_id >= 1
    assert timing.first_token_s is not None
    assert timing.text_complete_s is not None
    assert timing.text_complete_s >= timing.first_token_s
    assert timing.first_audio_s is None
    assert timing.total_s is not None
    assert timing.cancelled is False


def test_personal_memory_added_in_ui_is_injected_into_chat_and_respects_toggle(qt_app, tmp_path):
    from app.core.settings import create_settings_store
    from app.storage import create_history_store, create_memory_store, create_test_database
    from tests.unit.test_assistant import FakeMic, FakePlayback, FakeProvider, FakeSTT, FakeTTS, FakeVad, VAD_CONFIG

    db = create_test_database(tmp_path)
    history_store = create_history_store(db)
    memory_store = create_memory_store(db)
    settings_store = create_settings_store(db)

    mic = FakeMic()
    playback = FakePlayback()
    audio = AudioManager(microphone_factory=lambda: mic, playback=playback)
    provider = FakeProvider(replies=["Your name is Hari.", "I don't know your name."])
    assistant = Assistant(
        audio=audio,
        vad=FakeVad(),
        stt=FakeSTT(),
        tts=FakeTTS(tmp_path),
        provider=provider,
        memory_provider=memory_store.get_all_memories_text,
        vad_config=VAD_CONFIG,
        error_display_s=0.15,
        interrupted_display_s=0.08,
        poll_interval_s=0.01,
    )
    assistant._history_store = history_store
    assistant._memory_store = memory_store
    assistant._settings_store = settings_store

    bridge = EngineBridge(assistant)
    theme = ThemeManager("dark", qt_app)
    theme.apply(qt_app)
    window = MainWindow(theme, bridge=bridge)
    window.show()
    qt_app.processEvents()

    try:
        window.store().add_memory("my name is hari")
        qt_app.processEvents()

        chat = window.chat_page()
        composer = chat.composer()
        composer._input.setPlainText("what is my name?")
        composer.send_button().click()
        qt_app.processEvents()

        assert wait_until(lambda: (QApplication.processEvents(), len(provider.calls) == 1 and not composer.is_busy())[1], 8.0)
        assert "my name is hari" in provider.calls[0][0]["content"]

        # Disabling personal memory stops injecting memories and syncs Settings.
        window.store().set_memory_enabled(False)
        qt_app.processEvents()
        assert not window.settings_page().memory_toggle().isChecked()
        assert settings_store.get("privacy.memory_enabled") is False

        composer._input.setPlainText("what is my name now?")
        composer.send_button().click()
        qt_app.processEvents()

        assert wait_until(lambda: (QApplication.processEvents(), len(provider.calls) == 2 and not composer.is_busy())[1], 8.0)
        assert "my name is hari" not in provider.calls[1][0]["content"]
    finally:
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.processEvents()
        db.close()


def test_app_opens_on_new_chat_when_previous_conversations_exist(qt_app, tmp_path):
    from app.core.settings import create_settings_store
    from app.storage import create_history_store, create_memory_store, create_test_database
    from tests.unit.test_assistant import FakeMic, FakePlayback, FakeProvider, FakeSTT, FakeTTS, FakeVad, VAD_CONFIG

    db = create_test_database(tmp_path)
    history_store = create_history_store(db)
    memory_store = create_memory_store(db)
    settings_store = create_settings_store(db)

    prev = history_store.create_conversation("Previous chat")
    history_store.add_message(prev.id, "user", "Old message")
    history_store.add_message(prev.id, "assistant", "Old reply")

    audio = AudioManager(microphone_factory=FakeMic, playback=FakePlayback())
    assistant = Assistant(
        audio=audio,
        vad=FakeVad(),
        stt=FakeSTT(),
        tts=FakeTTS(tmp_path),
        provider=FakeProvider(replies=["Fresh reply"]),
        vad_config=VAD_CONFIG,
        error_display_s=0.15,
        interrupted_display_s=0.08,
        poll_interval_s=0.01,
    )
    assistant._history_store = history_store
    assistant._memory_store = memory_store
    assistant._settings_store = settings_store

    bridge = EngineBridge(assistant)
    theme = ThemeManager("dark", qt_app)
    theme.apply(qt_app)
    window = MainWindow(theme, bridge=bridge)
    window.show()
    qt_app.processEvents()

    try:
        chat = window.chat_page()
        # App now restores the most recent conversation on startup (persistence feature).
        assert chat._conversation_id is not None
        assert len(chat._entries) > 0
        assert chat._empty_wrap.isHidden()
        assert len(bridge.snapshot_history()) > 0
        # Previous conversation is still available in History.
        assert len(window.store().conversations) == 1
        assert window.store().conversations[0].title == "Previous chat"
    finally:
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.processEvents()
        db.close()


def test_continuous_listen_persists_from_both_pages_and_restores_on_restart(qt_app, tmp_path):
    from app.core.settings import create_settings_store
    from app.storage import create_history_store, create_memory_store, create_test_database
    from tests.unit.test_assistant import FakeMic, FakePlayback, FakeProvider, FakeSTT, FakeTTS, FakeVad, VAD_CONFIG

    db = create_test_database(tmp_path)

    def build_window():
        history_store = create_history_store(db)
        memory_store = create_memory_store(db)
        settings_store = create_settings_store(db)

        set_calls: list[tuple[str, object]] = []
        orig_set = settings_store.set

        def spy_set(key, value):
            set_calls.append((key, value))
            return orig_set(key, value)

        settings_store.set = spy_set  # type: ignore[method-assign]

        audio = AudioManager(microphone_factory=FakeMic, playback=FakePlayback())
        assistant = Assistant(
            audio=audio,
            vad=FakeVad(),
            stt=FakeSTT(),
            tts=FakeTTS(tmp_path),
            provider=FakeProvider(replies=["ok"]),
            continuous_listen=settings_store.get("voice.continuous_listen"),
            vad_config=VAD_CONFIG,
            error_display_s=0.15,
            interrupted_display_s=0.08,
            poll_interval_s=0.01,
        )
        assistant._history_store = history_store
        assistant._memory_store = memory_store
        assistant._settings_store = settings_store

        cmd_calls: list[bool] = []
        orig_cmd = assistant.set_continuous_listen

        def spy_cmd(enabled):
            cmd_calls.append(bool(enabled))
            return orig_cmd(enabled)

        assistant.set_continuous_listen = spy_cmd  # type: ignore[method-assign]

        bridge = EngineBridge(assistant)
        theme = ThemeManager("dark", qt_app)
        theme.apply(qt_app)
        window = MainWindow(theme, bridge=bridge)
        window.show()
        qt_app.processEvents()
        return window, assistant, settings_store, set_calls, cmd_calls

    def teardown(window):
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.processEvents()

    try:
        # 1. Start fresh (default False), toggle ON from VoicePage -> persists once, syncs Settings, 1 command.
        win1, asst1, store1, writes1, cmds1 = build_window()
        voice1 = win1.voice_page()
        settings1 = win1.settings_page()
        voice_signals: list[bool] = []
        settings_signals: list[bool] = []
        voice1.continuous_listen_changed.connect(voice_signals.append)
        settings1.continuous_listen_changed.connect(settings_signals.append)

        assert not voice1.is_continuous_listen()
        assert not settings1._continuous_listen.isChecked()
        assert writes1 == []
        assert cmds1 == []

        voice1._continuous_toggle.click()
        qt_app.processEvents()
        assert voice1.is_continuous_listen()
        assert settings1._continuous_listen.isChecked()
        assert " · continuous" in voice1._wake_chip.text()
        assert "?" not in voice1._wake_chip.text()
        assert store1.get("voice.continuous_listen") is True
        assert writes1 == [("voice.continuous_listen", True)]
        assert cmds1 == [True]
        assert voice_signals == [True]
        assert settings_signals == []
        assert wait_until(lambda: asst1._continuous_listen is True)
        teardown(win1)

        # 2. Recreate SettingsStore + Assistant + MainWindow -> True is restored without writes.
        win2, asst2, store2, writes2, cmds2 = build_window()
        voice2 = win2.voice_page()
        settings2 = win2.settings_page()
        voice_signals2: list[bool] = []
        settings_signals2: list[bool] = []
        voice2.continuous_listen_changed.connect(voice_signals2.append)
        settings2.continuous_listen_changed.connect(settings_signals2.append)

        assert voice2.is_continuous_listen()
        assert voice2._continuous_toggle.isChecked()
        assert settings2._continuous_listen.isChecked()
        assert " · continuous" in voice2._wake_chip.text()
        assert asst2._continuous_listen is True
        assert writes2 == []
        assert cmds2 == []

        # Toggle OFF from SettingsPage -> persists once, syncs VoicePage, 1 command, no recursion.
        win2.show_page("settings", animate=False)
        settings2._section_buttons["voice"].click()
        qt_app.processEvents()
        settings2._continuous_listen.click()
        qt_app.processEvents()
        assert not settings2._continuous_listen.isChecked()
        assert not voice2.is_continuous_listen()
        assert "continuous" not in voice2._wake_chip.text()
        assert store2.get("voice.continuous_listen") is False
        assert writes2 == [("voice.continuous_listen", False)]
        assert cmds2 == [False]
        assert voice_signals2 == []
        assert settings_signals2 == [False]
        assert wait_until(lambda: asst2._continuous_listen is False)
        teardown(win2)

        # 3. Recreate again -> False is restored cleanly on both pages and Assistant.
        win3, asst3, _store3, writes3, cmds3 = build_window()
        assert not win3.voice_page().is_continuous_listen()
        assert not win3.settings_page()._continuous_listen.isChecked()
        assert asst3._continuous_listen is False
        assert writes3 == []
        assert cmds3 == []
        teardown(win3)
    finally:
        db.close()

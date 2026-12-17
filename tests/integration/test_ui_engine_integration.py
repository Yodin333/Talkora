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


@pytest.fixture(scope="session")
def qt_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    configure_application(app)
    yield app


class Stack:
    def __init__(self, qt_app, tmp_path, *, replies, stt_texts=None) -> None:
        self.mic = FakeMic()
        self.playback = FakePlayback()
        self.audio = AudioManager(microphone_factory=lambda: self.mic, playback=self.playback)
        self.vad = FakeVad()
        self.stt = FakeSTT(stt_texts)
        self.tts = FakeTTS(tmp_path)
        self.provider = FakeProvider(replies=replies)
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
        )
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

    # Leaving Voice mode stops the session and releases the microphone.
    window.show_page("chat", animate=False)
    assert stack.pump_until(lambda: voice.state == "idle" and not stack.mic.active)
    assert chat._entries[1][0].content == "やあ、元気だよ。"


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

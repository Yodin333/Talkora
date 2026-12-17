"""Unit tests for app.translation.translation_manager (PySide6-free)."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from app.translation.errors import (
    ModelOperationCancelled,
    ModelOperationError,
    TranslationFailedError,
)
from app.translation.language_detector import SUPPORTED_PAIRS
from app.translation.translation_manager import (
    MODEL_OP_INSTALL,
    MODEL_OP_REMOVE,
    SPEECH_ERROR,
    SPEECH_GENERATING,
    SPEECH_IDLE,
    SPEECH_PROFILES,
    SPEECH_SPEAKING,
    ModelInstallProgress,
    ModelOperationFinished,
    ModelStatusChanged,
    SpeechStateChanged,
    TranslationCompleted,
    TranslationFailed,
    TranslationManager,
    TranslationStarted,
)
from app.translation.translator import (
    MODEL_BROKEN,
    MODEL_INSTALLED,
    MODEL_MISSING,
    InstallProgress,
    ModelStatus,
)
from app.voice.errors import PlaybackError, TTSCancelled, TTSError
from app.voice.text_to_speech import TTSResult


# ----------------------------------------------------------------------- fakes
class FakeTranslatorBackend:
    def __init__(self, statuses: tuple[ModelStatus, ...] | None = None) -> None:
        self._lock = threading.Lock()
        self._status: dict[tuple[str, str], ModelStatus] = {
            pair: ModelStatus(pair[0], pair[1], MODEL_MISSING)
            for pair in SUPPORTED_PAIRS
        }
        for item in statuses or ():
            self._status[(item.from_code, item.to_code)] = item

        self.translate_calls: list[tuple[str, str, str]] = []
        self.install_calls: list[tuple[str, str]] = []
        self.remove_calls: list[tuple[str, str]] = []
        self.responses: dict[str, str] = {}
        self.translate_errors: dict[str, Exception] = {}
        self.gates: dict[str, tuple[threading.Event, threading.Event]] = {}

        self.install_gate: threading.Event | None = None
        self.install_started = threading.Event()
        self.install_error: Exception | None = None
        self.remove_error: Exception | None = None

    # ------------------------------------------------------------- status
    def statuses(self) -> tuple[ModelStatus, ...]:
        with self._lock:
            return tuple(self._status[pair] for pair in SUPPORTED_PAIRS)

    def status(self, from_code: str, to_code: str) -> ModelStatus:
        with self._lock:
            return self._status.get(
                (from_code, to_code),
                ModelStatus(from_code, to_code, MODEL_MISSING),
            )

    def set_status(self, from_code: str, to_code: str, status: str, **kwargs) -> None:
        with self._lock:
            self._status[(from_code, to_code)] = ModelStatus(
                from_code, to_code, status, **kwargs
            )

    # ---------------------------------------------------------- translation
    def translate(self, text: str, from_code: str, to_code: str) -> str:
        self.translate_calls.append((text, from_code, to_code))
        gate = self.gates.get(text)
        if gate is not None:
            started, release = gate
            started.set()
            if not release.wait(timeout=5.0):
                raise AssertionError("test gate timed out")
        error = self.translate_errors.get(text)
        if error is not None:
            raise error
        if text in self.responses:
            return self.responses[text]
        return f"[{from_code}->{to_code}] {text}"

    # -------------------------------------------------------- model ops
    def install_model(
        self, from_code: str, to_code: str, *, progress=None, cancel_event=None
    ) -> ModelStatus:
        self.install_calls.append((from_code, to_code))
        report = progress or (lambda _p: None)
        report(InstallProgress(from_code, to_code, "connecting", 0, 1000))
        if self.install_gate is not None:
            self.install_started.set()
            while not self.install_gate.wait(0.01):
                if cancel_event is not None and cancel_event.is_set():
                    raise ModelOperationCancelled("Model installation was cancelled.")
        if self.install_error is not None:
            raise self.install_error
        for downloaded in (0, 500, 1000):
            if cancel_event is not None and cancel_event.is_set():
                raise ModelOperationCancelled("Model installation was cancelled.")
            report(
                InstallProgress(
                    from_code, to_code, "downloading", downloaded, 1000
                )
            )
        status = ModelStatus(from_code, to_code, MODEL_INSTALLED, version="1.1")
        with self._lock:
            self._status[(from_code, to_code)] = status
        report(InstallProgress(from_code, to_code, "done", 1000, 1000))
        return status

    def remove_model(self, from_code: str, to_code: str) -> ModelStatus:
        self.remove_calls.append((from_code, to_code))
        if self.remove_error is not None:
            raise self.remove_error
        status = ModelStatus(from_code, to_code, MODEL_MISSING)
        with self._lock:
            self._status[(from_code, to_code)] = status
        return status


class FakeTranslationAudio:
    def __init__(self) -> None:
        self.played: list[Path] = []
        self.playing = False
        self.stops = 0
        self.closed = False
        self.play_error: Exception | None = None
        self.on_play = None

    def play_file(self, path) -> None:
        if self.on_play is not None:
            self.on_play(path)
        self.played.append(Path(path))
        if self.play_error is not None:
            raise self.play_error
        self.playing = True

    def is_playing(self) -> bool:
        return self.playing

    def stop_playback(self) -> None:
        self.stops += 1
        self.playing = False

    def close(self) -> None:
        self.closed = True
        self.playing = False


class FakeTranslationTTS:
    def __init__(self, tmp_path: Path) -> None:
        self.dir = tmp_path
        self.calls: list[tuple[str, str, float, str]] = []
        self.paths: list[Path] = []
        self.error: Exception | None = None
        self.gates: dict[str, threading.Event] = {}
        self.cancelled = 0
        self.shutdown_called = False

    def synthesize(
        self,
        text,
        *,
        voice="jf_alpha",
        speed=1.0,
        lang="j",
        cancel_event=None,
        timeout=180.0,
    ):
        index = len(self.calls) + 1
        self.calls.append((str(text), str(voice), float(speed), str(lang)))
        gate = self.gates.get(str(text))
        if gate is not None:
            while not gate.wait(0.01):
                if cancel_event is not None and cancel_event.is_set():
                    self.cancelled += 1
                    raise TTSCancelled("Speech was cancelled.")
        if cancel_event is not None and cancel_event.is_set():
            self.cancelled += 1
            raise TTSCancelled("Speech was cancelled.")
        if self.error is not None:
            raise self.error
        path = self.dir / f"translation_tts_{index}.wav"
        path.write_bytes(b"RIFF-fake-" + str(index).encode("ascii"))
        self.paths.append(path)
        return TTSResult(
            request_id=str(index),
            path=path,
            sample_rate=24000,
            duration_s=0.1,
            elapsed_s=0.01,
        )

    def shutdown(self, timeout: float = 3.0) -> None:
        self.shutdown_called = True


class Harness:
    def __init__(
        self,
        tmp_path: Path,
        *,
        statuses: tuple[ModelStatus, ...] | None = None,
        max_text_chars: int = 2000,
        stop_callback=None,
    ) -> None:
        self.events: list = []
        self._lock = threading.Lock()
        self.translator = FakeTranslatorBackend(statuses=statuses)
        self.audio = FakeTranslationAudio()
        self.tts = FakeTranslationTTS(tmp_path)
        self.stop_calls = 0
        self.stop_callback = stop_callback

        def on_stop() -> None:
            self.stop_calls += 1
            if self.stop_callback is not None:
                self.stop_callback()

        self.manager = TranslationManager(
            translator=self.translator,
            audio=self.audio,
            tts=self.tts,
            stop_other_speech=on_stop,
            poll_interval_s=0.005,
            max_text_chars=max_text_chars,
        )
        self.manager.add_listener(self._on_event)

    def _on_event(self, event) -> None:
        with self._lock:
            self.events.append(event)

    def snapshot(self) -> list:
        with self._lock:
            return list(self.events)

    def of(self, event_type) -> list:
        return [event for event in self.snapshot() if isinstance(event, event_type)]

    def wait_event(self, predicate, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate(self.snapshot()):
                return True
            time.sleep(0.005)
        return bool(predicate(self.snapshot()))

    def wait_last_speech(self, state: str, timeout: float = 5.0) -> bool:
        def matches(events) -> bool:
            speech = [event for event in events if isinstance(event, SpeechStateChanged)]
            return bool(speech) and speech[-1].state == state

        return self.wait_event(matches, timeout)

    def speech_states(self) -> list[str]:
        return [event.state for event in self.of(SpeechStateChanged)]

    def close(self) -> None:
        self.manager.shutdown()


def make_installed_statuses(*pairs: tuple[str, str]) -> tuple[ModelStatus, ...]:
    wanted = set(pairs)
    return tuple(
        ModelStatus(pair[0], pair[1], MODEL_INSTALLED if pair in wanted else MODEL_MISSING)
        for pair in SUPPORTED_PAIRS
    )


@pytest.fixture()
def make_harness(tmp_path):
    created: list[Harness] = []

    def factory(**kwargs) -> Harness:
        harness = Harness(tmp_path, **kwargs)
        created.append(harness)
        return harness

    yield factory
    for harness in created:
        harness.close()
    created.clear()


# ----------------------------------------------------------------- translation
def test_translate_auto_en_to_ja_is_text_first(make_harness):
    h = make_harness(statuses=make_installed_statuses(("en", "ja")))
    h.translator.responses["Hello"] = "こんにちは"
    request_id = h.manager.translate("Hello")
    assert request_id == "tr-1"

    assert h.wait_event(lambda es: any(isinstance(e, TranslationCompleted) for e in es))
    events = h.snapshot()
    kinds = [type(e).__name__ for e in events]
    assert kinds.index("TranslationStarted") < kinds.index("TranslationCompleted")
    started = h.of(TranslationStarted)[0]
    assert (started.request_id, started.from_code, started.to_code) == (
        "tr-1",
        "en",
        "ja",
    )
    completed = h.of(TranslationCompleted)[0]
    assert completed.request_id == "tr-1"
    assert completed.source_text == "Hello"
    assert completed.translated_text == "こんにちは"
    assert (completed.from_code, completed.to_code) == ("en", "ja")
    assert completed.elapsed_s >= 0.0
    assert h.translator.translate_calls == [("Hello", "en", "ja")]
    # Text-first: never synthesize or play audio for a translation result.
    assert h.tts.calls == []
    assert h.audio.played == []
    assert h.of(SpeechStateChanged) == []


def test_translate_auto_ja_to_en(make_harness):
    h = make_harness(statuses=make_installed_statuses(("ja", "en")))
    h.translator.responses["こんにちは"] = "Hello"
    h.manager.translate("こんにちは", "auto", "en")
    assert h.wait_event(lambda es: any(isinstance(e, TranslationCompleted) for e in es))
    completed = h.of(TranslationCompleted)[0]
    assert (completed.from_code, completed.to_code) == ("ja", "en")
    assert completed.translated_text == "Hello"
    assert h.translator.translate_calls == [("こんにちは", "ja", "en")]


def test_manual_source_overrides_detection(make_harness):
    h = make_harness(statuses=make_installed_statuses(("en", "ja")))
    h.manager.translate("こんにちは", "en", "ja")
    assert h.wait_event(lambda es: any(isinstance(e, TranslationCompleted) for e in es))
    completed = h.of(TranslationCompleted)[0]
    assert (completed.from_code, completed.to_code) == ("en", "ja")
    assert h.translator.translate_calls == [("こんにちは", "en", "ja")]


def test_auto_detect_ambiguous_kanji_fails_unsupported(make_harness):
    h = make_harness(statuses=make_installed_statuses(("ja", "en")))
    request_id = h.manager.translate("世界", "auto", "en")
    assert h.wait_event(lambda es: any(isinstance(e, TranslationFailed) for e in es))
    failed = h.of(TranslationFailed)[0]
    assert failed.request_id == request_id
    assert failed.code == "unsupported"
    assert "kanji" in failed.message.lower()
    assert h.of(TranslationStarted) == []
    assert h.translator.translate_calls == []


def test_auto_detect_nepali_fails_unsupported(make_harness):
    h = make_harness(statuses=make_installed_statuses(("en", "ja")))
    h.manager.translate("नमस्ते", "auto", "ja")
    assert h.wait_event(lambda es: any(isinstance(e, TranslationFailed) for e in es))
    failed = h.of(TranslationFailed)[0]
    assert failed.code == "unsupported"
    assert "Nepali" in failed.message


@pytest.mark.parametrize(
    ("text", "source", "target", "code", "fragment"),
    [
        ("   ", "auto", "ja", "empty", "Enter text"),
        ("a" * 11, "auto", "ja", "too_long", "limit is 10"),
        ("こんにちは", "ja", "ja", "same_language", "same"),
        ("こんにちは", "auto", "ja", "same_language", "same"),
        ("Hello", "auto", "fr", "unsupported", "English ↔ Japanese"),
        ("Hello", "fr", "ja", "unsupported", "English ↔ Japanese"),
    ],
)
def test_validation_failures(make_harness, text, source, target, code, fragment):
    h = make_harness(
        statuses=make_installed_statuses(("en", "ja"), ("ja", "en")),
        max_text_chars=10,
    )
    request_id = h.manager.translate(text, source, target)
    assert h.wait_event(lambda es: any(isinstance(e, TranslationFailed) for e in es))
    failed = h.of(TranslationFailed)[0]
    assert failed.request_id == request_id
    assert failed.code == code
    assert fragment in failed.message
    assert h.of(TranslationStarted) == []
    assert h.translator.translate_calls == []
    assert h.tts.calls == []


def test_missing_model_emits_status_change_then_failure(make_harness):
    h = make_harness()
    h.manager.translate("Hello", "auto", "ja")
    assert h.wait_event(lambda es: any(isinstance(e, TranslationFailed) for e in es))
    events = h.snapshot()
    kinds = [type(e).__name__ for e in events]
    assert kinds.index("ModelStatusChanged") < kinds.index("TranslationFailed")
    status_event = h.of(ModelStatusChanged)[0]
    assert {(s.from_code, s.to_code, s.status) for s in status_event.statuses} == {
        ("en", "ja", MODEL_MISSING),
        ("ja", "en", MODEL_MISSING),
    }
    failed = h.of(TranslationFailed)[0]
    assert failed.code == "missing_model"
    assert "not installed" in failed.message
    assert "Offline models" in failed.message
    assert h.translator.translate_calls == []


def test_broken_model_reports_broken_install_message(make_harness):
    h = make_harness()
    h.translator.set_status("en", "ja", MODEL_BROKEN)
    h.manager.translate("Hello", "auto", "ja")
    assert h.wait_event(lambda es: any(isinstance(e, TranslationFailed) for e in es))
    failed = h.of(TranslationFailed)[0]
    assert failed.code == "missing_model"
    assert "incomplete" in failed.message
    assert "install it again" in failed.message


def test_translation_errors_are_mapped_to_safe_failures(make_harness):
    h = make_harness(statuses=make_installed_statuses(("en", "ja")))
    h.translator.translate_errors["Known"] = TranslationFailedError(
        "Offline translation failed. Try again."
    )
    h.translator.translate_errors["Unknown"] = RuntimeError("secret internals")

    h.manager.translate("Known", "en", "ja")
    h.manager.translate("Unknown", "en", "ja")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, TranslationFailed)]) == 2
    )
    failures = h.of(TranslationFailed)
    assert failures[0].code == "failed"
    assert failures[0].message == "Offline translation failed. Try again."
    assert failures[1].code == "failed"
    assert failures[1].message == "Offline translation failed. Please try again."
    assert "secret" not in failures[1].message
    # Failed results never trigger speech.
    assert h.tts.calls == []
    assert h.audio.played == []


def test_stale_translation_result_is_ignored(make_harness):
    h = make_harness(statuses=make_installed_statuses(("en", "ja")))
    started = threading.Event()
    release = threading.Event()
    h.translator.gates["first"] = (started, release)
    h.translator.responses["first"] = "最初"
    h.translator.responses["second"] = "二番目"

    first_id = h.manager.translate("first", "en", "ja")
    assert started.wait(timeout=2.0)
    second_id = h.manager.translate("second", "en", "ja")
    assert h.wait_event(lambda es: any(isinstance(e, TranslationCompleted) for e in es))
    completed = h.of(TranslationCompleted)
    assert [c.request_id for c in completed] == [second_id]
    assert completed[0].translated_text == "二番目"

    release.set()
    time.sleep(0.08)
    completed = h.of(TranslationCompleted)
    assert [c.request_id for c in completed] == [second_id]
    assert first_id != second_id


# --------------------------------------------------------------------- speech
def test_speech_is_click_only_uses_profiles_and_replays_cache(make_harness):
    h = make_harness(statuses=make_installed_statuses(("en", "ja")))
    h.manager.speak_translation("こんにちは", "ja")
    assert h.wait_last_speech(SPEECH_SPEAKING)
    assert h.tts.calls == [("こんにちは", "jf_alpha", 1.0, "j")]
    assert len(h.audio.played) == 1
    wav = h.tts.paths[0]
    assert h.audio.played[0] == wav
    assert wav.exists()

    # Natural playback end -> idle; the WAV stays cached for replay.
    h.audio.playing = False
    assert h.wait_last_speech(SPEECH_IDLE)
    assert wav.exists()
    assert SPEECH_PROFILES["ja"] == {"voice": "jf_alpha", "lang": "j", "speed": 1.0}

    # Clicking speak again replays from cache without calling the speech worker.
    h.manager.speak_translation("こんにちは", "ja")
    assert h.wait_event(lambda es: len([e for e in es if isinstance(e, SpeechStateChanged) and e.state == SPEECH_SPEAKING]) == 2)
    assert len(h.audio.played) == 2
    assert h.tts.calls == [("こんにちは", "jf_alpha", 1.0, "j")]

    # English uses its own voice profile.
    h.audio.playing = False
    assert h.wait_last_speech(SPEECH_IDLE)
    h.manager.speak_translation("Hello", "en")
    assert h.wait_event(lambda es: len([e for e in es if isinstance(e, SpeechStateChanged) and e.state == SPEECH_SPEAKING]) == 3)
    assert h.tts.calls[-1] == ("Hello", "af_heart", 1.0, "a")
    assert SPEECH_PROFILES["en"] == {"voice": "af_heart", "lang": "a", "speed": 1.0}


def test_speak_rejects_empty_text_and_unsupported_language(make_harness):
    h = make_harness()
    h.manager.speak_translation("   ", "ja")
    h.manager.speak_translation("Hello", "fr")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, SpeechStateChanged)]) == 2
    )
    errors = [e for e in h.of(SpeechStateChanged) if e.state == SPEECH_ERROR]
    assert len(errors) == 2
    assert "no text" in errors[0].detail
    assert "cannot be spoken" in errors[1].detail
    assert h.tts.calls == []
    assert h.audio.played == []


def test_speak_new_text_stops_previous_playback_and_replaces_cache(make_harness):
    h = make_harness(statuses=make_installed_statuses(("en", "ja")))
    h.manager.speak_translation("最初", "ja")
    assert h.wait_last_speech(SPEECH_SPEAKING)
    first_wav = h.tts.paths[0]
    assert first_wav.exists()

    h.manager.speak_translation("次の文", "ja")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, SpeechStateChanged) and e.state == SPEECH_SPEAKING]) == 2
    )
    assert h.tts.calls == [
        ("最初", "jf_alpha", 1.0, "j"),
        ("次の文", "jf_alpha", 1.0, "j"),
    ]
    assert h.audio.stops >= 1
    assert len(h.audio.played) == 2
    assert not first_wav.exists()
    assert h.tts.paths[1].exists()

    # Same text while playing restarts playback from the cache (no overlap).
    h.manager.speak_translation("次の文", "ja")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, SpeechStateChanged) and e.state == SPEECH_SPEAKING]) == 3
    )
    assert len(h.tts.calls) == 2
    assert len(h.audio.played) == 3
    assert h.audio.played[-1] == h.tts.paths[1]
    assert h.audio.stops >= 2


def test_stop_during_generation_cancels_and_stays_idle(make_harness):
    h = make_harness()
    gate = threading.Event()
    h.tts.gates["遅い文"] = gate
    h.manager.speak_translation("遅い文", "ja")
    assert h.wait_last_speech(SPEECH_GENERATING)
    assert h.tts.calls == [("遅い文", "jf_alpha", 1.0, "j")]

    h.manager.stop_speech()
    assert h.wait_last_speech(SPEECH_IDLE)
    assert h.audio.played == []
    assert h.wait_event(lambda es: True)  # let events settle
    deadline = time.monotonic() + 2.0
    while h.tts.cancelled == 0 and time.monotonic() < deadline:
        time.sleep(0.005)
    assert h.tts.cancelled >= 1
    gate.set()

    # A later click works normally.
    h.tts.gates.clear()
    h.manager.speak_translation("遅い文", "ja")
    assert h.wait_last_speech(SPEECH_SPEAKING)
    assert len(h.audio.played) == 1
    assert len(h.tts.calls) == 2


def test_stop_while_speaking_keeps_cache_for_replay(make_harness):
    h = make_harness()
    h.manager.speak_translation("止める文", "ja")
    assert h.wait_last_speech(SPEECH_SPEAKING)
    wav = h.tts.paths[0]

    h.manager.stop_speech()
    assert h.wait_event(
        lambda es: not h.audio.playing
        and [e.state for e in es if isinstance(e, SpeechStateChanged)][-1:] == [SPEECH_IDLE]
    )
    assert h.audio.stops >= 1
    assert wav.exists()

    h.manager.speak_translation("止める文", "ja")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, SpeechStateChanged) and e.state == SPEECH_SPEAKING]) == 2
    )
    assert len(h.tts.calls) == 1
    assert len(h.audio.played) == 2


def test_discard_speech_stops_and_deletes_cache(make_harness):
    h = make_harness()
    h.manager.speak_translation("消す文", "ja")
    assert h.wait_last_speech(SPEECH_SPEAKING)
    wav = h.tts.paths[0]
    assert wav.exists()

    h.manager.discard_speech()
    assert h.wait_event(lambda es: not wav.exists())
    assert not h.audio.playing
    assert h.audio.stops >= 1

    h.manager.speak_translation("消す文", "ja")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, SpeechStateChanged) and e.state == SPEECH_SPEAKING]) == 2
    )
    assert len(h.tts.calls) == 2


def test_new_translation_stops_speech_and_clears_old_cache(make_harness):
    h = make_harness(statuses=make_installed_statuses(("en", "ja")))
    h.translator.responses["Hello"] = "こんにちは"
    h.translator.responses["Bye"] = "さようなら"

    h.manager.translate("Hello", "en", "ja")
    assert h.wait_event(lambda es: any(isinstance(e, TranslationCompleted) for e in es))
    h.manager.speak_translation("こんにちは", "ja")
    assert h.wait_last_speech(SPEECH_SPEAKING)
    wav = h.tts.paths[0]
    assert wav.exists()

    h.manager.translate("Bye", "en", "ja")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, TranslationCompleted)]) == 2
    )
    assert h.audio.stops >= 1
    assert not h.audio.playing
    assert h.wait_event(lambda es: not wav.exists())
    # The new result is text-only too: no automatic speech.
    assert len(h.tts.calls) == 1
    assert len(h.audio.played) == 1


def test_speech_tts_and_playback_errors(make_harness):
    h = make_harness()
    h.tts.error = TTSError("Speech generation failed. Please try again.")
    h.manager.speak_translation("失敗", "ja")
    assert h.wait_last_speech(SPEECH_ERROR)
    assert h.of(SpeechStateChanged)[-1].detail == "Speech generation failed. Please try again."
    assert h.audio.played == []

    h.tts.error = None
    h.audio.play_error = PlaybackError("Could not play audio.")
    h.manager.speak_translation("失敗", "ja")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, SpeechStateChanged) and e.state == SPEECH_ERROR]) == 2
    )
    assert "Could not play" in h.of(SpeechStateChanged)[-1].detail
    wav = h.tts.paths[-1]
    assert wav.exists()
    calls_before = len(h.tts.calls)

    # Replay from cache after a playback error works once the speaker recovers.
    h.audio.play_error = None
    h.manager.speak_translation("失敗", "ja")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, SpeechStateChanged) and e.state == SPEECH_SPEAKING]) == 1
    )
    assert len(h.tts.calls) == calls_before
    assert h.audio.playing is True


def test_preempt_callback_runs_before_playback_and_errors_are_tolerated(make_harness):
    order: list[str] = []
    h = make_harness(stop_callback=lambda: order.append("stop"))
    h.audio.on_play = lambda _path: order.append("play")

    h.manager.speak_translation("割り込み", "ja")
    assert h.wait_last_speech(SPEECH_SPEAKING)
    assert order[-2:] == ["stop", "play"]
    assert order.count("play") == 1
    assert all(item == "stop" for item in order[:-1])
    assert h.stop_calls == order.count("stop")

    # Replay also preempts other speech before playing.
    h.audio.playing = False
    assert h.wait_last_speech(SPEECH_IDLE)
    order.clear()
    h.manager.speak_translation("割り込み", "ja")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, SpeechStateChanged) and e.state == SPEECH_SPEAKING]) == 2
    )
    assert order == ["stop", "play"]
    assert len(h.tts.calls) == 1


def test_preempt_callback_failure_does_not_block_translation_speech(make_harness):
    def exploding_callback() -> None:
        raise RuntimeError("callback failed")

    h = make_harness(stop_callback=exploding_callback)
    h.manager.speak_translation("まだ話せる", "ja")
    assert h.wait_last_speech(SPEECH_SPEAKING)
    assert len(h.audio.played) == 1


def test_stop_arriving_during_preempt_after_synthesis_keeps_cache_and_stays_idle(make_harness):
    h = make_harness()

    def stop_on_second_preempt() -> None:
        if h.stop_calls == 2:
            h.manager.stop_speech()

    h.stop_callback = stop_on_second_preempt
    h.manager.speak_translation("競合", "ja")
    # Synthesis finishes, preempt is called a second time and asks to stop.
    assert h.wait_last_speech(SPEECH_IDLE)
    assert h.tts.calls == [("競合", "jf_alpha", 1.0, "j")]
    assert h.audio.played == []
    assert h.tts.paths[0].exists()

    # Wait for the queued stop command, then replay from the preserved cache.
    deadline = time.monotonic() + 2.0
    while h.manager._stop_pending.is_set() and time.monotonic() < deadline:
        time.sleep(0.005)
    assert not h.manager._stop_pending.is_set()
    h.stop_callback = None
    h.manager.speak_translation("競合", "ja")
    assert h.wait_last_speech(SPEECH_SPEAKING)
    assert len(h.tts.calls) == 1
    assert h.audio.played == [h.tts.paths[0]]


def test_stop_arriving_during_preempt_on_replay_keeps_cache_and_stays_idle(make_harness):
    h = make_harness()
    h.manager.speak_translation("再生", "ja")
    assert h.wait_last_speech(SPEECH_SPEAKING)
    h.audio.playing = False
    assert h.wait_last_speech(SPEECH_IDLE)
    wav = h.tts.paths[0]
    stops_before = h.audio.stops

    preempt_called = threading.Event()

    def stop_inside_preempt() -> None:
        h.manager.stop_speech()
        preempt_called.set()

    h.stop_callback = stop_inside_preempt
    h.manager.speak_translation("再生", "ja")
    assert preempt_called.wait(timeout=2.0)
    deadline = time.monotonic() + 2.0
    while h.manager._stop_pending.is_set() and time.monotonic() < deadline:
        time.sleep(0.005)
    assert not h.manager._stop_pending.is_set()
    assert len(h.audio.played) == 1
    assert wav.exists()
    assert h.audio.stops == stops_before

    h.stop_callback = None
    h.manager.speak_translation("再生", "ja")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, SpeechStateChanged) and e.state == SPEECH_SPEAKING]) == 2
    )
    assert len(h.tts.calls) == 1
    assert len(h.audio.played) == 2


# ---------------------------------------------------------------- model ops
def test_model_refresh_and_install_remove_lifecycle(make_harness):
    h = make_harness()
    h.manager.refresh_models()
    assert h.wait_event(lambda es: any(isinstance(e, ModelStatusChanged) for e in es))
    initial = h.of(ModelStatusChanged)[0]
    assert all(s.status == MODEL_MISSING for s in initial.statuses)
    assert len(initial.statuses) == 2

    h.manager.install_model("en", "ja")
    assert h.wait_event(
        lambda es: any(isinstance(e, ModelOperationFinished) for e in es)
    )
    events = h.snapshot()
    kinds = [type(e).__name__ for e in events]
    assert kinds.index("ModelStatusChanged") < kinds.index("ModelOperationFinished")
    progress = h.of(ModelInstallProgress)
    stages = [item.progress.stage for item in progress]
    assert stages[0] == "connecting"
    assert "downloading" in stages
    assert stages[-1] == "done"
    finished = h.of(ModelOperationFinished)[0]
    assert finished.action == MODEL_OP_INSTALL
    assert (finished.from_code, finished.to_code) == ("en", "ja")
    assert finished.ok is True
    assert finished.cancelled is False
    assert "installed" in finished.message
    assert {(s.from_code, s.to_code, s.status) for s in finished.statuses} == {
        ("en", "ja", MODEL_INSTALLED),
        ("ja", "en", MODEL_MISSING),
    }
    assert h.translator.install_calls == [("en", "ja")]

    # The installed direction now translates.
    h.translator.responses["Hello"] = "こんにちは"
    h.manager.translate("Hello", "en", "ja")
    assert h.wait_event(lambda es: any(isinstance(e, TranslationCompleted) for e in es))

    # Remove emits the finished event with updated statuses.
    h.manager.remove_model("en", "ja")
    assert h.wait_event(
        lambda es: any(isinstance(e, ModelOperationFinished) and e.action == MODEL_OP_REMOVE for e in es)
    )
    removed = [e for e in h.of(ModelOperationFinished) if e.action == MODEL_OP_REMOVE][0]
    assert removed.ok is True
    assert removed.message == "English → 日本語 (Japanese) offline model removed."
    assert all(s.status == MODEL_MISSING for s in removed.statuses)
    assert h.translator.remove_calls == [("en", "ja")]


def test_invalid_model_pairs_are_rejected_without_backend_call(make_harness):
    h = make_harness()
    h.manager.install_model("en", "en")
    h.manager.remove_model("ja", "ja")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, ModelOperationFinished)]) == 2
    )
    finished = h.of(ModelOperationFinished)
    assert [e.action for e in finished] == [MODEL_OP_INSTALL, MODEL_OP_REMOVE]
    assert all(not e.ok for e in finished)
    assert all("English ↔ Japanese" in e.message for e in finished)
    assert h.translator.install_calls == []
    assert h.translator.remove_calls == []


def test_busy_model_operation_and_cancel(make_harness):
    h = make_harness()
    h.translator.install_gate = threading.Event()
    h.manager.install_model("en", "ja")
    assert h.translator.install_started.wait(timeout=2.0)

    # A second operation while busy is rejected immediately.
    h.manager.install_model("ja", "en")
    assert h.wait_event(
        lambda es: any(isinstance(e, ModelOperationFinished) and not e.ok and not e.cancelled for e in es)
    )
    busy = [
        e for e in h.of(ModelOperationFinished) if not e.ok and not e.cancelled
    ][0]
    assert "already running" in busy.message
    assert (busy.from_code, busy.to_code) == ("ja", "en")
    assert h.translator.install_calls == [("en", "ja")]

    h.manager.cancel_install("en", "ja")
    assert h.wait_event(
        lambda es: any(isinstance(e, ModelOperationFinished) and e.cancelled for e in es)
    )
    cancelled = [e for e in h.of(ModelOperationFinished) if e.cancelled][0]
    assert cancelled.action == MODEL_OP_INSTALL
    assert (cancelled.from_code, cancelled.to_code) == ("en", "ja")
    assert cancelled.ok is False
    assert cancelled.cancelled is True
    assert "cancelled" in cancelled.message.lower()
    assert all(s.status == MODEL_MISSING for s in cancelled.statuses)

    # Another operation is possible after cancellation.
    h.translator.install_gate = None
    h.manager.install_model("en", "ja")
    assert h.wait_event(
        lambda es: any(isinstance(e, ModelOperationFinished) and e.ok for e in es)
    )


def test_model_operation_errors_are_reported(make_harness):
    h = make_harness()
    h.translator.install_error = ModelOperationError(
        "Could not download the offline translation model. Check your internet connection and try again."
    )
    h.manager.install_model("en", "ja")
    assert h.wait_event(
        lambda es: any(isinstance(e, ModelOperationFinished) for e in es)
    )
    failed = h.of(ModelOperationFinished)[0]
    assert failed.ok is False
    assert failed.cancelled is False
    assert "internet connection" in failed.message
    assert all(s.status == MODEL_MISSING for s in failed.statuses)

    h.translator.install_error = RuntimeError("secret stack trace")
    h.manager.install_model("ja", "en")
    assert h.wait_event(
        lambda es: len([e for e in es if isinstance(e, ModelOperationFinished)]) == 2
    )
    generic = h.of(ModelOperationFinished)[1]
    assert generic.ok is False
    assert "secret" not in generic.message
    assert "could not be installed" in generic.message

    h.translator.remove_error = ModelOperationError("Model files are in use.")
    h.manager.remove_model("en", "ja")
    assert h.wait_event(
        lambda es: any(isinstance(e, ModelOperationFinished) and e.action == MODEL_OP_REMOVE for e in es)
    )
    removed = [e for e in h.of(ModelOperationFinished) if e.action == MODEL_OP_REMOVE][0]
    assert removed.ok is False
    assert removed.message == "Model files are in use."


# -------------------------------------------------------------------- shutdown
def test_shutdown_only_owns_translation_resources(make_harness):
    h = make_harness()
    h.manager.speak_translation("共有", "ja")
    assert h.wait_last_speech(SPEECH_SPEAKING)
    wav = h.tts.paths[0]
    assert wav.exists()

    worker = h.manager._worker
    h.manager.shutdown(timeout=3.0)

    assert worker is not None and not worker.is_alive()
    assert not h.audio.playing
    assert not wav.exists()
    # Shared audio/TTS are owned by the application, not the translation manager.
    assert h.audio.closed is False
    assert h.tts.shutdown_called is False


def test_shutdown_cancels_active_model_install(make_harness):
    h = make_harness()
    h.translator.install_gate = threading.Event()
    h.manager.install_model("en", "ja")
    assert h.translator.install_started.wait(timeout=2.0)
    model_thread = h.manager._model_thread
    h.manager.shutdown(timeout=3.0)
    assert model_thread is not None and not model_thread.is_alive()
    assert h.audio.closed is False
    assert h.tts.shutdown_called is False

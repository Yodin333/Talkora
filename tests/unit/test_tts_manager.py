"""TTSManager protocol tests using a tiny fake worker subprocess (no Kokoro)."""

from __future__ import annotations

import sys
import threading
import time

import pytest

from app.voice.errors import TTSCancelled, TTSError
from app.voice.text_to_speech import TTSManager

FAKE_WORKER = r'''
import json
import os
import sys
import time

import numpy as np
import soundfile as sf

proto = sys.stdout
sys.stdout = sys.stderr
def send(obj):
    proto.buffer.write((json.dumps(obj) + "\n").encode("ascii"))
    proto.buffer.flush()

send({"type": "ready", "sample_rate": 24000})

for raw in sys.stdin.buffer:
    req = json.loads(raw.decode("utf-8"))
    rid = req.get("id")
    text = req.get("text", "")
    out = req.get("out")
    if text == "FAIL":
        send({"type": "error", "id": rid, "message": "synthetic failure"})
        continue
    if text == "CRASH":
        os._exit(3)
    if text == "SLOW":
        time.sleep(1.2)
    data = np.zeros(2400, dtype=np.float32)
    sf.write(out, data, 24000, format="WAV")
    send({"type": "done", "id": rid, "out": out, "sample_rate": 24000, "duration_s": 0.1})
'''


@pytest.fixture()
def worker_script(tmp_path):
    script = tmp_path / "fake_tts_worker.py"
    script.write_text(FAKE_WORKER, encoding="utf-8")
    return [sys.executable, str(script)]


@pytest.fixture()
def manager(tmp_path, worker_script):
    cache = tmp_path / "cache"
    mgr = TTSManager(cache, command=worker_script)
    yield mgr
    mgr.shutdown(timeout=3.0)


def _wait_for(predicate, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


def test_synthesize_returns_wav_and_metadata(manager, tmp_path):
    result = manager.synthesize("こんにちは", voice="jf_alpha", speed=1.0, lang="j")
    assert result.path.is_file()
    assert result.path.parent == tmp_path / "cache"
    assert result.sample_rate == 24000
    assert result.duration_s == pytest.approx(0.1)
    assert result.elapsed_s >= 0.0
    assert manager.is_alive()
    assert manager.is_ready()
    # Second request reuses the same worker process.
    second = manager.synthesize("second")
    assert second.path != result.path
    assert second.path.is_file()


def test_worker_error_is_reported_as_tts_error(manager):
    with pytest.raises(TTSError) as excinfo:
        manager.synthesize("FAIL")
    assert "synthetic failure" in str(excinfo.value)


def test_cancel_event_aborts_and_discards_late_file(manager, tmp_path):
    cancel = threading.Event()
    timer = threading.Timer(0.2, cancel.set)
    timer.start()
    try:
        with pytest.raises(TTSCancelled):
            manager.synthesize("SLOW", cancel_event=cancel, timeout=10.0)
    finally:
        timer.cancel()

    cache = tmp_path / "cache"
    # The worker still finishes SLOW later; its late reply must be discarded
    # and the WAV file removed.
    leftover = [p for p in cache.glob("*.wav")]

    def cleaned() -> bool:
        return not any(p.exists() for p in cache.glob("*.wav"))

    assert _wait_for(cleaned, timeout=4.0), f"leftover files: {list(cache.glob('*'))}"
    assert leftover is not None
    # The manager still works after a cancellation.
    ok = manager.synthesize("after cancel")
    assert ok.path.is_file()


def test_worker_crash_sets_error_and_next_request_restarts(manager):
    with pytest.raises(TTSError):
        manager.synthesize("CRASH")
    assert _wait_for(lambda: not manager.is_alive(), timeout=2.0)
    result = manager.synthesize("restart me")
    assert result.path.is_file()
    assert manager.is_alive()


def test_shutdown_stops_worker(manager):
    manager.synthesize("hello")
    assert manager.is_alive()
    manager.shutdown(timeout=3.0)
    assert not manager.is_alive()


def test_empty_text_is_rejected(manager):
    with pytest.raises(TTSError):
        manager.synthesize("   ")

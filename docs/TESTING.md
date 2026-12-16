# Testing Guide

## Running tests

```powershell
cd "C:\Users\user\Desktop\AI assistent"
.\venv\Scripts\python.exe -m pytest
```

Unit tests must run without a real API key, microphone, speaker or network.

## Strategy by layer

| Layer | How it is tested | Needs real hardware/network? |
|---|---|---|
| Config / paths / `.env` loading | Unit tests with `tmp_path` + `monkeypatch` (`tests/unit/test_config.py`) | No |
| Prompt building, sentence splitting, cancellation tokens | Pure unit tests (Stage 4) | No |
| AI provider | Unit tests with mocked Groq stream/errors (Stage 3–4) | No; separate live smoke test manual |
| Storage (history, memory) | Unit tests against temp SQLite DB (Stage 6) | No |
| VAD / STT | Unit tests with synthetic audio or saved WAV + mocked model; integration test on a real sample file (Stage 3) | Sample file only |
| TTS worker | Protocol unit tests with mock worker; integration generates short Japanese sentence (Stage 3–4) | Local model cache |
| Streaming + interruption | Deterministic tests with fake provider/worker timings; manual barge-in test on speakers & headphones (Stage 4) | Manual part yes |
| Wake word | False-activation clips + CPU measurement script (Stage 5) | Manual part yes |
| UI | Offscreen Qt smoke tests + manual visual review notes (Stage 2+) | No for offscreen |

## Stage 1 verification record (2026-12-17)

Manual smoke checks executed in the new `venv/` (scripts were temporary and are
not part of the repo). All passed:

1. **Imports** — PySide6 6.12.1, torch 2.15.0+cpu, numpy 2.4.6, soundfile 0.14.0,
   sounddevice 0.5.6, faster_whisper 1.2.1, silero_vad 6.3, groq 1.7.0,
   kokoro 0.9.4, misaki 0.9.4, spacy 3.8.18, transformers 5.25.0, dotenv, pytest 9.2.0.
2. **PySide6** — `QApplication` + `QMainWindow` created with `QT_QPA_PLATFORM=offscreen`;
   platform name `offscreen`, Qt 6.12.1.
3. **Silero VAD** — `load_silero_vad()` in ~0.2–0.5 s; forward on 512 zeros gave
   P(speech)=0.0108.
4. **Faster-Whisper** — `WhisperModel("base", device="cpu", compute_type="int8")`
   loaded ~1.3–2.0 s; transcribed `C:\Users\user\Desktop\kokoro-tts\audio\japanese_full.wav`
   in ~1.9–2.0 s, detected `ja` (0.99), recognized
   「こんにちは今日は元気ですか 今日は何をしていますか一緒に日本語を勉強しましょう」.
   (Required `$env:PYTHONIOENCODING='utf-8'` only to print Japanese in console.)
5. **Kokoro TTS** — `KPipeline(lang_code="j")` loaded ~11 s; synthesized
   「こんにちは。今日はいい天気ですね。」 with `jf_alpha`, speed 1.0:
   1 chunk, 3.08 s of 24 kHz float32 audio in 2.78 s, peak 0.387.
6. **Audio devices** — `sounddevice.query_devices()`: 32 devices; defaults
   `[1, 5]` (input, output). Actual streaming/playback not exercised.
7. **Unit tests** — `pytest`: 7 passed in `tests/unit/test_config.py`.
8. **Git** — repo initialized, `.gitignore` excludes `.env`, `venv/`, runtime data.

Not verified (by design, Stage 3+): live Groq API calls, real microphone capture,
speaker playback, barge-in echo behaviour, real window rendering on the desktop.

## Manual test checklist (to fill in each later stage)

- [ ] Stage 2: launch app, navigate all pages, switch theme, resize window, copy message, Japanese/Nepali text rendering
- [ ] Stage 3: real mic → transcript; text chat → voice reply; interrupt while speaking (speakers, then headphones)
- [ ] Stage 4: first-sentence audio starts before full reply; no overlapping audio; cancel at every stage; stale audio never plays
- [ ] Stage 5: wake word activates from idle; disabled → mic inactive; false activation count; CPU usage
- [ ] Stage 6: restart app → history restored; search/rename/delete; memories edit/delete; memory toggle off persists
- [ ] Stage 7: change settings → restart → values persist; invalid values rejected with feedback
- [ ] Stage 8: disconnect mic during listen; turn off network during reply; kill Kokoro worker; clean shutdown without orphan processes

## Notes

- Do not put real API keys in tests. Use `monkeypatch.setenv` with fake values.
- Timings above were captured on this laptop with existing model caches
  (`~/.cache/huggingface/hub/models--Systran--faster-whisper-base`,
  `models--hexgrad--Kokoro-82M`); first run without caches is slower.
- Record new measurements in `DEVELOPMENT_STATUS.md` and here.

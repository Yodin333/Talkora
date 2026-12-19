# Testing Guide

## Running tests

```powershell
cd "C:\Users\user\Desktop\AI assistent"
$env:PYTHONIOENCODING='utf-8'
$env:QT_QPA_PLATFORM='offscreen'   # for Qt/UI tests in headless shells
.\venv\Scripts\python.exe -m pytest -q
```

Unit tests must run without a real API key, microphone, speaker or network.
Stage 7.5 Part A adds provider-adapter tests (`httpx.MockTransport`), DPAPI/connection-store tests, and Settings AI UI smoke tests. Stage 7.5 Part B adds the Argos catalog cache/offline-fallback tests and catalog install tests. Stage 8 adds profiling, CPU-first tuning, and real Activity metrics. Current baseline is **320 passed** (after conversation persistence/continuous-listening/barge-in/end-conversation and Prompt 7 fixes on 2026-12-19; prior baselines were 298 / 317 / 318).

## Strategy by layer

| Layer | How it is tested | Needs real hardware/network? |
|---|---|---|
| Config / paths / `.env` loading | Unit tests with `tmp_path` + `monkeypatch` (`tests/unit/test_config.py`) | No |
| Prompt building, sentence splitting, cancellation tokens | `build_messages` unit tests (Stage 3); sentence splitting in Stage 4 | No |
| AI provider | Unit tests with a fake Groq client + error mapping (`tests/unit/test_ai_provider.py`); real `complete()` live smoke passed 2026-12-17 (see Stage 3 live record below) | No for unit tests; live call needs key + network |
| Storage (history, memory) | Unit tests against temp SQLite DB (Stage 6) | No |
| VAD / STT | `SpeechDetector` + `SileroVadModel` logic unit tests (`tests/unit/test_voice_input.py`), fake-Whisper tests (`tests/unit/test_speech_to_text.py`); real models smoke-tested manually (recorded below) | No for unit tests; real smoke uses local caches |
| TTS worker | Protocol unit tests with a fake worker subprocess (`tests/unit/test_tts_manager.py`); real worker smoke-tested manually | Local model cache |
| Orchestrator (`Assistant`) | `tests/unit/test_assistant.py` — real `AudioManager` + fake mic/playback/VAD/STT/TTS/provider, small timings; 37 tests; `tests/unit/test_assistant_streaming.py` adds 7 streaming/cancel/TTS-error/barge-in cases | No |
| Streaming + interruption | `tests/unit/test_streaming.py` (SentenceBuffer ja/en/ne rules), provider streaming cases in `test_ai_provider.py`, `test_assistant_streaming.py` (ordered non-overlapping playback before reply completion, stale-audio drops, Stop at provider/TTS/playback stages, timings) and UI/integration delta + timing tests; manual barge-in on speakers & headphones still to record | Manual part yes |
| Wake word | `tests/unit/test_wake_word.py` (catalog, atomic download/errors, fake-model buffering/int16 scaling/patience/cooldown/close), `tests/unit/test_assistant_wake.py` (wake wait vs push-to-talk, mute/disable mic closure, timeout, unavailable fallback), UI smoke + UI↔engine integration wake path; real ONNX measurement script `scripts/measure_wakeword.py` (CPU + false activations on synthetic clips/quiet noise) — results in Stage 5 record below | Synthetic ONNX run needs model files + audio; human mic room-noise check manual |
| UI | Headless Qt smoke tests with `FakeAssistant` + real `EngineBridge` (`tests/unit/test_ui_smoke.py`) + UI→bridge→Assistant integration with fakes (`tests/integration/test_ui_engine_integration.py`) + real `windows`-platform screenshot review (Stage 2) | No |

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

## Stage 2 verification record (2026-12-17)

### Automated — `tests/unit/test_ui_smoke.py` (19 tests)

Run with `.\venv\Scripts\python.exe -m pytest -q` (the module sets
`QT_QPA_PLATFORM=offscreen` before importing PySide6; no pytest-qt needed).
**Result: 26 passed total** (7 config + 19 UI smoke, ~16–19 s).

Covered:

- Window shell, min/default sizing, sidebar navigation across all 6 pages,
  top-bar title/subtitle sync, shortcut registration (Ctrl+N, Ctrl+1…6).
- Dark → light → dark theme switching from top bar and Settings combo, QSS
  palette change, every page surviving a theme toggle, and a regression test
  that deleting chat bubbles leaves no live theme signal slots.
- Chat: initial mock conversation roles, Japanese/Nepali/English mock text,
  retry only on latest assistant bubble, new conversation empty state, send →
  simulated streaming reply → completion, clipboard copy, retry, stop keeps
  partial text, voice-mode button/page switch.
- Voice: all 10 state buttons/pills/titles/descriptions, Stop speaking enabled
  only for Generating speech/Speaking, interrupt → idle fallback, waveform timer
  runs only when visible + animated and stops when page hidden, mute button +
  Ctrl+M shortcut.
- History: search filtering, no-results empty state, rename and delete via
  patched dialogs, open conversation loads it in Chat.
- Memory: toggle off/on syncing between Memory and Settings, banner + locked
  actions, add/edit/delete via patched dialogs.
- Activity: 6 metric cards + 2 status cards present.
- Settings: section switching, Delete-all-history decline/accept clears the
  store and resets Chat/History empty states.
- Idle timer check (no typing/delay/waveform timers while idle) and a source
  check that `main_window.py` does not reference audio/AI/DB libraries.

Worth knowing: tests flush deferred deletes (`sendPostedEvents(None,
DeferredDelete)`) in teardown so old windows don't slow later tests.

### Visual review — real `windows` platform plugin

Qt's `offscreen` plugin has **no system font database** on this machine, so
every string renders as missing-glyph boxes there. Layout/visual checks were
done by showing the real window, grabbing screenshots (dark + light) to a
temporary folder (deleted afterwards), inspecting them, and re-checking after
fixes. Reviewed: Chat (mock conversation, empty, streaming busy, stopped/retry),
Voice mode (Idle, Listening, Speaking), History, Memory (on + off), Activity,
Settings (General, AI, Voice, Performance, Privacy), Confirm/Text dialogs, and
light-theme variants of Chat, Voice, History, Memory, Activity, Settings.

Issues found and fixed during review (all re-checked):

1. Wrapped `QLabel`s added with alignment flags clipped their last line →
   fixed-width labels inside stretch rows (Voice description, `EmptyState`).
2. Settings rows with narrow controls (toggles) were oddly indented because of
   a `maximumWidth` on the description → removed.
3. Chat bubbles wrapped into tall narrow columns → visual-length-based minimum
   widths (CJK counts as 2 columns).
4. Settings Voice combos truncated long device/language labels → shorter device
   labels + content-sized combos (max 340 px).
5. `ConfirmDialog` constructor default differed from `ask()` so the confirm
   button wasn't red → default `destructive=True`; added `on_danger` token for
   readable contrast on the red button in dark theme.
6. Deleted `MessageBubble`s kept lambda slots on `ThemeManager` and raised
   `RuntimeError` after a later theme switch → all theme connections now use
   bound methods of QObject widgets (auto-disconnected by Qt).
7. **Found during the first live click-through:** the second animated page
   switch raised `RuntimeError` (`QVariantAnimation already deleted`) because
   the page-fade animation deletes itself on finish while `MainWindow` kept the
   reference (`_fade_anim`), so `_fade_anim.stop()` touched a dead object. The
   error was invisible in the window (it merely skipped the fade) and only
   surfaced in the console log. Fixed: the reference is cleared when the fade
   finishes and any running fade is stopped/released before a new one starts;
   page-switch signal lambdas replaced with bound methods. Regression test
   `test_repeated_animated_page_switches` covers repeated and rapid switches.

Other checks: `compileall` clean; `main.py` launched headless and stayed alive
for 4 s (event loop running) before being stopped. Fresh-process timing: window
construction ≈ 0.3 s, theme switch ≈ 0.7 s.

## Stage 3 verification record (2026-12-17)

### Automated tests — 95 passed at Stage 3 completion (110 after the reply-mode follow-up)

```powershell
$env:PYTHONIOENCODING='utf-8'; $env:QT_QPA_PLATFORM='offscreen'
.\venv\Scripts\python.exe -m pytest -q
```

| File | Tests | What it covers |
|---|---|---|
| `tests/unit/test_config.py` | 7 | Stage 1 paths / `.env` loading (unchanged) |
| `tests/unit/test_ai_provider.py` | 9 | `build_messages` (system prompt, history cleanup/trim, regenerate without new user text); `GroqProvider` not-configured, key read from env, `complete()` arguments + text, empty content error, SDK exception mapping (auth, permission, rate limit, timeout, connection, 404, 400, 5xx, unknown) |
| `tests/unit/test_voice_input.py` | 10 | VAD constants (0.5 / 0.7 s / 0.4 s / 8 pre-roll / 512), `SpeechDetector` pre-roll capture, too-short rejection, reset between utterances, column vectors; bounded drop-oldest mic queue, friendly start error; `AudioManager` owns input/playback, open failure recoverable, `play_file` errors |
| `tests/unit/test_tts_manager.py` | 6 | Fake worker subprocess: WAV + metadata, worker error → `TTSError`, cancel event discards late file, crash error + restart on next request, shutdown, empty text rejected |
| `tests/unit/test_speech_to_text.py` | 5 | Fake `WhisperModel`: prototype parameters (`base`/`cpu`/`int8`, beam 1, best_of 1, `vad_filter=False`, `condition_on_previous_text=False`), singleton load-once, empty audio skips model, friendly load/transcribe errors |
| `tests/unit/test_assistant.py` | 33 | Real `AudioManager` + fakes (mic queue, playback, amplitude VAD, scripted STT/TTS/provider), real `SpeechDetector`, small timings: text turn without TTS/mic, regenerate, empty text ignored; full voice turn (event order, history snapshot before `UserUtterance`, STT/TTS args, WAV deletion, return to listening); barge-in stops playback + captures complete new utterance from its first chunk → second reply; too-short speech; empty transcript; Stop during text thinking / voice thinking / TTS generation / speaking; second utterance; provider/STT/TTS/empty-reply errors auto-return; unconfigured provider & mic failure hold ERROR (no mic/warmup) until restart/stop; mute closes mic + unmute flushes & resumes; stop/restart session; shutdown idempotent. **Reply-mode follow-up (+8):** `speak=True` reply event order + TTS/playback args + WAV deletion + mic never opened; regenerate with `speak=True`; Stop during spoken text synthesis and during playback (INTERRUPTED → IDLE, WAV deleted); TTS error and playback error → ERROR → IDLE; spoken text reply inside an active voice session returns to LISTENING; `warmup_tts()` starts only the speech worker (no VAD/STT/mic events) |
| `tests/unit/test_ui_smoke.py` | 34 | Real `MainWindow` + real `EngineBridge` + `FakeAssistant`: shell/nav, themes, shortcuts, live status labels; chat send → `send_text(text, history_before, speak=False)` → `ReplyStarted` placeholder → `ReplyDelta` → `ReplyFinished` (bubble + retry + history sync), copy, retry/`regenerate`, multi-turn history, stop + empty placeholder removal, partial cancelled reply kept, error bubble display-only + retry, error without pending reply ignored, new conversation cancels pending reply, voice utterance/reply in chat timeline, voice page start/stop session wiring, no preview state buttons, engine states render (detail text, Stop enabled, Try again visibility, waveform animation), controls (Try again, Stop, Mute/Ctrl+M → engine commands), waveform visibility, History/Memory/Activity/Settings, no idle timers, UI source checks, core/ai/voice storage import no PySide6. **Reply-mode follow-up (+4):** toggle default/text+voice labels + icons + `warmup_tts` once; text+voice turn keeps composer busy with Stop through GENERATING_SPEECH/SPEAKING until INTERRUPTED/IDLE and sends `speak=True`; retry reuses the current toggle; speech error state releases composer while text reply stays final |
| `tests/integration/test_ui_engine_integration.py` | 6 | Real `MainWindow` → `EngineBridge` → **real `Assistant` worker thread** → fakes: text turn through UI (2 turns with history), voice turn through UI (Voice page session, transcript + reply in chat, TTS/playback args, WAV cleanup, leave page stops session), barge-in + Stop-speaking through UI. **Reply-mode follow-up (+3):** toggle on → `warmup_tts` starts speech worker only, typed message → real Assistant → reply text + TTS + playback + SPEAKING, composer busy until natural end → idle, WAV deleted, mic never started; Stop button cancels playback (INTERRUPTED → idle, WAV deleted); TTS error releases composer with reply text intact |

Notable fixed during test bring-up: the first UI→engine integration tests ran
before `test_ui_smoke.py` and left hidden windows alive, making every later
`theme.apply()` ~10× slower; `Stack.close()` now calls `deleteLater()` +
flushes deferred deletes (same pattern as the UI smoke tests). Integration +
UI smoke then ran in 39 s.

### Real-engine and real-device smoke (manual scripts, not committed)

Models from the existing HF cache; project `venv`; no network call (run before the key was added).

| Check | Result |
|---|---|
| Silero VAD (`SileroVadModel`) | Loaded in 8.9 s in a fresh process (includes torch import; Stage 1 saw 0.2–0.5 s when torch was already warm). P(speech) on 8 silence chunks: 0.011–0.027; low noise (σ=0.02): 0.121 — all far below threshold 0.5. `reset()` safe. |
| Kokoro worker via `TTSManager` | First `synthesize("こんにちは、今日はいい天気ですね。", voice="jf_alpha", speed=1.0, lang="j")` → 3.05 s of 24 kHz audio, **36.9 s** wall including one-time pipeline load (other runs: 26 s, 43 s — varies with machine load). Second request 「わたしはAIアシスタントです。」 → 2.65 s audio in 4.0 s. Worker shut down cleanly, no leftover `python.exe`. |
| Faster-Whisper (`SpeechToText`) | Model loaded in 4.4–8.7 s. Kokoro WAVs decoded with `faster_whisper.decode_audio(..., sampling_rate=16000)`: 3.05 s clip → 「こんにちは、今日はいい天気ですね。」, `ja` p=0.99, 3.7 s. 2.65 s clip 「わたしはAIアシスタントです。」 → 「私はイエアシスタントです。」, `ja` p=0.99, 3.7 s (AI read as エーアイ; semantic match). Real TTS→STT round trip works. |
| Real microphone (`AudioManager.open_input`) | Default device opened in 0.53 s; 40 chunks of 512 float32 samples read in 1.30 s; quiet room RMS 0.0012 / peak 0.0128; closed cleanly. Devices listed: inputs 0 Microsoft Sound Mapper, 1 Microphone (WO Mic Device), 2 Microphone Array (Realtek(R) Audio); outputs 4/5/10. |
| Real playback (`AudioManager.play_file`) | 1.80 s WAV: `play_file` returned in 0.216 s, `is_playing()` True, finished naturally after 2.08 s. |
| Real bootstrap + UI wiring (offscreen, no `.env`) | Voice page → ERROR state with exact missing-key message, microphone not opened, “Try again” visible; leaving page → IDLE; text send → error bubble shown, composer busy cleared, message content stays empty (history clean); window close → worker thread dead, TTS worker not alive. |
| `main.py` launch | Started with `QT_QPA_PLATFORM=offscreen`, stayed alive 6 s, stopped cleanly enough to report (no import/startup errors). |

**Gotcha found:** piping a PowerShell here-string with Japanese text into
`python -` mangles it to `?` characters because Windows PowerShell's
`$OutputEncoding` is ASCII by default. That made the first Kokoro→Whisper
round trip synthesize literal "?" strings (Whisper heard 「うーん」). Fix:
`$OutputEncoding = [System.Text.UTF8Encoding]::new($false)` before piping; the
results above were re-measured with UTF-8 input. Writing scripts to files or
passing `-c` avoids the issue.

### Live Groq + live voice pipeline (2026-12-17, after user approved copying the key)

The user explicitly approved copying only `GROQ_API_KEY` from
`Desktop\japanese-voice-ai\.env` into the project `.env` (git-ignored, verified
with `git check-ignore`; the value was never printed). All checks below use the
real engine and real models via `app.core.bootstrap.create_assistant()`; the
voice checks inject real Kokoro-synthesized speech as microphone audio through a
fake mic/playback device (no human voice, no real speaker echo).

| Check | Result |
|---|---|
| Live Groq text chat through `MainWindow` → `EngineBridge` → `Assistant` (offscreen, real `.env`) | Turn 1 「こんにちは。1文で自己紹介してください。」 → reply in **8.11 s** (cold); turn 2 「ありがとう。今のを英語で1文にすると？」 → **0.61 s**, answered in English using history (`history len` 4, state `idle`, worker stops on close). The first reply introduced itself as “ChatGPT”, so `DEFAULT_SYSTEM_PROMPT` was changed to start “You are Personal AI, …” (D-022); re-run 「こんにちは。1文で自己紹介してください。」 → 「私はPersonal AIです、あなたの音声アシスタントとしてお手伝いします。」 in **1.74 s**. |
| Live voice loop: real Silero + Whisper + Groq + Kokoro worker inside `Assistant` (fake mic fed a real Kokoro question, fake playback) | Question synthesized: 4.75 s audio in 47.0 s (cold, separate worker). Events: `listening` → `speech_detected` (3.29 s) → `transcribing` → USER 「こんにちは、ニッポン語で短く自己紹介してください。」 (`ja`, 7.25 s) → `thinking` → reply 「こんにちは！私はPersonal AIです。お手伝いできることがあれば教えてくださいね。」 (8.55 s) → `generating_speech` → `speaking` (25.92 s; first Kokoro load inside the session ≈ 17.4 s) → played 6.88 s WAV → back to `listening`; shutdown clean, worker not alive, WAVs deleted. |
| Live voice loop + **barge-in** (same fake-mic method; second real Kokoro question pushed while the first reply was playing) | `listening` → USER 「こんにちは、日本語で短く自己紹介してください。」 → reply 「こんにちは、私はPersonal AIです。音声で質問に答えます。どうぞよろしく。」 → `speaking` at 24.0 s. Barge-in audio pushed at 24.4 s → `interrupted` (playback stop called) → `transcribing` → USER 「英語で短く自己紹介してください。」 (`ja`, 26.5 s) → `thinking` → English reply “Hi, I’m Personal AI—your friendly multilingual assistant…” (26.9 s) → `generating_speech` → `speaking` 36.5 s (≈ 9.6 s warm Kokoro for the whole reply) → `listening`; shutdown clean, no leftover WAVs. First reply TTS ≈ 16 s (Kokoro pipeline load), warm ≈ 9.6 s for a longer two-sentence reply; Whisper ≈ 2.0–3.7 s per 3–5 s clip; Groq full reply ≈ 0.4–1.5 s. |
| Real GUI human check (human voice via real microphone, real audible playback on speakers vs headphones) | ⏳ still pending — needs the user in front of the laptop |

### Reply-mode follow-up — Text only vs Text + voice (2026-12-17)

**Automated: 110 passed** (`.\venv\Scripts\python.exe -m pytest -q`, headless
`offscreen`, ~31 s; `compileall` exit 0). New tests: 8 in
`tests/unit/test_assistant.py` (spoken text reply without mic, regenerate with
speak, Stop during synthesis/playback, TTS/playback errors, text+voice inside a
voice session returns to LISTENING, `warmup_tts` only), 4 in
`tests/unit/test_ui_smoke.py` (toggle labels/icons/warmup, busy through
speech, natural end + retry keeps toggle, error releases composer) and 3 in
`tests/integration/test_ui_engine_integration.py` (full UI→bridge→Assistant
text+voice turn, Stop button, TTS error).

**Live real-model smoke (real Groq + real Kokoro worker via
`create_assistant()`; guarded fake `AudioManager` with a real-time timer
playback and a microphone factory that raises if called — nothing audible, no
mic opened):**

| Check | Result |
|---|---|
| Toggle-on warmup (`assistant.warmup_tts()`) | Speech worker process alive in **0.02 s**; VAD/Whisper not loaded; mic never opened. |
| Typed text + voice turn 「自己紹介を1文でお願いします。」 | Reply 「私はPersonal AIで、あなたの質問や相談に対して日本語でサポートいたします。」 — `ReplyFinished` at **1.77 s**, `speaking` at **27.47 s** (first Kokoro synthesis includes pipeline load), real Kokoro audio **7.22 s**; states `thinking → generating_speech → speaking → idle`; playback called once, temp WAV deleted, no errors. |
| Second turn stopped by the user while speaking | `stop_response()` → `interrupted` in **0.02 s** → `idle`; playback stopped immediately, temp WAV deleted, no errors. |
| Shutdown | Clean `assistant.shutdown()`; no leftover WAVs in `%LOCALAPPDATA%\PersonalAI\audio_cache`. |

## Stage 3.5 verification record (2026-12-17)

### Automated tests — 218 passed (+108 new tests)

```powershell
$env:PYTHONIOENCODING='utf-8'; $env:QT_QPA_PLATFORM='offscreen'
.\venv\Scripts\python.exe -m compileall -q app tests main.py
.\venv\Scripts\python.exe -m pytest -v --tb=short
```

**Result:** `compileall` exit 0; **218 passed in 36.14 s** (0 failures, 0 skipped).

| File | Tests | What it covers |
|---|---|---|
| `tests/unit/test_translation_language_detector.py` | 26 | Unicode script detection (`en`, `ja`, kana+kanji, mixed Latin+kana), empty/punctuation-only errors, Devanagari (Nepali), Hangul, Cyrillic, Arabic, Greek, Thai, Han-only ambiguity, `opposite()`, `pair_label()` |
| `tests/unit/test_translation_translator.py` | 23 | Pinned `ModelSpec`s, filesystem-only `status()`/`statuses()` never importing `argostranslate`, `<data_dir>/translation` isolation, streamed install with fake opener + progress/cancel/incomplete/corrupt/unsafe-zip errors, `remove_model` + canonical cleanup, invalid-pair/missing/broken model errors, lazy `translate()` + error mapping, offline Stanza patch (`DownloadMethod.NONE`) + `_split_sentences_offline` fallback |
| `tests/unit/test_translation_manager.py` | 33 | Worker loop + bounded queue: text-first results with zero autoplay, `en→ja`/`ja→en`, auto/manual source, empty/too-long/unsupported/same-language/missing-model failures, click-only `speak_translation` (`jf_alpha`/`af_heart`, loading/speaking/idle), replay cache, stop during generation/playback/preempt, `discard_speech`, new translation invalidation, TTS/playback errors, `stop_other_speech` preemption, `shutdown()` leaves shared TTS/Audio alive |
| `tests/unit/test_ui_translation.py` | 17 | Sidebar `"Translation"` entry (`languages` icon, `Ctrl+3`, fits 640 px height), defaults/combos, missing-service & empty-status fallbacks, loading row + text-first result + stale request id filtering, errors, Clear + Swap + Copy feedback + theme icon refresh, click-only Speak + replay + error handling, model install progress/cancel/remove confirmation, lazy catalog browsing (rows stay unbuilt on page activation, one small page per browse, no rebuild on re-entry) |
| `tests/unit/test_assistant.py` | 37 (+4) | Existing 33 + 4 translation preemption tests (`_stop_translation_speech()` before spoken reply synthesis, `stop_speech_if_active()` cancelling active spoken reply & without worker, `shutdown()` stopping attached translation first) |
| `tests/unit/test_ui_smoke.py` | 34 | Existing 34 with `test_core_and_services_are_pyside6_free` extended to verify `app/translation/` imports no PySide6 |
| `tests/integration/test_ui_engine_integration.py` | 12 (+6) | Existing 6 + 6 translation integration tests (real `MainWindow` + `EngineBridge` + `Assistant` + `TranslationManager` + `AudioManager` with fakes): text-first `en↔ja` without Groq/mic, click-only speech + replay + new translation cache invalidation, translation speech preempting Assistant reply and Assistant reply preempting translation speech, leaving page stops speech while keeping cache, missing-model safe error |

### Real offline verification (2026-12-17)

Both official v1.1 Argos packages (`en→ja`, `ja→en`) installed via `ArgosTranslator.install_model` into `%LOCALAPPDATA%\PersonalAI\translation` (`ja→en` downloaded in 44.84 s; `en→ja` already present), then verified in-process with `socket.socket` blocked (raising `OSError`), real `ArgosTranslator`, real `TTSManager` (Kokoro subprocess), real `AudioManager.play_file` with guarded silent playback and a microphone factory asserting no mic access:

| Check | Result |
|---|---|
| `en→ja` cold translation (sockets blocked) | `"Hello, nice to meet you today."` → 「こんにちは、今日あなたに会うのはうれしいです。」 in **5.25 s** (engine **5.20 s**); `TranslationCompleted` arrived with zero automatic TTS/playback. |
| Click-only Japanese speech (`jf_alpha`, `lang='j'`) | **3.65 s** of 24 kHz audio in **68.33 s** (cold Kokoro worker + pipeline load); replay from cache in **0.016 s**. |
| `ja→en` warm translation (sockets blocked) | 「今日はいい天気ですね。」 → `"It is a good weather today."` in **0.62 s** (engine **0.59 s**); zero autoplay. |
| Click-only English speech (`af_heart`, `lang='a'`) | **2.10 s** of 24 kHz audio in **11.86 s** (shared Kokoro worker loading English pipeline). |
| Error paths & isolation | Nepali (`"नमस्ते"`) → `unsupported`; same language → `same_language`; empty temp dir → `ModelNotInstalledError`; `Assistant` history & Groq untouched; `shutdown()` left `audio_cache` empty (0 WAVs) and no stray `~/.local/*/argos-translate` directories. |

**Gotcha resolved during offline verification:** `stanza==1.11.1` cannot load the older Stanza checkpoints (`ewt.pt`, `gsd.pt`, old `resources.json` without `"packages"`) bundled inside Argos v1.1 packages when `DownloadMethod.NONE` prevents fetching new resources (`KeyError: 'packages'` / `'feat_dropout'` / `'lexicon'`, `ValueError: Feature function "all_caps"`). `_ensure_offline_stanza` in `app/translation/translator.py` catches this and falls back automatically to `_split_sentences_offline` (pure-Python English/Japanese punctuation SBD) with zero network access.

### Manual hardware / live-network test record

| Test | Status | Notes |
|---|---|---|
| Real mic capture + close | ✅ automated smoke (see table) | RMS/peak only; not human speech |
| Real speaker playback | ✅ automated smoke | 1.8 s WAV played end-to-end |
| Silero + Whisper + Kokoro real models | ✅ automated smoke | TTS→STT round trip recognized |
| Live Groq reply (text chat) | ✅ offscreen UI→bridge→engine, real key (2026-12-17) | Japanese + English follow-up with history; 8.11 s cold / 0.61 s warm; identity fixed to “Personal AI” and re-checked (1.74 s) |
| Typed reply mode: Text only vs Text + voice | ✅ automated (15 new tests) + live real-model engine smoke (2026-12-17) | Default text-only unchanged; toggle on → real Groq + real Kokoro spoken reply (ReplyFinished 1.77 s, speaking 27.47 s cold, 7.22 s audio), Stop during speech → interrupted 0.02 s; fake playback guard, mic never opened; human audible check in GUI still optional |
| Live voice loop (real models, synthetic mic audio) | ✅ engine-level, real Silero/Whisper/Groq/Kokoro (2026-12-17) | Kokoro question → transcript → Japanese reply → spoken WAV → back to listening; not yet done with a human speaking into the real microphone in the GUI |
| Barge-in with real models (synthetic mic audio) | ✅ engine-level (2026-12-17) | Second utterance during playback → playback stopped, `interrupted`, full new utterance captured → English reply spoken → listening |
| Barge-in on **speakers** vs **headphones** (human) | ⏳ pending manual | See echo/noise notes below |
| Japanese/Nepali/English live replies | ✅ Japanese + English (text and voice); Nepali ⏳ not yet tested live | Voice reply language follows the request: Japanese default, English when the user speaks/asks in English |

### Echo / noise evaluation notes (design + baseline)

- **No echo cancellation (AEC).** The microphone stays open during playback for
  barge-in. On open laptop speakers the assistant's own voice can be picked up
  (especially loud or close to the mic) and trigger a false barge-in /
  self-interruption loop. Headphones avoid this; speakers are expected to need
  a barge-in energy/probability margin or half-duplex mode (defer to Stage 7/8
  tuning if it proves noisy in the real test).
- **Barge-in capture quality:** the detector that listens during playback is
  reset at playback start, keeps an 8-chunk (256 ms) pre-roll, and continues
  with the same utterance buffer after `SPEECH_STARTED`; the interrupting
  utterance is captured until 0.7 s of silence (min 0.4 s speech) and then
  transcribed. Unit/integration tests confirm the captured audio begins at the
  first interrupting chunk.
- **Quiet-room baseline:** Realtek mic array in silence measured RMS 0.0012
  (peak 0.0128); Silero gave 0.011–0.027 on digital silence and 0.121 on
  synthetic low noise — comfortably below threshold 0.5. A user-facing mic
  sensitivity control is still a Stage 7 setting; Stage 3 uses the prototype
  constants (D-010).
- **Latency expectations (first version, non-streaming):** first Voice-mode
  reply pays one-time warmup (VAD ~9 s incl. torch import, Whisper ~4–9 s,
  Kokoro worker 26–43 s) in a background thread after the session starts, so
  the first spoken answer can take tens of seconds on a cold start; later
  turns: Whisper ~3.7 s per 3 s clip + Groq + Kokoro ~4 s per 2.65 s audio +
  playback. Streaming in Stage 4 targets lower time-to-first-audio; warmup
  ordering/timing should be re-measured there.

## Stage 4 verification record (2026-12-18)

### Automated tests - 240 passed (+22 new tests)

- `tests/unit/test_streaming.py` (8): Japanese/Nepali terminators and closers,
  English punctuation + repeated marks, decimals/abbreviations/initials,
  newline splits, incremental look-ahead for ASCII `.`, `flush()` tails and
  `max_chars` word/hard splits.
- `tests/unit/test_ai_provider.py` (+5): Groq `stream_chat` yields deltas with
  `stream=True`, ignores empty choices, closes the stream; cancellation before
  and between chunks; empty stream raises `ProviderResponseError`; SDK errors
  map to typed errors and close the stream; the non-abstract default delegates
  to `complete()`.
- `tests/unit/test_assistant_streaming.py` (7): text streaming emits
  incremental deltas with no TTS/mic and one `TimingEvent`; multi-sentence
  speech starts while the provider stream is open, plays strictly in order with
  no overlap; Stop mid-stream drops already-synthesized stale audio; Stop
  before the first sentence produces no speech; barge-in cancels the old turn
  and discards the tail; provider error mid-stream cleans audio and reports
  `ErrorOccurred` before terminal `ReplyFinished`; TTS error on the second
  sentence keeps the completed reply, stops playback and removes WAVs.
- `tests/unit/test_ui_smoke.py` (+1): streamed `ReplyDelta` events append to the
  open assistant bubble and `ReplyFinished` finalizes history.
- `tests/integration/test_ui_engine_integration.py` (+1): a real
  `Assistant` + `EngineBridge` streamed reply updates the bubble incrementally
  and forwards a `TimingEvent` through the queued Qt `timing` signal.

Command: `$env:PYTHONIOENCODING='utf-8'; $env:QT_QPA_PLATFORM='offscreen';
.\venv\Scripts\python.exe -m pytest -q` → **240 passed in 62.05 s**;
`compileall` clean.

### Live Groq streaming smoke (2026-12-18)

With the project-local `.env` key (never printed): `GroqProvider.stream_chat`
against `openai/gpt-oss-20b` produced **9 deltas**, first token **1.84 s**,
total **1.84 s**, and `SentenceBuffer` emitted **2 sentences** (longest 17
chars). No key or `.env` contents were logged.

### Not yet done manually

- Human microphone voice loop with real audible playback and barge-in on laptop
  speakers vs headphones (same pending item as Stage 3; automated barge-in uses
  synthetic mic chunks).

## Stage 5 verification record (2026-12-18)

### Automated tests — 266 passed (+26 new tests)

```powershell
$env:PYTHONIOENCODING='utf-8'; $env:QT_QPA_PLATFORM='offscreen'
.\venv\Scripts\python.exe -m pytest -q
.\venv\Scripts\python.exe -m compileall -q app scripts tests
```

**Result:** **266 passed** (253 unit + 13 integration), `compileall` exit 0.
New tests:

- `tests/unit/test_wake_word.py` (12): phrase catalog/default/unknown fallback;
  immediate `WakeWordError` when not ready/not 16 kHz; lazy download-once +
  reuse with injected downloader; existing files not re-downloaded; offline and
  tiny-download safe errors; ONNX load failure wrapped/state unready; atomic
  `.part` downloader + error wrapping; phrase switch reloads selected model and
  same-phrase no-op; 512-sample chunk accumulation to 1280-sample frames with
  float32→int16 scaling and int16 pass-through; patience threshold/streak reset/
  cooldown/label/reset; empty chunks + model exception wrapping; close unloads
  and can reload. Uses fake ONNX model via `_load_onnx_model` seam — no real
  model files/network.
- `tests/unit/test_assistant_wake.py` (11): `WakeStateChanged`/`MicStatusChanged`
  events on wake wait; non-wake audio reaches only wake engine (VAD/STT
  untouched); wake detection → one capture → reply → back to `awaiting_wake`;
  capture timeout returns to waiting; mute closes mic/status and unmute resumes
  waiting; wake disabled closes mic and Push to talk captures one turn; wake
  disabled from start never opens mic until PTT; PTT while wake enabled;
  PTT timeout returns `idle`; phrase switch reloads/reports label; wake engine
  load failure/unavailable emits safe error + PTT fallback (not retried forever);
  wake processing error marks unavailable until disabled/re-enabled; shutdown
  closes wake engine + mic.
- `tests/unit/test_ui_smoke.py` (2 new; 36 total): Voice wake controls/mic
  indicator: mic pill active/muted/off, wake toggle+phrase state sync, chip text,
  detection tooltip, toggle/selector/PTT emit bridge commands; Settings wake
  toggle/phrase + shared Privacy toggle and live mic status. Existing state
  rendering covers new `awaiting_wake` state and button-text disjointness.
- `tests/integration/test_ui_engine_integration.py` (1 new; 13 total):
  end-to-end real MainWindow + EngineBridge + Assistant worker with fake wake:
  `awaiting_wake` + mic open, normal audio only wake-scored with no STT, wake
  phrase → `listening` → reply playback → back to `awaiting_wake`, wake toggle
  off closes mic, Push to talk fallback opens mic for one manual capture.

**Notes:** `tests/unit/test_ui_translation.py`
`test_copy_feedback_and_theme_switch_updates_icons` is pre-existing and failed
on this machine because the 1.2 s "Copied" reset timer expired during the
~2.2 s offscreen theme re-polish; the test now stops `page._copy_timer` before
switching themes so it checks icon refresh during copy feedback, not wall-clock
speed. Product behavior unchanged. Wake word UI is covered by the new tests
above; human microphone false-wake/speaker checks remain manual.

**Stabilized pre-existing test race:** `tests/unit/test_ui_translation.py`
`test_copy_feedback_and_theme_switch_updates_icons` failed on this machine
because the 1.2 s "Copied" reset timer expired during the ~2.2 s offscreen
theme re-polish; the test now stops `page._copy_timer` before switching themes
so it checks icon refresh during copy feedback, not wall-clock speed. Product
behavior unchanged.

### Real openWakeWord ONNX measurement (2026-12-18)

Models used were the official v0.5.1 ONNX files (`melspectrogram.onnx`
1,087,958 B, `embedding_model.onnx` 1,326,578 B, `hey_jarvis_v0.1.onnx`
1,271,370 B) downloaded to a temp directory (not committed); script is
`scripts/measure_wakeword.py` (local QA tool, not part of pytest/runtime).

```powershell
.\venv\Scripts\python.exe scripts\measure_wakeword.py `
  --models-dir "$env:TEMP\opencode\oww_models" `
  --clips-dir "$env:TEMP\opencode\oww_clips_clean" `
  --positive-clip "$env:TEMP\opencode\oww_clips_clean\positive_hey_jarvis.wav" `
  --seconds 60
```

Synthetic clips were generated with Kokoro TTS (`--synthesize-dir`) and
resampled to 16 kHz mono: 2 positive "Hey Jarvis" clips, 4 English negative
utterances and 2 Japanese negative utterances (total 17.1 s negatives). No
human voice was recorded.

| Measurement | Result |
|---|---|
| Single-process CPU, 60 s low-amplitude noise fed as app 512-sample chunks (750 frames) | wall 6.69 s, CPU 6.48 s, **8.9 ms/frame wall / 8.65 ms/frame CPU**, realtime factor 0.111 → **~10.8% of one core** at real-time listening (97% of one core only when feeding as fast as possible) |
| Quiet-noise detections | **0** |
| Synthetic negative clips (6 clips, 17.1 s) | **0 false activations** (max score 0.000) |
| Synthetic positive "Hey Jarvis" clips (2) | **2/2 detected** (max scores 0.999 / 0.998) |
| ONNX load wall time (`ensure_ready`) | ~5.1–8.6 s across runs (varies with machine load) |

**Honest limits:** synthetic TTS speech and quiet deterministic noise only —
real room noise, TV/music, human accent variation and Japanese/Nepali speech
false-wake behaviour are **not yet tested**; no echo cancellation, so open
speakers can self-trigger wake/barge-in (headphones recommended).

### Live/wake human hardware record (pending)

| Test | Status | Notes |
|---|---|---|
| Real ONNX wake engine: quiet noise + synthetic negative/positive clips + CPU | ✅ measured 2026-12-18 (above) | Not human speech/room |
| Human microphone wake-word activation in GUI | ⏳ pending manual | Needs user at laptop; record false activations/room noise |
| Human microphone voice loop + real audible playback; speakers vs headphones barge-in | ⏳ pending manual | Same pending item as Stages 3–4 |

## Manual test checklist (to fill in each later stage)

- [~] Stage 2: launch app, navigate all pages, switch theme, resize window, copy message, Japanese/Nepali text rendering — automated tests + real-platform screenshot review passed (2026-12-17); a short human click-through by the user is still recommended (e.g., window resize and focus/keyboard feel)
- [~] Stage 3: real mic → transcript; text chat → voice reply; interrupt while speaking (speakers, then headphones) — component-level real smoke (real mic open/read, real playback, real Silero/Whisper/Kokoro TTS→STT), live Groq text + real-model voice loop/barge-in (synthetic mic audio) and live text+voice typed-reply smoke (fake playback, no mic) passed 2026-12-17; human voice test via the real microphone and speakers-vs-headphones barge-in comparison still pending
- [x] Stage 4: first-sentence audio starts before full reply; no overlapping audio; cancel at every stage; stale audio never plays — automated fake-provider/TTS/playback tests pass (2026-12-18); live Groq streaming smoke passed; human barge-in comparison still pending
- [~] Stage 5: wake word activates from idle; disabled → mic inactive; false activation count; CPU usage — automated wake/mute/disable/PTT/timeouts + real ONNX CPU (8.9 ms/frame, ~10.8% of one core) and synthetic clips (0/6 negatives, 2/2 positives) passed 2026-12-18; human microphone/room-noise wake test pending
- [ ] Stage 6: restart app → history restored; search/rename/delete; memories edit/delete; memory toggle off persists
- [ ] Stage 7: change settings → restart → values persist; invalid values rejected with feedback
- [ ] Stage 8: disconnect mic during listen; turn off network during reply; kill Kokoro worker; clean shutdown without orphan processes

## Notes

- Do not put real API keys in tests. Use `monkeypatch.setenv` with fake values.
- Timings above were captured on this laptop with existing model caches
  (`~/.cache/huggingface/hub/models--Systran--faster-whisper-base`,
  `models--hexgrad--Kokoro-82M`); first run without caches is slower.
- Record new measurements in `DEVELOPMENT_STATUS.md` and here.

## Personal memory prompt injection fix (2026-12-18)

- **Root cause fixed:** `MemoryStore.get_all_memories_text()` existed in `app/storage/memory.py` but was never connected to `Assistant` or `build_messages()`, and `SettingsPage` initialized its memory toggle from `privacy.memory_enabled` without syncing `memory.enabled`.
- **Tests added (+5):**
  - `tests/unit/test_ai_provider.py` (+2): `format_system_prompt`/`build_messages` injects non-empty memories after `system_prompt` and ignores blank entries.
  - `tests/unit/test_assistant.py` (+2): `Assistant.set_memory_provider` dynamically injects/removes memories per turn and isolates provider exceptions.
  - `tests/integration/test_ui_engine_integration.py` (+1): real SQLite `MemoryStore` + `SettingsStore` + `MainWindow` verifies adding `"my name is hari"` reaches chat requests and toggling memory off removes it and syncs `SettingsPage` + `privacy.memory_enabled`.
- **Result:** **272 passed** (257 unit + 15 integration) + `compileall` clean. Also verified `ChatPage` starts on a fresh new conversation on launch even when saved conversations exist in SQLite (`test_app_opens_on_new_chat_when_previous_conversations_exist`).

## Stage 8 — optimization, instrumentation, stability (2026-12-18)

- **Activity page live metrics:** real `TimingEvent` values (first audio, STT, first token, text complete, total, RAM and per-turn CPU) shown as live metric cards (`—` before the first turn); bounded timestamped safe errors replace static text.
- **Settings → Performance visibility:** `performance.show_timings` hides/shows the Activity metric grid; service status rows come from a safe generic bridge snapshot with no credentials/endpoints.
- **CPU-first tuning:** `configure_cpu_environment()` caps OMP/MKL/BLAS threads before model imports; `scripts/profile_activity.py` measures UI overhead (0.010 ms/timing event, ~13 ms/50 errors, ~0.4 ms/status refresh, RAM ~79→81 MB, CPU sampler ~96% of one core during tight offscreen loop).
- **Robustness/stability:** microphone/device, provider/network, TTS/playback, cancellation and idempotent shutdown paths remain covered by unit/integration tests; safe errors now visible on Activity instead of only in chat.
- **Verification:** `compileall -q app tests scripts` clean; full `pytest -q` **320 passed** (offscreen Qt). Human mic/speaker/room-noise and failure-injection checks are documented recommendations, not automation claims.

## Stage 7.5 Part B - translation catalog & lazy catalog UI (2026-12-18)

- **Tests added (+5 since Part A baseline of 288):**
  - `tests/unit/test_translation_catalog.py` (3): package-index parse + local cache + best-effort HTTP HEAD size discovery; failed refresh falls back to cached list; failed refresh without cache returns pinned en↔ja fallback; catalog `ModelSpec` install through `ArgosTranslator` with fake opener, offline translation, and `remove_model`.
  - `tests/unit/test_translation_manager_catalog.py` (1): `TranslationManager.refresh_catalog()` worker path emits `CatalogChanged`; `install_model(..., package)` installs a catalog direction and updates filesystem statuses.
  - `tests/unit/test_ui_translation.py` (+1): catalog rows are not built on page activation while the cached index exists (rows container hidden, zero rows), explicit "Browse models" builds at most one 25-row page and shows a "Show more" button, and switching away/back reuses the built rows (`_catalog_built_key` unchanged).
- **Lag fix:** `TranslationPage` no longer rebuilds catalog widgets in `refresh_models()` (called on every Translation page activation). Catalog rows are built lazily only when expanded (Browse models, Refresh catalog, or typing in the filter, which is debounced 180 ms), paged 25 at a time, and `_ModelRow.apply_status()` skips no-op refreshes; language combo boxes are only refilled when the set of language labels changes.
- **Measured (offscreen, fake 100-package cached catalog, 4 consecutive page activations):** 90.5 ms / 92.9 ms / 45.4 ms / 16.4 ms with 0 catalog rows built; one explicit "Browse models" click built 25 rows in ~208 ms.
- **Full suite:** `.\venv\Scripts\python.exe -m pytest -q` -> **320 passed** in 73.5 s; `compileall -q app tests` clean.
- **Manual smoke (user-reported 2026-12-18):** real GUI (Settings AI + Translation catalog browse/install/remove/translate, no page lag), real network (provider connections + catalog refresh), and restart persistence all worked on the Windows platform.
- **Stage 8 profiling data** (offscreen, no keys/hardware): `scripts/profile_activity.py` measured 200 timing events in 1.9 ms total (0.010 ms/event), 50 error adds in 12.7 ms total, status refresh in 79.8 ms; RAM 78.6→81.0 MB; CPU sampler ~96% of one core during the loop. These measurements are logged in `DEVELOPMENT_STATUS.md`.

## Continuous listening verification record (2026-12-19, uncommitted)

- **Targeted bug fix:** `app/core/assistant.py` (`_run_direct_listen`) previously snapshotted `continuous` once on entry and checked that stale local flag after each turn with `deadline=None`. Disabling `continuous_listen` while active (mid-turn or during idle waiting) did not stop follow-up listening or restore the capture timeout. Fixed to clear `continuous`/`detail`, restore `timeout_s` when no speech has started, and re-check `self._continuous_listen` after each turn.
- **New tests (+20, all with fakes / offscreen Qt — no real mic/speaker):**
  - `tests/unit/test_assistant_continuous_listen.py` (17): multi-turn continuous listening without repeating wake phrase; disabled returns to `awaiting_wake` (requiring wake phrase again); mid-turn disable returns to `awaiting_wake` after current turn; idle-wait disable restores capture timeout; wake processing error & load failure fallbacks intact; mute stops continuous listening and unmute resumes `awaiting_wake`; mute during reply closes mic and prevents follow-up; Push-to-talk remains single-utterance (wake off and wake on) with timeout intact; barge-in captures interrupting utterance and resumes continuous listening; Stop Speaking cancels reply without ending session; no second capture starts while previous turn is processing; state transitions + repeated ON/OFF toggles spawn no duplicate worker loops; shutdown cleans up worker/mic/wake/TTS; `voice.continuous_listen` default (`False`), bool validation, and SQLite persistence.
  - `tests/unit/test_ui_smoke.py` (+1): `test_voice_and_settings_continuous_listen_controls_sync` (defaults, VoicePage ↔ SettingsPage toggle sync, chip update, wake-off chip, `EngineBridge` forwarding via `FakeAssistant.set_continuous_listen`).
  - `tests/integration/test_ui_engine_integration.py` (+1): `test_continuous_listen_end_to_end_through_ui` (real `MainWindow` → `EngineBridge` → `Assistant` worker thread + `FakeWake`: enable ON, wake once, 2 consecutive turns without repeating wake, disable OFF mid-turn → returns to `awaiting_wake`).
- **Results:**
  - Before fix (new unit tests only): **4 failed, 13 passed** — the 2 disable tests caught the genuine `_run_direct_listen` bug; the other 2 were test-setup mismatches (missing `FakePlayback.finish()` in mute-during-reply test and checking `ValueError` instead of `(ok, err)` from `SettingsStore.set()`).
  - After fix + test updates: focused suite **94 passed, 1 failed** (the new integration test pushed wake audio before the worker pumped the queued `set_continuous_listen` command; fixed by waiting for `assistant._continuous_listen`, re-run **1 passed in 1.62s**; total **95** focused tests: 17 continuous + 11 wake + 12 wake_word + 38 UI smoke + 17 UI integration).
  - Full suite: `.\venv\Scripts\python.exe -m compileall -q app tests` clean; `.\venv\Scripts\python.exe -m pytest -q` → **317 passed in 46.92s** (prior baseline: 320 passed).
- **Manual hardware checks still pending:** automated tests use fakes only. Still need human testing with a physical microphone and speakers/headphones for wake-once multi-turn continuous listening, room-noise false triggers, open-speaker echo/barge-in, Stop Speaking, Mute/Unmute, and ON/OFF toggling mid-session.
- **Follow-up cleanup & persistence (2026-12-19):**
  - `MainWindow._on_voice_continuous_listen_changed` now calls `settings.set_continuous_listen(enabled, save=True)` and `self._bridge.set_continuous_listen(enabled)` once; removed duplicate `settings.continuous_listen_changed -> _bridge.set_continuous_listen` connection and unused `MainWindow._on_settings_continuous_listen_changed`; synced `settings.set_continuous_listen(continuous)` on startup.
  - `SettingsPage._on_continuous_listen_changed` guards `_save_setting` so unchanged values are not rewritten; `SettingsPage.set_continuous_listen(enabled, *, save=False)` updates the toggle silently and cache consistently.
  - `VoicePage._update_wake_texts` fixed `" ? continuous"` → `" · continuous"`.
  - Extended `test_voice_and_settings_continuous_listen_controls_sync` and added `test_continuous_listen_persists_from_both_pages_and_restores_on_restart` (+1 integration test: real SQLite `SettingsStore` + `Assistant` + `MainWindow` spy checks confirm exactly 1 write, 1 runtime command, 0 recursive signals, and clean restore on recreate).
  - Full suite: `.\venv\Scripts\python.exe -m compileall -q app tests` clean; `.\venv\Scripts\python.exe -m pytest -q` → **320 passed in 55.77s** (prior baseline: 317 passed).

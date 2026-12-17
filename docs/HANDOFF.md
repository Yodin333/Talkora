# Handoff — Personal AI

**Date:** 2026-12-17
**Session covered:** Stage 3 — Existing voice integration; Stage 3.5 offline translation started (in progress)
**Repository:** `C:\Users\user\Desktop\AI assistent` (Git, branch `main`)

## ⏸ IN PROGRESS — Stage 3.5 Offline translation (resume here)

Work was paused mid-implementation on 2026-12-17. Resume with:
"Continue Stage 3.5 offline translation from docs/HANDOFF.md."

**Already done (in WIP commit / working tree):**
- Dependencies: `argostranslate==1.11.0` + 5 transitive pins in `requirements.txt` and `requirements.lock.txt` (verified `pip freeze`; lock is ASCII/LF). Decision recorded as **D-025** in `docs/DECISIONS.md`. Stage 3.5 sections added to `PROJECT_PLAN.md`, `TASKS.md`, `DEVELOPMENT_STATUS.md`.
- `app/translation/` (PySide6-free): `__init__.py`, `errors.py`, `language_detector.py`, `translator.py` (lazy Argos wrapper, storage under `<data_dir>/translation`, offline-safe stanza patch, filesystem-only status, streaming install with progress/cancel, remove), `translation_manager.py` (bounded command queue + worker thread + helper threads, text-first results, click-only speech with replay cache, model operations, events).
- `app/core/config.py`: `AppPaths.translation_dir` (`<data_dir>/translation`).
- `app/core/bootstrap.py`: creates one `AudioManager` + `TTSManager`, shares both with `TranslationManager` (`stop_other_speech=assistant.stop_speech_if_active`), attaches it via `assistant.attach_translation(...)`.
- `app/core/assistant.py`: `translation` property + `attach_translation()`, `stop_speech_if_active(timeout=1.5)` with `_CMD_PREEMPT_SPEECH` + waiters released in `_end_reply()`, `_stop_translation_speech()` called before TTS synthesis in voice and typed spoken-reply paths, `shutdown()` stops attached translation first.
- `app/interface/bridge.py`: translation signals (`translation_started/completed/failed/speech/models_changed/model_progress/model_operation`), forwarding commands, static helpers (`translation_languages/pairs/max_chars`); tolerates `assistant.translation` missing (existing UI fakes).
- Verified so far: `compileall -q app tests main.py` OK; existing **110 tests pass**; quick detector check en/ja OK. Argos real probe earlier passed offline en↔ja + English Kokoro voice (`af_heart`, `lang="a"`). No translation pytest tests have been written yet.

**Known fixes to make first:**
- `translation_manager.py`: after `_preempt_other_speech()` in `_handle_speak` (replay path) and `_handle_speak_event`, re-check `_stop_pending`/`_shutdown` before calling `_start_playback` (Assistant may call `stop_speech()` while the callback waits); in the `speech_ready` path if stop arrived, keep the cached WAV but stay idle.
- `translator.py`: `remove_model()` currently calls global `get_model_spec()`; use `self._specs_by_pair.get(...)` so custom specs (tests) work. `translate()` should reject non-pair/same-language inputs via `SUPPORTED_PAIRS`.

**Remaining work (in order):**
1. Finish the two small fixes above.
2. UI: add icons `assets/icons/languages.svg`, `arrow-left-right.svg`, `download.svg`; QSS for translation panels/progress/notice in `app/interface/themes/styles.py`; create `app/interface/pages/translation_page.py` (source combo Auto-detect/English/日本語, target combo default 日本語, Swap, input card with char counter + Ctrl+Enter, Translate/Clear, result card with direction label, selectable result, Copy with "Copied" feedback, speaker button enabled only with a result and disabled while generating/speaking, loading row with indeterminate `QProgressBar` + status label for Translating/Generating speech/Playing audio/errors, Offline models card with 2 rows: status pill, install/cancel/remove with progress + stage text, ConfirmDialog for remove, unavailable notice when statuses empty). Page should take `EngineBridge` (like `ChatPage`) so `translate_text()` returns the request id and events are matched to the pending request id. Add sidebar entry `("translation", "Translation", "languages")` after voice (update footer/version; check sidebar still fits 960×640 min window) and wire in `main_window.py`: `PAGE_KEYS` add `"translation"`, `PAGE_META["translation"] = ("Translation", "Offline English ↔ Japanese translation and speech")`, page creation, bridge signal/slot wiring, `translation_page()` accessor, call `self._bridge.stop_translation_speech()` + `discard_translation_speech()`? (at least stop speech when leaving translation page; Clear calls discard). Keep `refresh_button_icons` working; avoid lambdas on `theme_changed`.
3. Tests: `tests/unit/test_translation_language_detector.py`, `test_translation_translator.py` (fake opener/backend; status must not import Argos), `test_translation_manager.py` (fake backend/TTS/audio/stop callback; text-first/no autoplay, en→ja/ja→en, auto/manual/ambiguous/unsupported/same/empty/too-long, missing model, click speech + loading events, replay, stop, error, non-overlap/preemption, cache cleanup, shutdown ownership), UI tests in `test_ui_smoke.py` or new file (fake translation API; missing-translation fallback; selectors/swap/translate/clear/copy/speaker/loading/replay/model install/cancel/remove confirm; theme switch), integration test with real `TranslationManager` + `EngineBridge` + `MainWindow` + real `Assistant` preemption (fake backend/TTS/AudioManager/playback). Extend `test_core_and_services_are_pyside6_free` to include `"translation"`. Remember teardown `deleteLater` + `DeferredDelete` flush for windows.
4. Real offline verification script: use app installer to download both models into the app data dir (`%LOCALAPPDATA%\PersonalAI\translation`), block network sockets, verify en→ja and ja→en, text appears before any speech and no autoplay, click-only speech through shared Kokoro worker (`jf_alpha` for ja, `af_heart` for en, lang `"j"`/`"a"`), replay, Assistant conversation unaffected (no Groq call), missing-model/error paths, no leftover WAVs. Check/clean stray `C:\Users\user\.local\share\argos-translate` and `.local\cache\argos-translate` if created.
5. Docs: `docs/TESTING.md`, `docs/HANDOFF.md` (replace this block), `docs/DEVELOPMENT_STATUS.md`, `docs/TASKS.md` checkboxes, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` (if changed), `CHANGELOG.md`, `README.md`, `AGENTS.md` (status/next step). Run full pytest + compileall, then commit the Stage 3.5 milestone on `main`.

## TL;DR for the next agent (Stage 3 baseline)

Stages 0–3 are implemented. The desktop app now has a **live (non-streaming)
text and voice engine** behind the Stage 2 UI:

- Chat page → `EngineBridge` → `Assistant` → `GroqProvider` (`complete()`).
- Typed replies are text-only by default; the composer toggle “Text only /
  Text + voice” can also speak the reply via Kokoro after the text is final,
  without opening the microphone (Stop cancels speech; D-024).
- Voice page → real mic capture → Silero VAD → Faster-Whisper → Groq → Kokoro
  worker subprocess → speaker playback, with voice barge-in, Stop, Mute,
  Try again.
- History/Memory/Activity pages and the conversation store are still in-memory
  mock data (Stages 6/7).

**Tests: 110 passed** (104 unit + 6 integration, all with fakes, no hardware/key
needed).
**Real-engine smoke passed** (Silero, Whisper, Kokoro worker, real mic open/read,
real playback, real bootstrap + UI wiring with no key).
**Live Groq + live voice pipeline passed (2026-12-17, after user approved copying
the key into the git-ignored project `.env`):** text chat through the offscreen
UI→bridge→engine (Japanese 8.11 s cold, English follow-up 0.61 s using history);
real-model voice loop (Kokoro-synthesized question fed through a fake mic →
Silero → Whisper → Groq → Kokoro reply → fake playback); and barge-in with real
models (playback stopped, `interrupted`, full new utterance captured, English
reply spoken). A real-model **typed text+voice** smoke (real Groq + Kokoro,
guarded fake playback, no mic) also passed: `ReplyFinished` 1.77 s, `speaking`
27.47 s cold (Kokoro load), 7.22 s audio → idle; Stop during speech →
`interrupted` in 0.02 s → idle; no leftover WAVs. Details in `docs/TESTING.md`.

**Still pending from Stage 3 (human hardware, non-blocking for Stage 4):** a
person speaking into the real microphone in the GUI with real audible playback,
and the barge-in echo comparison on laptop speakers vs headphones. Record
results in `docs/TESTING.md` and update `TASKS.md` / `DEVELOPMENT_STATUS.md`.
**Next stage: Stage 4 — Streaming pipeline.**

## What was built in Stage 3

All engine code is PySide6-free (`app/core`, `app/ai`, `app/voice`); only
`app/interface/bridge.py` imports Qt.

### `app/core/`
- **`events.py`** — `AssistantState` enum (`idle`, `listening`,
  `speech_detected`, `transcribing`, `thinking`, `generating_speech`,
  `speaking`, `interrupted`, `error`, `offline` — same values as `VOICE_STATES`)
  and frozen dataclasses: `StateChanged(state, detail="")`,
  `UserUtterance(text, language="", source="voice")`, `ReplyStarted()`,
  `ReplyDelta(text)`, `ReplyFinished(text, cancelled=False)`,
  `ErrorOccurred(message, recoverable=True)`.
- **`assistant.py`** — `Assistant(...)`:
  - ctor takes `audio, vad, stt, tts, provider`, optional `history_provider`,
    `vad_config`, `voice="jf_alpha"`, `speed=1.0`, `tts_lang="j"`,
    `system_prompt`, `max_history=20`, `error_display_s=2.0`,
    `interrupted_display_s=0.5`, `poll_interval_s=0.05`, `command_queue_size=64`.
  - commands: `add_listener/remove_listener`, `set_history_provider`,
    `start_session/stop_session/restart_session`,
    `send_text(text, history, *, speak=False)`,
    `regenerate(history, *, speak=False)`, `warmup_tts()`, `stop_response`,
    `set_muted(bool)`, `shutdown(timeout=6.0)`, property `state`.
  - Worker thread `assistant-worker` owns the state machine; commands go into a
    bounded queue (drop-oldest on overflow). `_pump_commands()` drains it from
    inside poll loops (`_wait`, `_call_provider`, `_synthesize_with_cancel`,
    playback/barge-in loops).
  - Provider `complete()` and `tts.synthesize()` run on short-lived daemon
    helper threads polled every `poll_interval_s`, with per-reply
    `_active_cancel` Event + `_stop_requested` flag + `_session_token` Event.
    Cancelled TTS results are unlinked; late provider replies ignored. (The
    Groq HTTP call itself is not aborted until Stage 4 streaming.)
  - Text turn: THINKING → `ReplyStarted` → `ReplyDelta(full)` →
    `ReplyFinished(text, False)` → IDLE. Text-only by default (never speaks,
    never touches the mic). With `speak=True` the same turn continues after
    `ReplyFinished`: GENERATING_SPEECH → `_synthesize_with_cancel()` → SPEAKING
    → `_play_text_audio()` (no mic, no barge-in; Stop via `stop_response`) →
    IDLE or LISTENING if a voice session is active; TTS/playback errors →
    ERROR for `error_display_s` → IDLE; temp WAV deleted in `finally`.
  - Voice turn: snapshot history *before* `UserUtterance` → reply events →
    GENERATING_SPEECH → `tts.synthesize` → SPEAKING → `play_file` with barge-in
    → LISTENING. `ReplyFinished` fires before TTS starts.
  - Barge-in: during playback mic chunks still feed the same VAD/detector;
    `SPEECH_STARTED` stops playback, sets INTERRUPTED, `_capture_barge_in()`
    keeps feeding the detector until `SPEECH_ENDED`/`SPEECH_TOO_SHORT`, and the
    captured utterance re-enters `_process_voice_utterance` (loop).
  - Errors: mid-turn provider/STT/TTS errors → `ErrorOccurred` +
    `ReplyFinished("", True)` + ERROR(`detail=message`) for `error_display_s`
    → LISTENING/IDLE. Unconfigured provider at session start or mic open
    failure → ERROR held (no mic, no warmup) until restart/stop. `stop_session`
    / leaving the page → IDLE. A cancelled reply in voice mode shows
    INTERRUPTED for `interrupted_display_s` then LISTENING.
  - Mute: closes input, state LISTENING detail “Microphone muted”; unmute
    reopens, flushes, resets detector/VAD.
  - Warmup daemon thread on first configured session: `vad.ensure_loaded()` →
    `stt.ensure_loaded()` → `tts.start()` under `_tts_lifecycle_lock`.
    `warmup_tts()` (composer toggle switched on) starts **only** the speech
    worker under the same lock — no VAD/Whisper load, no mic.
- **`bootstrap.py`** — `create_assistant(history_provider=None, *, env_file=None,
  data_dir=None)`: `get_paths().ensure()`, `load_env(...)`, returns `Assistant`
  with real `AudioManager()`, `SileroVadModel()`, `SpeechToText()`,
  `TTSManager(paths.audio_cache_dir)`, `GroqProvider()`.

### `app/ai/`
- **`prompts.py`** — `DEFAULT_SYSTEM_PROMPT` (“You are Personal AI, a helpful
  multilingual voice assistant.” + prototype rules: Japanese default, short
  replies, no unnecessary intros — the identity line was added after the live
  test showed the model calling itself “ChatGPT”, see D-022), `clean_history`,
  `build_messages(history, user_text, *, system_prompt=..., max_history=20)`
  (prepends system, trims, appends `user_text` when given).
- **`providers/base.py`** — `ChatProvider` ABC (`is_configured()`,
  `complete(messages)`, non-abstract `missing_configuration_message()`), typed
  errors `ProviderError`, `ProviderNotConfiguredError`, `ProviderAuthError`,
  `ProviderRateLimitError`, `ProviderTimeoutError`, `ProviderConnectionError`,
  `ProviderResponseError`.
- **`providers/groq_provider.py`** — `GroqProvider(api_key=None, model=
  "openai/gpt-oss-20b", *, timeout=30.0, max_retries=1, client_factory=None)`;
  key read lazily from `GROQ_API_KEY`; `missing_configuration_message()` →
  “Groq API key is missing. Add GROQ_API_KEY to the .env file in the project
  folder and restart Personal AI.”; `complete()` calls
  `client.chat.completions.create(model=..., messages=...)`, maps SDK/network
  exceptions to typed errors (never logs the key).

### `app/voice/` (all tested with fakes; real smoke done)
- **`errors.py`** — `VoiceError`, `AudioError`, `MicrophoneError`,
  `PlaybackError`, `SpeechToTextError`, `TTSError`, `TTSCancelled`.
- **`microphone.py`** — `AudioDevice`, `list_input_devices`,
  `list_output_devices`, `SAMPLE_RATE=16000`, `CHUNK_SIZE=512`,
  `CHUNK_DURATION_S=0.032`; `MicrophoneStream(device=None, sample_rate=16000,
  chunk_size=512, max_queue_chunks=64)` with `start/stop/is_active/read(timeout)/
  flush`; sounddevice callback puts copies into a bounded drop-oldest queue;
  start failure → `MicrophoneError`.
- **`vad.py`** — `VadConfig(threshold=0.5, silence_timeout_s=0.7,
  min_speech_s=0.4, pre_roll_chunks=8, sample_rate=16000, chunk_size=512)`
  (`required_silence_chunks == 21`), `DetectionSignal`, `SpeechDetector`
  (`feed(probability, chunk)`, `take_utterance()`, `reset()`),
  `SileroVadModel` (`ensure_loaded`, `probability(chunk)`, `reset`,
  `is_loaded`).
- **`speech_to_text.py`** — `TranscriptionResult(text, language,
  language_probability, audio_duration_s, elapsed_s)`, `SpeechToText(model_size=
  "base", device="cpu", compute_type="int8")` with `ensure_loaded`,
  `transcribe(audio)` (empty audio skips model; wraps errors in
  `SpeechToTextError`), `is_loaded`.
- **`tts_worker.py`** — persistent subprocess entry (`python -m
  app.voice.tts_worker`); stdout reserved for JSON lines (`ready`, `done`,
  `error`, `fatal`, `pong`), library output → stderr; `KPipeline(lang_code=...)`
  cached per language, default `j`; request fields `{id, text, voice, speed,
  lang, out}`; writes WAV via temp `.part` + `os.replace`; `split_pattern=
  r"\n+"`, sample rate 24000.
- **`text_to_speech.py`** — `TTSResult(request_id, path, sample_rate,
  duration_s, elapsed_s)`, `TTSManager(cache_dir, *, command=None, cwd=None)`
  with `start()` (non-blocking), `synthesize(text, *, voice="jf_alpha",
  speed=1.0, lang="j", cancel_event=None, timeout=180.0)`, `cancel(id)`,
  `shutdown(timeout=5.0)`, `is_alive/is_ready/fatal_error/stderr_tail`.
  Cancelled requests are abandoned; late WAVs deleted; crash → next request
  restarts the worker.
- **`audio_manager.py`** — `AudioManager(input_device=None, output_device=None,
  *, sample_rate=16000, chunk_size=512, max_queue_chunks=64,
  microphone_factory=None, playback=None)`; `open_input/close_input/
  input_active/read_chunk(timeout)/flush_input`; `play_file/play_audio/
  stop_playback/is_playing`; `input_device/output_device/set_input_device/
  set_output_device`; `close()`; `SoundDevicePlayback` (`sd.play(...,
  blocking=False)`, `sd.get_stream().active`, `sd.stop()`).

### `app/interface/`
- **`bridge.py`** — `EngineBridge(QObject)` with queued signals
  `state_changed(str, str)`, `user_utterance(str, str, str)`, `reply_started()`,
  `reply_delta(str)`, `reply_finished(str, bool)`, `error_occurred(str)`;
  registers `_on_event` as Assistant listener and `snapshot_history` as
  history provider; `set_history(history)`, `snapshot_history()`, command
  forwarders (`send_text`/`regenerate` with `speak`, `warmup_tts`,
  `start_session`, `stop_session`, `restart_session`, `stop_response`,
  `set_muted`), `shutdown()` (removes listener, calls `assistant.shutdown()`).
- **`pages/chat_page.py`** — `ChatPage(theme, store, bridge)`;
  `history_changed = Signal(list)`, `speak_replies_changed = Signal(bool)`;
  handlers `on_user_utterance`, `on_reply_started`, `on_reply_delta`,
  `on_reply_finished`, `on_engine_state`, `on_error_occurred`;
  `stop_generation()` sends `stop_response`; `_on_retry` pops the last
  assistant entry and calls `bridge.regenerate(history, speak=...)`. On
  send/retry `speak = composer.speak_replies()`; with `speak=True` the composer
  stays busy (Stop visible, toggle disabled) after `ReplyFinished` until the
  engine reaches `idle`/`interrupted`/`error`/`listening` (`on_engine_state`).
  Demo timers/_DEMO_REPLIES removed. `history()` skips non user/assistant and
  empty-content messages (so error bubbles are display-only).
- **`pages/voice_page.py`** — signals `chat_requested`, `stop_requested`,
  `restart_requested`, `mute_changed(bool)`; `set_state(key, detail="")`;
  Stop enabled only for `thinking/generating_speech/speaking`; “Try again”
  visible only in `error/offline`; preview grid removed.
- **`components/chat_composer.py`** — reply-mode toggle `_speak_btn`
  (“Text only” default with `volume-x` ↔ “Text + voice” with `volume-2`;
  disabled while busy); emits `speak_replies_changed(bool)`; accessors
  `speak_replies()`, `speak_button()`. New icon `assets/icons/volume-2.svg`.
- **`main_window.py`** — `MainWindow(theme, store=None, bridge=None)` (bridge
  required); wires Chat/Voice ⇄ bridge (`chat.speak_replies_changed` →
  `bridge.warmup_tts()` when switched on; `bridge.state_changed` also to
  `chat.on_engine_state`); entering Voice page calls
  `bridge.start_session()`, leaving calls `stop_session()`;
  `closeEvent` → `bridge.shutdown()`; `run()` does local
  `from app.core.bootstrap import create_assistant`, builds `EngineBridge` +
  `MainWindow(theme, bridge=bridge)`, shuts down in `finally`.
- Label updates: `TopBar` pill “Chat & voice live”; `Sidebar` “Local voice ·
  Groq AI”, footer note, “v0.1.0 · Stage 3 voice engine”; `waveform.py`
  `VOICE_STATES` descriptions; `ChatComposer` mic tooltip “Microphone — opens
  Voice mode”; `main.py` docstring. **`main_window.py`/`bridge.py` source must
  not contain** `sounddevice`, `faster_whisper`, `groq`, `kokoro`, `sqlite3`
  even in comments (raw-source test).

### Tests
- `tests/unit/test_ai_provider.py` (9), `test_voice_input.py` (10),
  `test_tts_manager.py` (6), `test_speech_to_text.py` (5),
  `test_assistant.py` (33), rewritten `test_ui_smoke.py` (34, `FakeAssistant` +
  real `EngineBridge`), new `tests/integration/test_ui_engine_integration.py`
  (6, real MainWindow + EngineBridge + Assistant worker + fakes). The
  reply-mode follow-up added 15 tests (8 + 4 + 3).

## Verified in Stage 3

- `.\venv\Scripts\python.exe -m pytest -q` → 110 passed (see `TESTING.md`).
- Real smoke: Silero load/P(silence); Kokoro worker 3.05 s audio (first request
  36.9 s incl. pipeline load; follow-up 2.65 s audio in 4.0 s); Whisper
  transcribed Kokoro speech (`ja` p=0.99, 3.7 s); real mic open + 40 chunks;
  real playback 1.8 s in 2.08 s; real bootstrap+UI offscreen with no key (Voice
  ERROR detail, mic not opened, text error bubble, clean close); `main.py`
  alive 6 s offscreen.
- Live Groq + live voice pipeline (real `.env`, real models, 2026-12-17; full
  timings/transcripts in `TESTING.md`):
  - Text chat through offscreen `MainWindow` → `EngineBridge` → `Assistant`:
    「こんにちは。1文で自己紹介してください。」 replied in 8.11 s (cold) and
    「ありがとう。今のを英語で1文にすると？」 in 0.61 s using history. First
    reply said “ChatGPT” → prompt changed to “You are Personal AI…” → re-run
    replied 「私はPersonal AIです、あなたの音声アシスタントとしてお手伝いします。」
    in 1.74 s.
  - Real-model voice loop (fake mic fed a real Kokoro question, fake playback):
    `listening` → `speech_detected` → `transcribing` → USER transcript (`ja`,
    「こんにちは、ニッポン語で短く自己紹介してください。」) → `thinking` →
    reply 「こんにちは！私はPersonal AIです。お手伝いできることがあれば教えて
    くださいね。」 → `generating_speech` → `speaking` → `listening`. First
    reply TTS ≈ 16–17 s (Kokoro pipeline load); warm ≈ 9.6 s for a longer
    English reply; Whisper ≈ 2–3.7 s; Groq ≈ 0.4–1.5 s. No leftover WAVs/TTS
    worker after shutdown.
  - Real-model barge-in: second Kokoro question pushed during playback →
    playback stop called, `interrupted`, `transcribing`, complete new utterance
    captured (「英語で短く自己紹介してください。」) → English reply spoken →
    `listening`.
  - Real-model typed text+voice smoke (guarded fake playback timer, mic
    factory raises if opened): `warmup_tts` worker alive 0.02 s;
    「自己紹介を1文でお願いします。」 → 「私はPersonal AIで、あなたの質問や相談に対して
    日本語でサポートいたします。」 with `ReplyFinished` 1.77 s, `speaking`
    27.47 s (cold Kokoro load), 7.22 s audio → `idle`; second turn Stop while
    speaking → `interrupted` 0.02 s → `idle`; no leftover WAVs.
- Not verified yet (human hardware): a human speaking into the real microphone
  in the GUI, real audible playback on speakers vs headphones, and whether the
  assistant’s own voice triggers barge-in on speakers.

## Important paths & commands

```powershell
cd "C:\Users\user\Desktop\AI assistent"

# Launch the desktop app (needs .env key for live replies)
.\venv\Scripts\python.exe main.py

# Tests (headless; test modules set QT_QPA_PLATFORM=offscreen themselves)
$env:PYTHONIOENCODING='utf-8'; $env:QT_QPA_PLATFORM='offscreen'
.\venv\Scripts\python.exe -m pytest -q

# Japanese piped to Python stdin needs UTF-8 PowerShell output encoding
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
```

- Original prototypes (read-only, never modify):
  `C:\Users\user\Desktop\japanese-voice-ai`, `C:\Users\user\Desktop\kokoro-tts`.
- Project `.env` **exists locally** (git-ignored, verified with
  `git check-ignore`): `GROQ_API_KEY` was copied from
  `japanese-voice-ai\.env` on 2026-12-17 with the user's explicit approval
  (value never printed). Only `.env.example` is tracked. **Never print, log or
  commit `.env`; do not re-copy secrets from the prototype folders.**
- Runtime data dir: `%LOCALAPPDATA%\PersonalAI` (`audio_cache/` holds transient
  `tts_*.wav` files, deleted after playback/cancel).
- HF caches: `%USERPROFILE%\.cache\huggingface\hub` (`models--Systran--
  faster-whisper-base`, `models--hexgrad--Kokoro-82M`).

## Stage 3 gotchas (learned the hard way)

- **Warmup is async and slow:** first Kokoro request blocks the TTS helper
  thread until the pipeline loads (26–43 s measured, varies). Warmup thread
  starts only when a configured session begins (Voice page opened). Don't hold
  `AudioManager`/worker blocking on it; `_tts_lifecycle_lock` guards
  `tts.start()` vs `shutdown()`.
- **`ReplyFinished` before TTS:** Chat finalizes the bubble while Voice mode
  moves to GENERATING_SPEECH. Don't reorder these events or the chat bubble
  stays busy during speech.
- **Text + voice busy lifecycle:** with `speak=True`, `ReplyFinished` fires
  before TTS/playback, so `ChatPage` keeps the composer busy (Stop visible,
  toggle disabled) until `on_engine_state` sees `idle`, `interrupted`, `error`
  or `listening`. Keep the engine's state order (GENERATING_SPEECH → SPEAKING
  → IDLE/LISTENING) when adding Stage 4 streaming, or the composer would unlock
  while audio is still playing.
- **Warmup split:** voice-session warmup loads VAD → Whisper → speech worker;
  `warmup_tts()` (composer toggle switched on) starts only the speech worker.
  Never load ASR models or open the mic from the typed-text path.
- **Voice history snapshot:** must be taken *before* emitting `UserUtterance`;
  otherwise the UI adds the message to the bridge history first and the
  provider receives the user message twice.
- **Error bubbles are display-only:** `on_error_occurred` sets `_stream_error_text`
  and shows it on the placeholder without putting it in message content;
  `history()` also skips empty content. Keep this invariant.
- **`deleteLater()` + `sendPostedEvents(None, DeferredDelete)` in test
  teardown is mandatory** for real-window integration tests too; otherwise
  hidden windows pile up and later theme re-polish becomes ~10× slower.
- **PowerShell `$OutputEncoding`** defaults to ASCII (Windows PowerShell 5.1):
  piping Japanese via a here-string to `python -` turns it into `?`. Set
  `$OutputEncoding = [System.Text.UTF8Encoding]::new($false)`.
- **Don't write forbidden words in UI source comments:** the raw-source test in
  `test_ui_smoke.py` scans `main_window.py` and `bridge.py` for
  `sounddevice|faster_whisper|groq|kokoro|sqlite3`. Use “speech worker process”
  etc. The PySide6-free test now parses AST imports, so docstrings mentioning
  PySide6 in `app/core` etc. are fine.
- **`AudioManager.open_input` re-raises mic errors** (`MicrophoneError` from
  `MicrophoneStream.start`); `Assistant` catches `VoiceError` and holds ERROR.
- **`TTSManager.synthesize` cancels cooperatively** via `cancel_event` checked
  every 50 ms; a late `done` for a cancelled id is discarded and its WAV
  deleted. `Assistant` also unlinks a late result if it arrives after cancel.
- VoicePage `set_state(key, detail)` detail is used for error messages and
  “Microphone muted” — the engine emits `StateChanged(state, detail)`.
- **Model identity comes from the system prompt:** `openai/gpt-oss-20b` on
  Groq introduced itself as “ChatGPT” with the prototype prompt. The prompt
  now says “You are Personal AI, …”; the live test confirmed the fix. Don’t
  drop that line from `app/ai/prompts.py`.
- Stage 2 gotchas still apply (bound-method theme connections, wrapped label
  layout, offscreen fonts, QSS url quoting, space in the project path).

## Suggested first steps for Stage 4 (Streaming pipeline)

1. Add `ChatProvider.stream_chat(messages, *, cancel_event)` (or a streaming
   method alongside `complete()`) to `app/ai/providers/base.py` +
   `GroqProvider`: Groq `stream=True`, iterate chunks, check `cancel_event`,
   close the stream on Stop; keep typed error mapping. Fake-client unit tests.
2. Add `app/ai/streaming.py`: incremental sentence buffer (Japanese `。！？`,
   English `.?!`, `\n`, closing quotes/brackets stay with the sentence — no
   mid-sentence cuts; Nepali `।` danda too), with unit tests.
3. Extend `Assistant` voice turns: provider deltas → `ReplyDelta` events (keep
   chat live-updating) + SentenceBuffer → bounded sentence queue (maxsize ~8) →
   `TTSManager.synthesize` per sentence → ordered playback with monotonic
   generation/turn id; anything from an older generation dropped. Emit
   `ReplyFinished` when the text stream completes (bubble final) while speech
   continues; `SPEAKING` starts with the first audio chunk.
4. Cancellation at every stage (Stop, barge-in, session stop, shutdown): cancel
   provider stream, flush sentence queue, cancel pending TTS request ids
   (late WAVs deleted), stop playback; record timings (capture/STT/first
   token/completion/first audio/total) — maybe a `TimingEvent` / Activity feed.
5. Tests: deterministic fake streaming provider + fake TTS worker timings for
   sentence ordering, no overlapping audio, stale audio never plays, cancel in
   each stage; update UI tests/integration for streaming deltas.
6. Update docs (`TASKS.md`, `DECISIONS.md`, `TESTING.md`, `DEVELOPMENT_STATUS.md`,
   `HANDOFF.md`, `CHANGELOG.md`), commit Stage 4, report.

## Open questions / notes for the user

- `GROQ_API_KEY` is now in the project `.env` (user-approved copy) and live
  Groq text/voice/barge-in checks with real models passed; no key action needed.
- Human check still needed: Voice mode on headphones (default recommendation)
  vs laptop speakers — does the assistant's own voice trigger barge-in? Note
  findings for Stage 4/8 tuning.
- Stage 3 identity note: `DEFAULT_SYSTEM_PROMPT` now opens with “You are
  Personal AI…” — keep that line when reworking prompts in later stages
  (response styles, memory injection), otherwise the model may call itself
  “ChatGPT”.
- The “Text only / Text + voice” reply-mode toggle is session-only (resets to
  Text only on restart); wire it to the persistent settings store in Stage 7.
- Stage 5 wake-word engine remains provisional (D-006).

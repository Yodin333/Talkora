# Handoff — Personal AI

**Date:** 2026-12-19
**Session covered:** Continuous listening verification, targeted runtime bug fix, and automated test coverage (on top of Stages 0–9)
**Repository:** `C:\Users\user\Desktop\AI assistent` (Git, branch `main`, uncommitted changes awaiting approval)

## Continuous Listening Update (2026-12-19)

- **Status:** Implemented in 7 uncommitted files (`app/core/assistant.py`, `app/core/bootstrap.py`, `app/core/settings.py`, `app/interface/bridge.py`, `app/interface/main_window.py`, `app/interface/pages/settings_page.py`, `app/interface/pages/voice_page.py`) and verified with automated tests (**318 passed** vs prior baselines 298 / 317). Not committed yet.
- **Setting:** `voice.continuous_listen` (bool, default `False`) in `SettingsStore`, applied at startup in `bootstrap.py`, forwarded via `EngineBridge.set_continuous_listen()`.
- **Behavior:**
  - When ON and wake word is enabled, saying the wake phrase once opens continuous `LISTENING` (`"Continuous listening"`). Follow-up turns skip the wake phrase and stay in the same loop with no idle capture deadline.
  - When OFF, each wake-word turn returns to `awaiting_wake` and the next turn requires the wake phrase again.
  - **Bug fixed (`app/core/assistant.py`, `_run_direct_listen`):** disabling continuous listening mid-turn or while waiting silently previously left the stale local `continuous=True` flag active and `deadline=None`. Now it clears `continuous`/`detail`, restores `timeout_s` when no speech has started, and checks `self._continuous_listen` after each turn so disabling stops follow-up listening after the current turn completes.
  - **Push-to-talk:** always single-utterance (`mode == "ptt"`) with its timeout, even when `continuous_listen=True`.
  - **Mute / wake failure / barge-in / Stop Speaking:** mute closes the mic and blocks new capture (unmute resumes `awaiting_wake`); wake load/process failures fall back to Push-to-talk; barge-in captures synchronously and resumes continuous listening; Stop Speaking cancels the active reply without ending the session; no second capture starts while a turn is processing; repeated ON/OFF toggles do not duplicate loops; shutdown cleans up worker/mic/wake/TTS.
- **Tests added (+20):** `tests/unit/test_assistant_continuous_listen.py` (17), `tests/unit/test_ui_smoke.py` (+1), `tests/integration/test_ui_engine_integration.py` (+2).
- **Persistence & cleanup (2026-12-19 follow-up):** toggling from either `VoicePage` or `SettingsPage` persists `voice.continuous_listen` once, keeps both pages synchronized without recursive signals or duplicate bridge calls, and restores cleanly on restart. Removed duplicate `settings.continuous_listen_changed -> _bridge.set_continuous_listen` connection and unused `MainWindow._on_settings_continuous_listen_changed`. Fixed `voice_page.py` separator (`" ? continuous"` → `" · continuous"`).
- **Not yet verified on real hardware:** human microphone wake-once multi-turn flow, room noise, and headphones vs open speakers echo/barge-in in continuous mode.

## TL;DR for the next agent (Stages 0–5 baseline)

Stages 0–5 are implemented and verified. The desktop app now has:

- **Chat page** → `EngineBridge` → `Assistant` → `GroqProvider.stream_chat()`.
  Replies stream in as appended `ReplyDelta` chunks. Typed replies are
  text-only by default; the composer toggle “Text only / Text + voice” speaks
  the reply via Kokoro after the text is final, without opening the microphone
  (Stop cancels speech; D-024).
- **Voice mode page** → local **wake word** while waiting (`AWAITING_WAKE`,
  openWakeWord ONNX, built-in phrase catalog with Hey Jarvis default, plus
  Push to talk fallback, live mic indicator, enable/disable, phrase selector
  and mute) → after detect/either manual activation → Silero VAD →
  Faster-Whisper → Groq streaming → sentence buffer → Kokoro worker subprocess
  → ordered playback, with voice barge-in, Stop, Mute, Try again. First
  sentence audio starts before the full reply finishes. Wake-wait audio is
  only scored locally (never STT/provider/network).
- **Translation page (Stage 3.5)** → PySide6-free `app/translation/` (`ArgosTranslator`
  + `TranslationManager`), English ↔ Japanese only (no Nepali, no Groq/history
  dependency), text-first results with click-only speech (`jf_alpha` `lang='j'`,
  `af_heart` `lang='a'`) sharing the single `TTSManager` + `AudioManager` and
  coordinating speech preemption with `Assistant`. Offline models live under
  `%LOCALAPPDATA%\PersonalAI\translation` and are managed in the page UI.
- History/Memory/Activity pages and the conversation store are still in-memory
  mock data (Stages 6/7).

**Tests: 266 passed** (253 unit + 13 integration, all with fakes, no hardware/key
needed for pytest; `compileall` clean).
**Verification passed (2026-12-17/18):**
- Stage 3 real smoke + live Groq text chat + real-model voice loop/barge-in +
  text+voice typed-reply smoke passed (see `docs/TESTING.md`).
- Stage 3.5 real offline check passed: both v1.1 Argos models (`en→ja`, `ja→en`)
  installed via `ArgosTranslator.install_model` into `%LOCALAPPDATA%\PersonalAI\translation`,
  network sockets blocked, `en→ja` (5.25 s cold) and `ja→en` (0.62 s warm)
  translated with zero autoplay, click-only Kokoro speech (`jf_alpha` 3.65 s in
  68.33 s cold, 0.016 s cache replay; `af_heart` 2.10 s in 11.86 s) through the
  shared worker, error paths verified, Groq/Assistant untouched, 0 leftover WAVs
  and no stray `~/.local/*/argos-translate` directories.
- Stage 4 live Groq streaming smoke: 9 deltas, first token 1.84 s, 2 sentences
  (key never printed). Automated streaming/cancel/error/timing tests pass.
- Stage 5 wake word: automated wake/mute/disable/PTT/timeout/UI/integration
  tests pass; real openWakeWord ONNX measurement (this laptop CPU): ~8.9 ms per
  80 ms frame (~10.8% of one core at real time), 0 quiet-noise detections, 0/6
  false activations on 17.1 s synthetic negative TTS clips, 2/2 positive "Hey
  Jarvis" clips detected; ONNX load ~5–8.6 s. `scripts/measure_wakeword.py`
  reproduces it.

**Still pending (human hardware, non-blocking for Stage 6):** a person speaking
into the real microphone in the GUI (including wake-word room-noise false
activations), real audible playback, and the barge-in/speaker-vs-headphones
echo comparison. Record results in `docs/TESTING.md` and update `TASKS.md` /
`DEVELOPMENT_STATUS.md`.
**Next stage: Stage 9 — Future web readiness (PySide6-free service check +
FastAPI contract docs).** Stage 8 is complete; see the Stage 8 section below.

**Roadmap additions (2026-12-18, D-027):** Stage 7 adds custom
instructions/reply language + verified selectable Kokoro voices with previews.
A new **Stage 7.5 (AI providers & translation model catalog)** adds an
OpenAI-compatible provider for cloud or user-run local Ollama/LM Studio
endpoints (Settings → AI provider/key/base URL + connection test, API keys
DPAPI-encrypted, Groq stays default, no bundled local inference), plus a lazy
online Argos package-index browser to download/remove additional translation
models with honest language detection and pinned en↔ja fallback.

## What was built in Stage 5

- **`app/voice/wake_word.py` (new, PySide6-free):**
  - `WakePhrase` + `WAKE_PHRASES` catalog (`hey_jarvis` "Hey Jarvis" default,
    `alexa` "Alexa", `hey_mycroft` "Hey Mycroft", `hey_rhasspy` "Hey Rhasspy"),
    `DEFAULT_WAKE_PHRASE`, `get_wake_phrase` (unknown/empty → default),
    `wake_phrase_choices`, frozen `WakeDetection(phrase, score)`, and runtime
    `WakeWordEngine` protocol (`phrase_key`, `is_ready`, `set_phrase`,
    `ensure_ready`, `process`, `reset`, `close`).
  - `OpenWakeWordEngine(models_dir, phrase=...)`: loads openWakeWord ONNX
    (`Model(predict)`) via `_load_onnx_model` seam; lazy `ensure_ready()`
    downloads `melspectrogram.onnx`, `embedding_model.onnx`, selected phrase
    model once from the official v0.5.1 GitHub release using atomic `.part` +
    `os.replace`, 30 s timeout, >=1024 B check, safe `WakeWordError` messages;
    no network in `process()`. `process(chunk)` scales float32 mic chunks to
    int16 PCM range, reuses int16 unchanged, accumulates 512-sample chunks into
    1280-sample (80 ms) frames; detection requires score ≥ 0.5 on 2 consecutive
    frames, 1.5 s cooldown, model reset on reset/close; lock-protected;
    exceptions wrapped in `WakeWordError`.
- **Core/events/config:** `WakeWordError`; `AppPaths.wakeword_dir` /
  `wakeword_models_dir` (`<data_dir>/wakeword/models`); `AssistantState.AWAITING_WAKE`;
  `WakeWordDetected`, `WakeStateChanged`, `MicStatusChanged` events;
  `Assistant` constructor `wake=None, wake_enabled=True, wake_phrase=...,
  push_to_talk_timeout_s=8.0, wake_capture_timeout_s=8.0`, public
  `set_wake_word_enabled`, `set_wake_phrase`, `push_to_talk`; warmup also calls
  `wake.ensure_ready()` in its background thread; `_run_wake_session` /
  `_await_wake` / `_run_manual_capture` / `_run_direct_listen` / `_wake_failed`
  state flow; shutdown closes wake engine; `wake=None` preserves the legacy
  direct-listen session path for existing tests. `bootstrap.create_assistant`
  constructs/injects `OpenWakeWordEngine(paths.wakeword_models_dir)` with wake
  enabled and default phrase.
- **Bridge/UI:** `EngineBridge` signals `wake_state_changed(bool, str, str,
  bool, str)`, `wake_detected(str, float)`, `mic_status_changed(bool, bool,
  str)`; commands `set_wake_word_enabled`, `set_wake_phrase`, `push_to_talk`;
  static `wake_phrase_choices()`. `Waveform`/`VOICE_STATES` add `awaiting_wake`
  ("Awaiting wake word", animated info state). `VoicePage` adds live mic pill,
  wake toggle + phrase combo (catalog passed from bridge), Push to talk button,
  detection tooltip feedback, public getters/setters; `SettingsPage` adds live
  mic pill + wake toggle + phrase selector synced with Voice page; `MainWindow`
  wires all signals/commands. Existing button texts/states and raw-source
  forbidden-string constraints preserved.
- **Dependencies:** `openwakeword==0.6.0` added to `requirements.txt` (pulls
  scipy/scikit-learn/narwhals/threadpoolctl ~45 MB; `onnxruntime` already
  present), `requirements.lock.txt` regenerated/updated; D-028 records the
  engine comparison and trade-off.
- **Measurement tool:** `scripts/measure_wakeword.py` (local QA script, not
  runtime/pytest): optional Kokoro TTS clip synthesis, CPU/wall measurement on
  app-shaped 512-sample chunks, per-clip false/positive detection summary;
  `--models-dir`, `--clips-dir`, `--positive-clip`, `--seconds`,
  `--synthesize-dir`.
- **Tests (+26):** `tests/unit/test_wake_word.py` (12), new
  `tests/unit/test_assistant_wake.py` (11), `test_ui_smoke.py` (+2 wake/mic UI
  controls + settings sync), `test_ui_engine_integration.py` (+1 wake UI→bridge
  →Assistant end-to-end). Stabilized the pre-existing translation copy-feedback
  test timer race (test-only). Total **266 passed**.

**Stage 5 gotchas:**
- **openWakeWord needs int16-PCM-range input:** `AudioFeatures._get_melspectrogram`
  casts to int16; feeding float32 [-1,1] would flatten to near silence. Never
  remove `OpenWakeWordEngine._to_int16` scaling. Use 512-sample chunks; buffered
  frames are 1280 samples (80 ms).
- Models are not packaged in the pip wheel; first `ensure_ready()` downloads
  ~3.6 MB from GitHub (internet needed once). Offline/missing model → safe
  `WakeWordError` + Push to talk fallback, not a crash loop. Tests must use
  the fake model seam/injected downloader (no network in pytest).
- `Awake`/`awaiting_wake` vs `listening`: while awaiting wake, microphone chunks
  must go **only** to `wake.process` and never VAD/STT/provider; after
  detection/manual PTT, normal capture runs (with capture/PTT timeout). Do not
  add another audio reader; keep playback/command pumping intact.
- `Assistant(wake=None)` deliberately keeps legacy direct-listen behavior for
  old unit tests/fakes; production wake behavior only via injected `wake`.
- UI never imports wake_word/audio libs; `bridge.py` static
  `wake_phrase_choices` gives the catalog to pages. `wake.py`/`bridge.py`
  forbidden strings still apply (`sounddevice`, `faster_whisper`, `groq`,
  `kokoro`, `sqlite3`).
- No echo cancellation: open speakers can self-trigger wake/barge-in;
  headphones recommended until human device testing/tuning.
- Offscreen Qt test timing: translation copy feedback test timer race fixed
  test-side; do not revert.

## What was built in Stage 4

- **`app/ai/streaming.py`:** `SentenceBuffer` + `split_sentences` — incremental
  ja (`。！？`), en (`.?!…`, look-ahead, decimals/abbreviations/initials) and
  ne (`।॥`) boundary rules, closers attached, newline splits, `max_chars=220`
  soft/hard fallback. Worker-thread only (not thread-safe).
- **`app/ai/providers/base.py`:** non-abstract `stream_chat(messages, *,
  cancel_event=None)` generator; default delegates to `complete()` and yields
  the whole reply once (legacy fakes/tests keep working).
- **`app/ai/providers/groq_provider.py`:** `stream_chat` with `stream=True`,
  per-chunk cancel checks, `finally` stream close, typed error mapping and an
  empty-response `ProviderResponseError`.
- **`app/core/assistant.py`:** unified `_run_stream_turn` for text and voice:
  provider helper thread → bounded `delta_q` (64) → `SentenceBuffer` → pending
  deque (16 backpressure) → bounded `sentence_q` (8) → TTS helper thread →
  bounded `audio_q` (4) → single worker loop playing strictly by index (no
  overlap). `_TurnCancel` (external Stop/preemption/session + internal
  barge-in), monotonic `turn_id`, `_stream_provider_runner`,
  `_stream_tts_runner`, `_queue_put`, audio cleanup helpers. Voice capture/STT
  timing is tracked in `_session_loop`/`_process_voice_utterance`; barge-in
  capture keeps the speech start time so `capture_s` is real.
- **`app/core/events.py` + `app/core/timing.py`:** frozen `TimingEvent(turn_id,
  capture_s, stt_s, first_token_s, text_complete_s, first_audio_s, total_s,
  ram_mb, cancelled)` and `sample_process_ram_mb()` (optional psutil, Windows
  `K32GetProcessMemoryInfo`).
- **UI:** `EngineBridge.timing` signal forwards `TimingEvent`;
  `ChatPage.on_reply_delta` appends deltas instead of replacing the bubble.
- **Tests (+22):** `tests/unit/test_streaming.py` (8),
  `tests/unit/test_assistant_streaming.py` (7), 5 provider streaming cases,
  1 UI delta test, 1 integration streamed-reply + timing test.

**Stage 4 gotchas:**
- `_TurnCancel` must be passed to `TTSManager.synthesize` (it only needs
  `.is_set()`); barge-in uses `set_internal()` so the subsequent
  `_capture_barge_in` does not mistake it for an explicit Stop.
- `ReplyFinished` must be emitted before the `generating_speech` state; for an
  immediate single-sentence reply the state transition is delayed until the
  provider stream finishes or one extra poll tick passes.
- `psapi.GetProcessMemoryInfo` returned 0 on this machine; use
  `kernel32.K32GetProcessMemoryInfo` with explicit argtypes/restype.
- Provider helper threads are not joined on cancel (a gated fake/network client
  may block); they observe the cancel event. TTS helper threads are joined with
  a 0.5 s timeout and all current/queued WAVs are unlinked on cleanup.

## What was built in Stage 3.5

- **`app/translation/` (PySide6-free, no Groq dependency):**
  - `errors.py` — `TranslationError`, `EmptyTextError`, `TextTooLongError`,
    `UnsupportedLanguageError`, `SameLanguageError`, `ModelNotInstalledError`,
    `ModelOperationError`, `ModelOperationCancelled`, `TranslationFailedError`.
  - `language_detector.py` — `LANGUAGES` (`en`, `ja`), `SUPPORTED_CODES`,
    `SUPPORTED_PAIRS`, `detect_language()` (Unicode script analysis; rejects
    Devanagari/Nepali, Hangul, Cyrillic, etc., and ambiguous Han-only text).
  - `translator.py` — `ArgosTranslator`: lazy `argostranslate==1.11.0` wrapper
    redirecting all data/config/cache under `<data_dir>/translation`,
    filesystem-only `status()`/`statuses()` (never imports Argos), streamed
    `.argosmodel` install with progress + cancel + safe zip staging,
    `remove_model()` with cache clear + GC, `translate()` validation, and
    `_ensure_offline_stanza` (`DownloadMethod.NONE` + `_split_sentences_offline`
    punctuation fallback when Stanza 1.11.1 rejects Argos v1.1 bundled
    checkpoints offline).
  - `translation_manager.py` — `TranslationManager`: daemon `translation-worker`
    thread + bounded command queue (32), text-first `TranslationStarted`/
    `TranslationCompleted`/`TranslationFailed`, click-only speech with
    `SPEECH_PROFILES` (`jf_alpha`/`lang='j'`, `af_heart`/`lang='a'`), replay WAV
    cache (`_owns_playback` speaker ownership guard), `stop_other_speech`
    preemption, model install/cancel/remove jobs, and `shutdown()` that never
    closes the shared `TTSManager` or `AudioManager`.
- **`app/core/` & `app/interface/`:**
  - `config.py` (`AppPaths.translation_dir`), `bootstrap.py` (wires single
    `AudioManager` + `TTSManager` into `Assistant` + `TranslationManager`),
    `assistant.py` (`attach_translation`, `stop_speech_if_active`,
    `_stop_translation_speech`, shutdown order).
  - `bridge.py` — translation signals & command forwarders (`translate_text`,
    `speak_translation`, `stop_translation_speech`, `discard_translation_speech`,
    model ops), tolerant of fakes without `.translation`.
  - `pages/translation_page.py`, `components/sidebar.py` (`"translation"`
    entry, `Ctrl+3`), `main_window.py`, `themes/styles.py`, and 3 SVG icons
    (`languages`, `arrow-left-right`, `download`).
- **Tests (+108):** `test_translation_language_detector.py` (26),
  `test_translation_translator.py` (23), `test_translation_manager.py` (33),
  `test_ui_translation.py` (16), `test_assistant.py` (+4),
  `test_ui_engine_integration.py` (+6), and `test_core_and_services_are_pyside6_free`
  extended to `app/translation/`.

**Stage 3.5 gotcha:** `stanza==1.11.1` raises `KeyError: 'packages'` /
`'feat_dropout'` / `'lexicon'` or `ValueError: Feature function "all_caps"` when
loading the older Stanza checkpoints inside Argos v1.1 packages with
`DownloadMethod.NONE`. `_ensure_offline_stanza` automatically falls back to
`_split_sentences_offline` so translation remains 100% offline.

## Stage 3 baseline details (superseded above for Stage 3.5)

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

All engine code is PySide6-free (`app/core`, `app/ai`, `app/voice`, `app/translation`); only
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

## What was built in Stage 6 (Memory)

- **`app/storage/database.py` (new, PySide6-free):** SQLite connection with WAL mode, foreign keys, schema versioning. `Database` class with thread-safe connection pooling, transaction context manager, and `create_database`/`create_test_database` factories.
- **`app/storage/history.py` (new):** `Conversation`, `Message` dataclasses + `HistoryStore` with CRUD (create/list/get/update/delete/restore/clear), search (LIKE on title+content), soft/hard delete, provider-format history for context window. Timestamps stored as ISO-8601 UTC.
- **`app/storage/memory.py` (new):** `Memory` dataclass + `MemoryStore` with CRUD, enabled toggle persisted in `app_settings` table, separate from history. `get_all_memories_text()` for future prompt injection.
- **`app/storage/__init__.py`:** Public exports for database, history, memory.
- **`app/interface/stores.py` (new):** Unified `StoreInterface` protocol + adapters:
  - `MockStoreAdapter` — wraps Stage 2 `MockStore` for tests/preview
  - `RealHistoryStoreAdapter` / `RealMemoryStoreAdapter` — wrap real SQLite stores
  - `CombinedStoreAdapter` — combines both, emits Qt signals (`conversations_changed`, `memories_changed`, `memory_enabled_changed`)
- **UI integration:** `MainWindow` creates `CombinedStoreAdapter` from `EngineBridge`'s stores; `HistoryPage`, `MemoryPage`, `ChatPage`, `SettingsPage` all updated to use `StoreInterface`. `EngineBridge` exposes `history_store()` and `memory_store()`.
- **Bootstrap** (`app/core/bootstrap.py`): Creates DB/stores, attaches to `Assistant` as `_history_store`/`_memory_store`/`_db`; default `history_provider` reads most recent conversation.
- **No automatic memory extraction** — personal memories only added explicitly by user (Stage 7 may add LLM-assisted extraction with confirmation).
- **Tests:** All 266 tests pass (existing UI smoke + integration tests work with real stores via adapters). Added 1 integration test for storage path.

**Stage 6 gotchas:**
- **Soft delete by default:** `delete_conversation()` sets `deleted_at`; `hard_delete_conversation()` permanently removes (CASCADE to messages). UI uses soft delete; `clear_all_conversations(hard=False)` by default.
- **Timestamps are ISO-8601 UTC strings** (`2026-12-18T14:30:00Z`) — convert with `datetime.fromisoformat(ts.replace('Z', '+00:00'))` for display.
- **Unified store interface** ensures tests still use `MockStore` while production uses SQLite. Adapters emit Qt signals for reactive UI updates.
- **Assistant history provider** reads from most recent conversation by default; voice turns snapshot history before emitting `UserUtterance` so the new utterance is included exactly once.
- **Memory toggle** persisted in `app_settings` table; survives restarts. Default: enabled.
- **No schema migrations yet** — `schema_version` table exists for future use.

## What was built in Stage 7 (Settings & personalization)

- **`app/core/settings.py` (new, PySide6-free):** `SettingsStore` backed by `app_settings` SQLite table. 30+ settings with `SettingSpec` (key, default, validator, description) across 5 sections: General, AI, Voice, Performance, Privacy. Thread-safe with in-memory cache, atomic `set_many`, JSON import/export, section reset. Factory `create_settings_store(db)`.
- **Bootstrap integration** (`app/core/bootstrap.py`): Creates `SettingsStore`, applies settings at startup (`_apply_settings_to_engine`, `_build_system_prompt`). Custom instructions + reply language injected into system prompt after mandatory "You are Personal AI…" identity line (D-022).
- **Assistant runtime commands** (`app/core/assistant.py`): `_CMD_SET_VAD_SENSITIVITY`, `_CMD_SET_SILENCE_TIMEOUT`, `_CMD_SET_TTS_VOICE`, `_CMD_SET_TTS_SPEED`, `_CMD_SET_TTS_LANG`, `_CMD_SET_SYSTEM_PROMPT` — processed on worker thread, immediate effect.
- **EngineBridge** (`app/interface/bridge.py`): Exposes `settings_store()`, `get_setting()`, `get_all_settings()`, `set_setting()`, `set_settings()`, `reset_settings_to_defaults()`, plus runtime commands for voice/AI settings.
- **SettingsPage** (`app/interface/pages/settings_page.py`): Complete rewrite with 5 sections, all controls wired to persistent store:
  - General: theme (dark/light), startup page, app language, notifications
  - AI: provider (Groq/custom), Groq model, custom base URL/model/key, response style, max tokens, custom instructions, reply language (auto/en/ja/ne/custom)
  - Voice: mic/speaker device placeholders, 16 verified Kokoro voices (5 JP + 11 EN), speed (0.25-4.0x), language (j/a), VAD sensitivity, silence timeout, wake enabled/phrase, mute on start
  - Performance: Whisper model (tiny/base/small/medium), timing display, debug logging
  - Privacy: memory toggle, save conversations, auto-delete (never/7/30/90 days), delete all history, mic/wake status, API key handling note
- **Tests:** All 266 tests pass; existing UI/integration tests work with real settings store.

**Stage 7 gotchas:**
- **Custom instructions + reply language** appended after identity line (D-022), never replacing it. "auto" reply language adds no explicit instruction; "custom" relies on text in custom instructions.
- **Settings applied at startup** in bootstrap; runtime changes via `EngineBridge` commands affect the running `Assistant` worker immediately.
- **Kokoro voice list** hardcoded to 16 verified voices from the actual model (5 `jf_*` Japanese, 11 `af_*` English). Stage 7.5 will make this dynamic via model inspection.
- **Device selectors** are placeholders (only "Default" listed). Real device enumeration will be added in Stage 7.5/8.
- **Privacy page wake toggle** mirrors Voice page toggle — both update the same setting via `EngineBridge`.

## What was built in Stage 8 (Optimization, testing, stability)

- **`app/core/timing.py`:** added `ProcessCpuSampler` (Windows `GetProcessTimes`, `psutil` fallback, no new dependency) and kept optional RAM sampling. `TimingEvent.cpu_percent` is an average percentage of one core for the turn.
- **`app/core/events.py` / `app/core/assistant.py`:** every streaming turn now samples CPU at start/end and emits it with the existing timing event; no engine strings leak into the Qt layer.
- **`app/interface/pages/activity_page.py`:** replaced demo values with live metric cards (`—` until the first turn), timestamped safe errors and generic service status. `performance.show_timings` hides/shows the cards; `EngineBridge.engine_status_snapshot()` supplies non-secret status only.
- **`app/interface/main_window.py` / `settings_page.py`:** bridge `timing`/`error_occurred`/service signals wire into Activity; settings emits `timings_visibility_changed` and `settings_changed`.
- **`app/core/config.py` / `bootstrap.py` / `main.py`:** conservative OMP/MKL/BLAS thread defaults before model imports; `torch.set_num_threads(2)` and one interop thread at startup; explicit env overrides still win. Whisper stays `int8`/`beam_size=1`; page fade stays 160 ms.
- **`scripts/profile_activity.py`:** offscreen/no-key UI profiler for 200 timing events, 50 errors and status refreshes; results recorded in `docs/TESTING.md`.
- **Tests:** `tests/unit/test_timing.py` (5 new), activity/setting smoke updates; `compileall -q app tests scripts` clean and full suite **298 passed**. Human mic/speaker/room-noise and failure-injection smoke remain recommended.

**Stage 8 gotchas:** `EngineBridge.get_setting()` has no default argument; use `None` → default in callers. Qt `isVisible()` is false for a hidden parent page, so tests use `isHidden()` for explicit visibility toggles. `ProcessCpuSampler` needs `GetProcessTimes` argtypes set on 64-bit Windows or it returns `None`.

## Open questions / notes for the user

- `GROQ_API_KEY` is now in the project `.env` (user-approved copy) and live
  Groq text/voice/barge-in checks with real models passed; no key action needed.
- Human checks still needed: speak to Voice mode with the real microphone
  (including wake word with real room noise) and compare barge-in on headphones
  (default recommendation) vs laptop speakers — does the assistant's own voice
  trigger wake/barge-in? Record findings in `TESTING.md`.
- Stage 3 identity note: `DEFAULT_SYSTEM_PROMPT` now opens with “You are
  Personal AI…” — keep that line when reworking prompts in later stages
  (response styles, memory injection), otherwise the model may call itself
  “ChatGPT”.
- The “Text only / Text + voice” reply-mode toggle and wake enable/phrase are
  session-only (reset on restart); wire them to the persistent settings store in
  Stage 7. Wake phrase catalog is built-in English only (Hey Jarvis default,
  Alexa, Hey Mycroft, Hey Rhasspy); another engine can replace it behind the
  `WakeWordEngine` seam (D-028).

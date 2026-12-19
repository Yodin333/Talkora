# Development Status

**Last updated:** 2026-12-19
**Current stage:** Stages 0–9 complete; **conversation persistence/recovery, continuous listening + configurable barge-in, distinct Stop/Mute/End Conversation controls, and Prompt 7 voice-mode/language/provider UI fixes** implemented and verified with automated tests (**320 passed** in 50.46s, `compileall` clean). Human mic/speaker/room-noise checks remain recommended.
**Pending user input:** none blocking. Human hardware checks still
recommended: speak to Voice mode with the real microphone, try the wake word
with real room noise, compare barge-in on headphones vs laptop speakers, and
do a real GUI smoke for Settings -> AI provider add/test/activate (see `TESTING.md`).
**Roadmap note (2026-12-18, D-027):** Stage 7 added custom instructions/reply
language and selectable Kokoro voices. Stage 7.5 Part A adds multi-provider
saved connections (Online/Local), DPAPI-encrypted API keys, model discovery,
connection tests, hot-switching and optional single-hop backup fallback.
Part B added a browsable/downloadable Argos translation model catalog.

### Major Updates (2026-12-19)

#### Conversation Persistence & Recovery
- **Auto-save messages/session state:** All user/assistant/partial/error messages now persist to SQLite via `HistoryStore` with proper CRUD (`add_message`, `update_message`, `delete_message`).
- **Restore last conversation on startup:** ChatPage calls `restore_last_conversation()` on startup, respecting `privacy.save_conversations`. If disabled, starts with empty chat.
- **Preserve DB message IDs:** UIMessage has optional `id` field; all store adapters implement `add_message`, `update_message`, `delete_message` returning/using DB IDs.
- **Error bubbles not sent as history:** Error messages display in UI but are removed from store and not included in provider history.
- **No auto-mic after recovery:** Mic never auto-activates without explicit user consent (wake word or Push to talk).

#### Continuous Listening + Configurable Barge-in
- **New setting:** `voice.barge_in` (bool, default `True`) persisted in `SettingsStore`, applied at startup via `Assistant.set_barge_in()`.
- **Behavior when disabled:** AI finishes speaking completely before listening again; no interruption possible during playback.
- **VoicePage & SettingsPage sync:** Both pages have barge-in toggle, changes persist and sync without recursion.

#### Distinct Voice Controls
- **Stop Speaking:** Stops playback only, keeps conversation active, composer stays busy until speech finishes.
- **Mute Microphone:** Temporarily disables input (Ctrl+M shortcut), closes mic, shows muted status.
- **End Conversation (NEW):** Distinct button that cancels pending operations, stops playback/closes microphone, resets VAD/detector, disables continuous listening, returns to wake detection if enabled or IDLE with Push-to-talk prompt. Clearly labeled "End conversation" with distinct icon, separate from Continuous Listening toggle and Stop Speaking.

#### Prompt 7 — Input Language & Reply Language
- **Input Language (Speech Recognition):** New setting `voice.input_language` (`auto`/`en`/`ja`/`ne`) passed to `SpeechToText.transcribe(audio, language=...)`. Auto = Whisper auto-detects.
- **Reply Language (AI Response):** Extended `ai.reply_language` options: `auto`/`en`/`ja`/`ne`/`custom`. Controls AI response language including spoken output.
- **Priority-aware prompt builder:** New `build_system_prompt_with_priority()` in `app/ai/prompts.py` with explicit priority:
  1. **Selected Reply Language** (highest) — if not `auto`/`custom`
  2. **Custom Instructions** — controls personality/tone/behavior/preferences
  3. **Reply Language Auto** (lowest) — respond naturally in detected input language
- **Custom Instructions never override explicit Reply Language:** e.g., "Always speak English" + Reply Language Japanese → Japanese.
- **Cross-language support:** Speaking English + receiving Japanese, or speaking Japanese + receiving English now works correctly.

#### Dynamic VoiceMode/Provider UI
- **VoicePage chips/meta now dynamic:** Input language, Output language, Voice name/speed, Current language/voice/speed all update from active settings and AI connection.
- **Sidebar/Activity/Waveform labels dynamic:** No more hardcoded "Groq", "Kokoro jf_alpha", "Local voice · Groq AI". Shows active AI provider/model from `ActiveConnectionInfo` and actual TTS engine/voice/speed/output language.
- **Reply language → appropriate voice:** English reply language uses English-capable Kokoro voice (`af_*`), Japanese uses `jf_*`. Nepali shown honestly as unsupported.
- **Removed stale references:** No more "Stage 3.5", "Local voice · Groq AI", "Speech and offline translation stay on this device. AI replies use Groq." unless accurately representing selected config.

#### Tests
**All 320 tests passing** (302 unit + 18 integration):
- Updated `test_ui_smoke.py` for dynamic sidebar, chat persistence behavior
- Updated `test_ui_translation.py` for dynamic sidebar
- Updated `test_assistant.py` FakeSTT for language param
- Updated `test_ui_engine_integration.py` for chat persistence behavior
- All existing assertions for continuous listening, barge-in, wake word, streaming, translation, memory, history, settings preserved

### Continuous listening verification (2026-12-19, committed)
- **Setting:** `voice.continuous_listen` (bool, default `False`) in `SettingsStore`, applied at startup in `bootstrap.py`, forwarded via `EngineBridge.set_continuous_listen()`, exposed on both `VoicePage` and `SettingsPage` (Voice section).
- **Behavior:** Wake-word-triggered turns stay in `LISTENING` (`"Continuous listening"`) across multiple turns without repeating the wake phrase; OFF returns to `awaiting_wake`; Push-to-talk always stays single-utterance with its timeout; mute closes the mic and prevents capture/follow-up (unmute resumes `awaiting_wake`); wake failure fallbacks remain intact; barge-in captures synchronously and resumes continuous listening; Stop Speaking cancels the active reply without ending the session; shutdown terminates worker/mic/wake/TTS cleanly.
- **Bug fixed (`app/core/assistant.py`, `_run_direct_listen`):** turning continuous listening OFF while active previously left a stale local `continuous=True` flag and `deadline=None`. Fixed to clear `continuous`/`detail`, restore the capture timeout when idle, and check `self._continuous_listen` after each turn.
- **Tests:** +20 new tests (`tests/unit/test_assistant_continuous_listen.py` 17, `tests/unit/test_ui_smoke.py` +1, `tests/integration/test_ui_engine_integration.py` +2). Full suite: **318 passed** in 55.77s (vs prior baselines 298 / 317); `compileall -q app tests` clean.
- **Persistence & cleanup (2026-12-19 follow-up):** toggling from either `VoicePage` or `SettingsPage` persists `voice.continuous_listen` once, syncs both pages silently without recursion, sends one bridge command, and restores on restart; removed duplicate `MainWindow` connection and unused `_on_settings_continuous_listen_changed`; fixed `voice_page.py` separator (`" ? continuous"` → `" · continuous"`).
- **Manual checks still needed:** real mic/speaker multi-turn continuous listening, room noise, echo/barge-in on headphones vs speakers. Only automated tests with fakes were run.

### Stage 8 — optimization, instrumentation, stability (complete)
- **Live Activity page:** `ActivityPage` now renders real `TimingEvent` data (first audio, STT, first token, text complete, total, RAM and CPU), starts with `—` before any turn, shows generic service status via `EngineBridge.engine_status_snapshot()`, and records bounded timestamped safe errors. `performance.show_timings` hides/shows the metric grid.
- **CPU instrumentation:** `ProcessCpuSampler` samples Windows process CPU time without a new dependency; `TimingEvent.cpu_percent` is emitted per turn. `scripts/profile_activity.py` measures UI overhead (0.010 ms/timing event, ~13 ms/50 errors, ~0.4 ms/status refresh, RAM ~79→81 MB, CPU sampler ~96% of one core during the tight offscreen loop).
- **CPU tuning:** conservative OMP/MKL/BLAS env defaults set before torch/Whisper imports, torch capped to 2 threads + 1 interop thread in bootstrap, explicit env overrides respected; Whisper remains CPU `int8`/`beam_size=1`; bounded 160 ms page fade and no idle animation timers retained.
- **Robustness/stability:** microphone/device failures, provider/network failures, TTS/playback errors, cancellation and idempotent shutdown remain covered by unit/integration tests; safe errors are now visible on Activity instead of only in chat.
- **Verification:** `compileall -q app tests scripts` clean; full `pytest -q` **298 passed** (offscreen Qt). Human mic/speaker/room-noise and failure-injection checks are documented in `TESTING.md` and still need the user at the laptop.

### Stage 7 — Settings & personalization (complete)
- **SettingsStore** (`app/core/settings.py`): PySide6-free persistent settings backed by `app_settings` SQLite table. 30+ settings with validation, defaults, sections (General, AI, Voice, Performance, Privacy). Thread-safe with in-memory cache, atomic multi-set, JSON import/export, section reset.
- **Bootstrap integration** (`app/core/bootstrap.py`): Creates `SettingsStore`, applies settings to engine at startup (VAD sensitivity, silence timeout, wake enabled/phrase, TTS voice/speed/lang, system prompt with custom instructions + reply language).
- **Assistant runtime settings**: `set_vad_sensitivity`, `set_silence_timeout`, `set_tts_voice`, `set_tts_speed`, `set_tts_lang`, `set_system_prompt` commands processed on worker thread.
- **EngineBridge**: Exposes `settings_store()`, `get_setting()`, `get_all_settings()`, `set_setting()`, `set_settings()`, `reset_settings_to_defaults()`, and runtime commands for voice/AI settings.
- **SettingsPage** (`app/interface/pages/settings_page.py`): Complete rewrite with 5 sections, all controls wired to persistent store:
  - General: theme (dark/light), startup page, app language, notifications
  - AI: provider (Groq/custom), Groq model, custom base URL/model/key, response style, max tokens, custom instructions, reply language (auto/en/ja/ne/custom)
  - Voice: mic/speaker device placeholders, 16 Kokoro voices (verified), speed (0.25-4.0x), language (j/a), VAD sensitivity, silence timeout, wake enabled/phrase, mute on start
  - Performance: Whisper model (tiny/base/small/medium), timing display, debug logging
  - Privacy: memory toggle, save conversations, auto-delete (never/7/30/90 days), delete all history, mic/wake status, API key handling note
- **System prompt injection**: Custom instructions appended after mandatory "You are Personal AI…" identity line (D-022); reply-language preset (auto/en/ja/ne/custom) adds explicit instruction.
- **Tests**: All 266 tests pass; existing UI/integration tests work with real settings store.

### Stage 6 — Memory (complete)
- **SQLite database** (`app/storage/database.py`): WAL mode, foreign keys, schema versioning at `%LOCALAPPDATA%\PersonalAI\personal_ai.db`. Tables: `conversations`, `messages`, `memories`, `app_settings`, `schema_version`.
- **HistoryStore** (`app/storage/history.py`): Conversation/message CRUD, search (LIKE), soft/hard delete, restore, provider-format history for context window.
- **MemoryStore** (`app/storage/memory.py`): Personal memory CRUD + enabled toggle (persisted in `app_settings`), separate from history.
- **Unified StoreInterface** (`app/interface/stores.py`): Protocol + `MockStoreAdapter`, `RealHistoryStoreAdapter`, `RealMemoryStoreAdapter`, `CombinedStoreAdapter` with Qt signals for reactive UI.
- **UI integration**: `MainWindow` → `CombinedStoreAdapter` → `HistoryPage`, `MemoryPage`, `ChatPage`, `SettingsPage` all wired to real stores. `EngineBridge` exposes stores.
- **Bootstrap**: `create_assistant()` creates DB/stores, attaches to Assistant, default history provider reads most recent conversation, and `memory_provider=memory_store.get_all_memories_text` injects enabled personal memories into the system prompt on each turn (`format_system_prompt` / `build_messages` in `app/ai/prompts.py`).
- **Tests**: All 272 tests pass (including memory prompt injection, UI/Settings toggle sync, and starting on a new chat). No automatic memory extraction — personal memories added explicitly by user.
- **Model handling:** shared `melspectrogram.onnx`, `embedding_model.onnx` + selected phrase model (~3.6 MB total) download lazily/once into `<data_dir>/wakeword/models` (atomic `.part` + replace, 30 s timeout, size check, safe `WakeWordError`). Scoring is 100% local — wake-wait audio is never sent to STT/provider/network. 16 kHz mic chunks (float32) are scaled to int16 PCM-range and buffered to 1280-sample (80 ms) frames; threshold 0.5, 2-frame patience, 1.5 s cooldown, model reset.
- **Orchestrator (`Assistant`):** `wake`/`wake_enabled`/`wake_phrase` constructor options + `set_wake_word_enabled`, `set_wake_phrase`, `push_to_talk`; wake wait state `AWAITING_WAKE`; chunks while waiting feed **only** the wake engine (VAD/STT run only after detection); detected phrase opens normal capture (8 s timeout) → one turn → back to wake wait. Wake off/muted/unavailable keeps mic closed; Push to talk captures one utterance; mid-capture wake-off closes mic; shutdown resets/closes engine + mic. `wake=None` keeps legacy direct-listen path for existing tests/fakes.
- **UI:** live mic status pill (`Microphone active / muted / off` from `MicStatusChanged`) plus wake toggle, phrase selector, Push to talk button and detection feedback on Voice page; matching wake toggle/phrase + live mic status in Settings Voice/Privacy. New events `WakeWordDetected`, `WakeStateChanged`, `MicStatusChanged`; state key `awaiting_wake` added to `VOICE_STATES`; all through `EngineBridge` queued signals/commands (UI never imports wake/audio libs).
- **Measurements (2026-12-18, `scripts/measure_wakeword.py`, this laptop CPU):** 60 s low-noise audio as app chunks → **8.9 ms/frame wall / 8.65 ms/frame CPU**, ~**10.8% of one core** at real time (realtime factor 0.111; 97% of one core when fed as fast as possible), 0 quiet-noise detections; ONNX load ~5.1–8.6 s across runs. Synthetic Kokoro TTS clips: **0 false activations on 6 negative clips (17.1 s en/ja speech; max score 0.000)**; **2/2 positive "Hey Jarvis" clips detected** (scores 0.999/0.998). Run via `scripts/measure_wakeword.py --models-dir <dir> --clips-dir <dir> --positive-clip <wav> --seconds 60`.
- **Verification (2026-12-18):** **266 pytest passed** (+26 tests: `test_wake_word.py` 12, `test_assistant_wake.py` 11, UI smoke +2, UI↔engine integration +1) + `compileall` clean. Human microphone room-noise false-wake check and speaker echo check still pending (synthetic measurements only); no echo cancellation, headphones recommended. Also stabilized a pre-existing translation copy-feedback test race (`test_copy_feedback_and_theme_switch_updates_icons` now stops its 1.2 s timer before the slow offscreen theme re-polish) — no product change.

### Stage 4 — Streaming pipeline (complete)
- **Groq streaming:** `GroqProvider.stream_chat()` uses `stream=True`, yields content deltas, checks `cancel_event` before/between/after chunks, closes the stream in `finally`, maps errors to typed `ProviderError` subclasses and rejects empty responses. `ChatProvider.stream_chat()` is a non-abstract generator defaulting to `complete()` for legacy fakes.
- **Sentence buffer (`app/ai/streaming.py`):** `SentenceBuffer`/`split_sentences` split incrementally on Japanese (`。！？`), English (`.?!…`, look-ahead, decimals/abbreviations/initials protected), Nepali (`।॥`) punctuation, closing quotes attached, newline splits, `max_chars=220` fallback.
- **Streaming turn (`app/core/assistant.py`):** provider deltas → `ReplyDelta` events; sentences → bounded queue (8) → Kokoro helper thread (request ids via existing `TTSManager` cancel protocol) → bounded audio queue (4) → ordered non-overlapping playback starting before the reply finishes. Per-turn monotonic `turn_id` and `_TurnCancel`; Stop/barge-in/session end clean up current + queued WAVs so stale audio never plays. Typed replies text-only by default; `speak=True` plays without mic/barge-in.
- **Timings (`app/core/timing.py`, `TimingEvent`):** capture, STT, first token, text completion, first audio, total, RAM (Windows `K32GetProcessMemoryInfo`, optional psutil), `cancelled`; forwarded via `EngineBridge.timing`.
- **Errors:** provider error mid-stream reports `ErrorOccurred` before `ReplyFinished`, cleans audio, ERROR for `error_display_s`; TTS/playback errors keep completed text and clean up. UI appends streamed deltas in `ChatPage`.
- **Verification (2026-12-17/18):** **240 pytest passed** (+22 new tests: `test_streaming.py`, provider streaming cases, `test_assistant_streaming.py`, UI delta append, integration streamed reply + timing) + `compileall` clean. Live Groq streaming smoke: 9 deltas, first token 1.84 s, 2 sentences; no key/secrets printed.

### Stage 3.5 — Offline English ↔ Japanese translation (complete)
- **Engine:** `argostranslate==1.11.0`, English ↔ Japanese only (Nepali and other scripts rejected explicitly; Kanji-only auto-detect prompts manual 日本語 selection).
- **Storage & lazy init:** `<data_dir>/translation/` (`argos-data`, `argos-config`, `argos-cache`, `staging`); filesystem metadata status without importing Argos; streamed `.argosmodel` install with progress/cancel and archive cleanup; remove clears Argos caches + GC. Stanza sentencizer forced offline (`DownloadMethod.NONE`) with a deterministic punctuation SBD fallback (`_split_sentences_offline`) when Stanza 1.11.1 cannot load the older checkpoints bundled inside Argos v1.1 packages offline.
- **Code separation:** PySide6-free `app/translation/{errors.py, language_detector.py, translator.py, translation_manager.py}`; `TranslationPage` + `EngineBridge` forwarding only. Single shared `TTSManager` + `AudioManager` created in `bootstrap` and shared by `Assistant` and `TranslationManager` with cross-feature speech preemption.
- **Text-first & click-only speech:** results arrive as text with no autoplay; speaker button generates/replays speech (`jf_alpha` / `lang='j'` for Japanese, `af_heart` / `lang='a'` for English), shows loading/playing state, stops when leaving the page, and discards cache on Clear or new translation.
- **Verification (2026-12-17):** **218 pytest passed** (+108 new tests) + `compileall` clean; real offline verification with both official v1.1 models installed in `%LOCALAPPDATA%\PersonalAI\translation` and network sockets blocked passed (`en→ja` 5.25 s cold, `ja→en` 0.62 s warm; `jf_alpha` 3.65 s audio in 68.33 s cold worker, 0.016 s cache replay; `af_heart` 2.10 s audio in 11.86 s; Groq/Assistant untouched, zero leftover WAVs).

### Stage 7.5 Part A ? AI provider & connection management (committed, verified)
- **Provider-agnostic backend:** `ChatProvider` now exposes capabilities/model discovery/test/close; adapters include OpenAI-compatible (`httpx`, SSE streaming), Ollama, Google Gemini, Cohere v2, and Cloudflare Workers AI. `ProviderSpec` catalog separates Online and Local providers; `factory.py` builds providers from saved `ConnectionConfig`.
- **Runtime:** `ActiveConnectionManager` + `UnifiedAIService` support hot-swapping the active connection and an optional single-hop backup fallback (disabled by default). Fallback usage is surfaced as a safe event/notice.
- **Secure persistence:** `app/storage/secrets.py` encrypts API keys with Windows DPAPI (CurrentUser). `app/storage/connections.py` stores connections in SQLite schema v2 (`ai_connections`) with active/fallback selection and last test status. Legacy Groq/custom env/settings are migrated once.
- **Settings UI:** Settings ? AI has separate Online APIs / Local APIs sections, saved-connection cards, Add/Edit dialog (dynamic fields, model refresh/manual entry, Test Connection), Activate/Delete, and optional Backup fallback controls. Privacy note reflects DPAPI key storage.
- **Bridge/core wiring:** `EngineBridge` exposes async connection CRUD/test/discovery/activate/fallback; bootstrap wires DB/store/manager/service; assistant closes active provider on shutdown. Forbidden engine strings remain absent from `app/interface/main_window.py` and `app/interface/bridge.py`.
- **Verification:** `.env\Scripts\python.exe -m compileall -q app tests` passed; `pytest -q` passed (**288 passed**). Real GUI/network provider smoke still recommended.

## Summary

Personal AI now runs a **sentence-level streaming text + voice engine** behind the
PySide6 desktop UI:

- **Chat page** sends text through `EngineBridge` → `Assistant` → Groq
  (`openai/gpt-oss-20b`) and renders streamed deltas, errors, Stop and Retry
  from real engine events. Typed replies are **text only by default**; the composer toggle
  “Text only / Text + voice” makes the engine also speak the reply with Kokoro
  after the text is final (Stop cancels speech; the microphone is never opened
  for typed replies).
- **Voice mode page** starts a live voice session with local wake-word waiting
  (**Stage 5**, Hey Jarvis default / selectable built-in phrases, or Push to
  talk fallback): real microphone capture → local openWakeWord ONNX wake engine
  while waiting → only after detection Silero VAD → Faster-Whisper `base` (CPU
  int8, language auto-detect) → Groq → Kokoro `jf_alpha` worker (24 kHz) →
  speaker playback, with **voice barge-in** (stop playback, capture the complete
  new utterance), Stop speaking / Mute microphone / Try again, live mic
  indicator and wake enable/phrase controls. Voice utterances and replies appear
  in the Chat timeline.
- Without a key, Voice mode shows a clear ERROR state with “Try again” and the
  app still works (text send shows the error in a bubble).

No pages use synthetic data now: **Activity** shows live timing/error/status
events, **History and Memory** use real SQLite storage, and **Settings** is
persistent (Stages 6–8 complete). Only the speaker/microphone device selectors
remain simple placeholders; real room-noise/hardware feel checks are documented
as manual smoke rather than automated claims.

## What exists

| Area | State |
|---|---|
| Git repository (`main`) | Stage 0+1 `e956ce8`; Stage 2 `e96bbaa`; fade fix `6aa8194`; Stage 3 `96bfbd5`; identity fix + live-test docs `1c4c4b3`; reply-mode follow-up `2eb5186`; Stage 3.5 WIP `65b18aa`; Stage 3.5 completed on top |
| `main.py` | Launches the desktop app via `app.interface.main_window.run()` |
| `app/core/config.py` | `AppPaths`, `default_data_dir`, `get_paths`, `load_env`, `translation_dir` (`<data_dir>/translation`), `wakeword_dir` / `wakeword_models_dir` (`<data_dir>/wakeword/models`) |
| `app/core/events.py` | `AssistantState` (11 states incl. `awaiting_wake`), `StateChanged`, `UserUtterance`, `ReplyStarted`, `ReplyDelta`, `ReplyFinished`, `ErrorOccurred`, `TimingEvent`, `WakeWordDetected`, `WakeStateChanged`, `MicStatusChanged` |
| `app/core/assistant.py` | `Assistant` orchestrator: worker thread + bounded command queue, text/voice streaming turns, `send_text/regenerate(..., speak=False)` spoken typed replies (no mic; Stop/errors handled), `warmup_tts`, `attach_translation` + `stop_speech_if_active` preemption, barge-in, errors, mute, restart/stop, warmup, shutdown; Stage 5 wake wait/push-to-talk (`set_wake_word_enabled`, `set_wake_phrase`, `push_to_talk`, 8 s capture/PTT timeouts, mic status); Stage 7 runtime settings (`set_vad_sensitivity`, `set_silence_timeout`, `set_tts_voice`, `set_tts_speed`, `set_tts_lang`, `set_system_prompt`) |
| `app/core/bootstrap.py` | `create_assistant()` wires real `AudioManager`, `SileroVadModel`, `SpeechToText`, `TTSManager`, `GroqProvider`, injects `OpenWakeWordEngine(paths.wakeword_models_dir)` (wake enabled, default phrase), and attaches `TranslationManager(ArgosTranslator(paths.translation_dir), ...)` sharing `AudioManager` + `TTSManager`; Stage 6 DB/history/memory; Stage 7 `SettingsStore` with startup application |
| `app/core/settings.py` | `SettingsStore` (validated persistent settings in `app_settings` table), `SettingSpec` (key, default, validator, description), `create_settings_store`; 30+ settings across General, AI, Voice, Performance, Privacy; thread-safe cache, atomic multi-set, JSON import/export, section reset; `_build_system_prompt` injects custom instructions + reply language after identity line (D-022) |
| `app/translation/` | PySide6-free offline translation: `errors.py`, `language_detector.py` (en/ja script detection), `translator.py` (`ArgosTranslator`, lazy init, `<data_dir>/translation`, offline SBD fallback, streamed install/cancel/remove), `translation_manager.py` (worker thread, text-first events, click-only speech + replay cache, cross-feature preemption) |
| `app/ai/prompts.py` | Default system prompt (“You are Personal AI…” — Japanese-first, short replies), `build_messages`, `clean_history` |
| `app/ai/providers/` | `ChatProvider` ABC + typed `ProviderError`s (`base.py`); `GroqProvider` with env key, `complete()`, error mapping (`groq_provider.py`) |
| `app/voice/errors.py` | `VoiceError`, `AudioError`, `MicrophoneError`, `PlaybackError`, `SpeechToTextError`, `TTSError`, `TTSCancelled`, `WakeWordError` |
| `app/voice/wake_word.py` | PySide6-free local wake engine: `WakeWordEngine` protocol, `OpenWakeWordEngine` (ONNX from openWakeWord 0.6.0, lazy one-time atomic model download, int16 frame buffering, threshold 0.5 / 2-frame patience / 1.5 s cooldown, reset/close), `WakeDetection`, `WakePhrase`, `WAKE_PHRASES` (Hey Jarvis default, Alexa, Hey Mycroft, Hey Rhasspy), `get_wake_phrase`, `wake_phrase_choices` |
| `app/storage/database.py` | `Database` (SQLite, WAL, FK, migrations), `DatabaseError`, `create_database`, `create_test_database`, schema version table |
| `app/storage/history.py` | `Conversation`, `Message`, `HistoryStore` (CRUD, search, soft/hard delete, restore, provider-format history), `create_history_store` |
| `app/storage/memory.py` | `Memory`, `MemoryStore` (CRUD, enabled toggle in `app_settings`), `create_memory_store` |
| `app/storage/__init__.py` | Public exports for database, history, memory stores |
| `app/voice/microphone.py` | `MicrophoneStream` (16 kHz mono float32, 512-frame blocks, bounded drop-oldest queue), device listing |
| `app/voice/vad.py` | `VadConfig`, `DetectionSignal`, `SpeechDetector` (threshold 0.5, 0.7 s silence, 0.4 s min speech, 8-chunk pre-roll, reset-safe), `SileroVadModel` |
| `app/voice/speech_to_text.py` | `SpeechToText` Faster-Whisper singleton (`base`, CPU, int8, beam 1, no VAD filter, no previous-text conditioning), `TranscriptionResult` |
| `app/voice/text_to_speech.py` | `TTSManager` for persistent worker subprocess: request ids, cooperative cancel, late-file cleanup, crash restart, `shutdown` |
| `app/voice/tts_worker.py` | Ported Kokoro worker (`KPipeline(lang_code='j')` + lazy `'a'`/`'j'` cache, `jf_alpha`/`af_heart`, speed 1.0, 24 kHz, `split_pattern=r'\n+'`), JSON-line protocol, stdout reserved |
| `app/voice/audio_manager.py` | `AudioManager` single owner: input open/close/flush/read, `play_file`/`play_audio`, `stop_playback`, `is_playing`, device setters, `close`; `SoundDevicePlayback` |
| `app/interface/bridge.py` | `EngineBridge(QObject)`: queued signals from Assistant & TranslationManager events, command forwarding (`send_text`/`regenerate` with `speak`, `warmup_tts`, translation/speech/model commands, `set_wake_word_enabled`, `set_wake_phrase`, `push_to_talk`, `set_vad_sensitivity`, `set_silence_timeout`, `set_tts_voice`, `set_tts_speed`, `set_tts_lang`, `set_system_prompt`), wake/mic signals (`wake_state_changed`, `wake_detected`, `mic_status_changed`), `wake_phrase_choices()` static, thread-safe history snapshot; Stage 6 `history_store()`, `memory_store()`; Stage 7 `settings_store()`, `get_setting()`, `get_all_settings()`, `set_setting()`, `set_settings()`, `reset_settings_to_defaults()` |
| `app/interface/pages/chat_page.py` | Live chat: `send_text`, `regenerate` (with `speak` flag), streaming-ready reply handlers, composer busy through spoken replies (`on_engine_state`), error bubbles (display-only), Stop, Retry, voice utterances in timeline |
| `app/interface/pages/voice_page.py` | Live states only incl. `awaiting_wake` (preview grid removed), Stop speaking (thinking/generating_speech/speaking), Try again (error/offline), Mute (Ctrl+M), live mic status pill (`set_mic_status`), wake toggle + phrase selector (`EngineBridge.wake_phrase_choices()`) + Push to talk for manual fallback, wake detection tooltip feedback, Switch to chat |
| `app/interface/pages/translation_page.py` | Offline `TranslationPage`: Auto-detect/English/日本語 selectors, Swap, char counter + Ctrl+Enter, Clear/Translate, selectable result, Copy with feedback, click-only Speak/replay with loading/playing status, Offline models install/cancel/remove UI |
| `app/interface/pages/settings_page.py` | Full Settings UI (Stage 7): 5 sections (General, AI, Voice, Performance, Privacy) all wired to persistent `SettingsStore`; theme, startup page, app language, notifications; AI provider/model/custom, response style, max tokens, custom instructions, reply language; 16 verified Kokoro voices, speed, TTS lang, VAD sensitivity, silence timeout, wake enabled/phrase, mute on start; Whisper model, timing display, debug logging; memory toggle, save conversations, auto-delete, delete all history, mic/wake status, API key note; syncs with `EngineBridge` for live runtime changes |
| `app/interface/main_window.py` | `MainWindow(theme, store=None, bridge=...)`; starts/stops session entering/leaving Voice page; stops translation speech when leaving Translation page; wires Voice/Settings wake & push-to-talk controls to bridge commands and wake/mic signals back to both pages; toggle-on triggers `bridge.warmup_tts()`; `state_changed` also forwarded to ChatPage; `shutdown()` on close; `run()` builds real engine via lazy bootstrap import |
| `app/interface/components/` | `ChatComposer` reply-mode toggle “Text only / Text + voice” (default text-only, disabled while busy) with `volume-2` icon; `Sidebar` entry `"translation"` (`languages` icon, `Ctrl+3`), footer updated to offline translation + `v0.1.0 · Stage 3.5 offline translation`; `TopBar` “Chat & voice live” |
| `app/interface/themes/`, `icons.py`, `mock_data.py`, other pages | `styles.py` adds translation panels/progress/notice QSS; `assets/icons/` now 31 SVGs (+`languages`, `arrow-left-right`, `download`); History/Memory use real stores and Activity uses live timing/error/status events |
| `tests/unit/` | `test_config.py` (7), `test_ai_provider.py` (9), `test_voice_input.py` (10), `test_tts_manager.py` (6), `test_speech_to_text.py` (5), `test_assistant.py` (37), `test_ui_smoke.py` (37), `test_translation_language_detector.py` (26), `test_translation_translator.py` (23), `test_translation_manager.py` (33), `test_ui_translation.py` (17), `test_wake_word.py` (12), `test_assistant_wake.py` (11) — storage integration covered by UI/integration tests |
| `tests/integration/` | `test_ui_engine_integration.py` (14: 6 chat/voice + 6 translation/preemption + 1 Stage 5 wake UI path + 1 Stage 6 storage path) — real MainWindow + EngineBridge + Assistant + TranslationManager with fakes |
| `.env` | Local only (git-ignored, never committed). Do not copy secrets from the prototypes or print/log their values; only `.env.example` is tracked |
| Original prototypes | Untouched (read-only references) |

## Stage 3 — what works

- **Text chat:** Enter/send → user bubble → `ReplyStarted` (hidden placeholder)
  → `ReplyDelta(full reply)` → `ReplyFinished` → assistant bubble + Retry +
  history sync to the bridge. Multi-turn history is passed to the provider
  (system prompt + trimmed history + new user message).
- **Reply mode (Text only / Text + voice):** composer toggle defaults to Text
  only (no TTS, no mic — unchanged). With Text + voice, the text reply is
  finalized first, then GENERATING_SPEECH → Kokoro synthesis → SPEAKING → IDLE
  (or LISTENING inside a voice session); the composer stays busy with Stop
  until speech ends. Stop cancels synthesis or playback (INTERRUPTED → IDLE,
  temp WAV deleted); TTS/playback errors show ERROR for 2 s → IDLE. Switching
  the toggle on calls `warmup_tts()` (starts only the speech worker). Retry
  uses the current toggle. The choice lasts for the app session (persisting it
  is Stage 7).
- **Stop / Retry / errors:** Stop sends `stop_response`; the engine emits
  `ReplyFinished("", True)` (empty placeholder removed) or keeps partial text.
  Errors show in a display-only bubble (not included in history) with Retry
  calling `regenerate(history)`. New conversation / loading another
  conversation cancels an in-flight reply silently.
- **Voice mode:** entering the page starts the session; the engine warms VAD →
  Whisper → Kokoro worker in a background thread, opens the microphone and shows
  LISTENING. Speech → SPEECH_DETECTED → TRANSCRIBING → THINKING →
  GENERATING_SPEECH → SPEAKING → LISTENING.
- **Barge-in:** speech during playback stops playback immediately, shows
  INTERRUPTED, captures the full new utterance and processes it as the next
  turn (speaks the new reply, continues listening).
- **Stop speaking:** works during thinking (cancels the reply), during speech
  generation (cancels TTS, deletes late WAV) and during playback (stops audio,
  INTERRUPTED ~0.5 s, LISTENING). Voice session stays alive.
- **Errors:** provider/STT/TTS errors → ERROR state for 2 s → LISTENING (voice)
  or IDLE (text). Missing API key or microphone failure → ERROR held (no mic)
  until “Try again”/restart or leaving the page. Error messages are user-safe
  typed messages.
- **Mute:** button or Ctrl+M closes the microphone, state LISTENING with detail
  “Microphone muted”; unmuting reopens, flushes stale audio and resets
  VAD/detector.
- **Shutdown:** leaving Voice mode stops the session and releases the mic
  (state IDLE); closing the window joins the worker thread, shuts down the
  Kokoro worker and closes audio.

## Verification (Stage 3, 2026-12-17)

- `.\venv\Scripts\python.exe -m pytest -q` → **110 passed** (104 unit + 6
  integration, 15 added for reply mode), headless
  `QT_QPA_PLATFORM=offscreen`; details in `TESTING.md`.
- **Real-engine/device smoke (manual scripts):**
  - Silero loaded (8.9 s fresh process incl. torch import); silence P 0.011–0.027.
  - Kokoro worker via `TTSManager`: 「こんにちは、今日はいい天気ですね。」 →
    3.05 s of 24 kHz audio; first request 36.9 s incl. one-time pipeline load
    (26–43 s across runs), follow-up 2.65 s audio in 4.0 s; clean shutdown.
  - Whisper: Kokoro WAVs transcribed as 「こんにちは、今日はいい天気ですね。」
    (`ja`, p=0.99, 3.7 s) and 「私はイエアシスタントです。」 (`ja`, p=0.99) —
    real TTS→STT round trip works.
  - Real microphone: default device opened in 0.53 s, 40 chunks read, quiet-room
    RMS 0.0012; real playback: 1.80 s WAV played in 2.08 s.
  - Real bootstrap + UI offscreen with no `.env`: Voice mode ERROR detail =
    exact missing-key message, mic not opened, “Try again” visible; back to chat
    → IDLE; text send → error bubble, history clean; close → worker/TTS stopped.
  - `main.py` launched offscreen and stayed alive 6 s.
- **Live Groq + live voice pipeline (real `.env`, real models, 2026-12-17):**
  - Text chat through offscreen `MainWindow` → `EngineBridge` → `Assistant`:
    Japanese turn 1 in 8.11 s (cold), English follow-up using history in 0.61 s.
    First reply called itself “ChatGPT”, so the system prompt now starts “You
    are Personal AI, …” (D-022); re-run replied 「私はPersonal AIです、あなたの
    音声アシスタントとしてお手伝いします。」 in 1.74 s.
  - Voice loop with real Silero + Whisper + Groq + Kokoro worker (fake mic fed
    real Kokoro-synthesized speech, fake playback): `listening` →
    `speech_detected` → `transcribing` → transcript (`ja`) → `thinking` →
    reply → `generating_speech` → `speaking` → `listening`; clean shutdown, no
    leftover WAVs. First reply TTS ≈ 16–17 s (Kokoro pipeline load), warm ≈ 9.6 s
    for a two-sentence reply; Whisper ≈ 2–3.7 s per clip; Groq ≈ 0.4–1.5 s.
  - Barge-in with real models: second Kokoro-synthesized question pushed during
    playback → playback stopped, `interrupted`, complete new utterance
    transcribed → English reply spoken → `listening`.
- **Live real-model text+voice typed-reply smoke (2026-12-17):** real Groq +
  real Kokoro through `create_assistant()` with guarded fake playback (timer,
  no audible output) and a mic factory that raises if opened: `warmup_tts`
  worker alive in 0.02 s; 「自己紹介を1文でお願いします。」 → reply
  「私はPersonal AIで、あなたの質問や相談に対して日本語でサポートいたします。」;
  `ReplyFinished` 1.77 s, `speaking` 27.47 s (cold Kokoro pipeline load), real
  audio 7.22 s → `idle`; second turn stopped while speaking → `interrupted`
  0.02 s → `idle`; no leftover WAVs, mic never opened, clean shutdown.
- **Not yet verified (human hardware):** a person speaking into the real
  microphone in the GUI with real audible playback, and barge-in on laptop
  speakers vs headphones (echo/noise notes in `TESTING.md`).

## Known issues / limitations

- **Human hardware checks pending:** live Groq text, real-model voice loop and
  synthetic-audio barge-in passed, and wake detection passed on synthetic TTS
  clips and quiet noise, but a person speaking into the real microphone in the
  GUI, real room-noise false-wake behaviour, and barge-in echo on laptop
  speakers vs headphones have not been recorded yet. The `.env` key came from
  the prototype with explicit user approval; never print/commit `.env`.
- **Wake word built-in English only:** openWakeWord 0.6.0 ships the four
  catalog phrases (Hey Jarvis default, Alexa, Hey Mycroft, Hey Rhasspy); custom
  Japanese/Nepali phrases need a different backend/training (swap behind
  `WakeWordEngine`). First wake use downloads ~3.6 MB ONNX models and needs
  internet once; until then wake is unavailable and Push to talk fallback
  works with a safe error message. Wake measurements used synthetic clips and
  quiet noise, not a human microphone test.
- **Wake preference is session-only:** wake enable/phrase reset to default on
  app restart (persistent settings Stage 7). `warmup` loads wake models in
  the background when the first voice session starts; first load ~5–9 s.
- **No echo cancellation:** on open speakers the assistant's own voice may
  trigger barge-in and/or the wake word once listening resumes; headphones are
  the supported default. Needs the manual test and possibly tuning in Stage
  7/8.
- **Reply mode is session-only:** the Text only / Text + voice toggle resets to
  Text only on restart (persisted settings are Stage 7); first spoken audio on
  a cold speech worker is still delayed by Kokoro pipeline loading.
- **Synthetic-measurement limits:** CPU measured with app-shaped chunks on
  this laptop CPU; ONNX load ranged ~5.1–8.6 s across runs. Real-time wake
  monitoring is ~10.8% of one core, but a long-running field test on the
  user's laptop battery/room is still recommended.
- **Voice history language:** Whisper auto-detects language; the system prompt
  asks for short Japanese-default replies and the model switches to English
  when the user does (verified live for Japanese and English; Nepali not yet
  tested live).
- **No pages use synthetic data now:** Activity shows live timing/error/status
  events, History and Memory use real SQLite storage, and Settings is persistent
  (Stages 6–8 complete). Only the speaker/microphone device selectors remain
  simple placeholders; real room-noise/hardware feel checks are documented as
  manual smoke rather than automated claims.
- **Theme switch cost** ~0.7 s (whole-app QSS re-polish), unchanged.
- **Offscreen Qt** has no system fonts here — visual checks need `windows`
  platform; UI tests assert state only.
- **PowerShell piping gotcha:** Japanese piped into `python -` is mangled to
  `?` unless `$OutputEncoding = [System.Text.UTF8Encoding]::new($false)`.
- `venv/` is ~2.25 GB; folder name contains a space — quote paths.

## What is NOT started

- No new implementation stages are started.
- Planned (not implemented): FastAPI web backend + web frontend reusing the existing PySide6-free core (contract documented in `docs/FASTAPI_CONTRACT.md`).
- Remaining verification: real human microphone/room-noise/speaker-echo checks and restart/persistence GUI smoke for the uncommitted 2026-12-19 changes.

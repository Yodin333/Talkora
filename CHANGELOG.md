# Changelog

All notable changes to Personal AI are recorded here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/).

## [2026-12-19] — Major Release: Persistence, Barge-in, End Conversation, Prompt 7

### Added
- **Conversation persistence & recovery:** SQLite-backed `HistoryStore` with full message CRUD (`add_message`, `update_message`, `delete_message`, `get_message`, `get_messages`). ChatPage restores last conversation on startup (respects `privacy.save_conversations`), preserves DB message IDs, error bubbles display but not sent as history, no auto-mic activation after recovery.
- **Configurable barge-in:** New `voice.barge_in` setting (default `True`), persisted and applied at startup. When disabled, AI finishes speech completely before listening again.
- **Distinct voice controls:** "Stop Speaking" (playback only), "Mute Microphone" (temporary, Ctrl+M), and new "End Conversation" (cancels pending ops, stops playback/closes mic, resets VAD/detector, disables continuous listening, returns to wake detection or IDLE with PTT prompt). Clearly separated in VoicePage UI.
- **Prompt 7 — Input/Reply Language:**
  - New `voice.input_language` (`auto`/`en`/`ja`/`ne`) passed to `SpeechToText.transcribe()`.
  - Extended `ai.reply_language` (`auto`/`en`/`ja`/`ne`/`custom`) controls AI response language.
  - Priority-aware system prompt builder (`build_system_prompt_with_priority`): 1) Explicit Reply Language (highest), 2) Custom Instructions, 3) Auto-detect (lowest). Custom Instructions never override explicit Reply Language.
  - Cross-language support: speak English → receive Japanese, or speak Japanese → receive English.
- **Dynamic VoiceMode/Provider UI:** VoicePage chips/meta (Input/Output language, Voice name/speed, Current language/voice) update from active settings and AI connection. Sidebar/Activity/Waveform show active AI provider/model and actual TTS engine/voice/speed/lang. Reply language maps to appropriate Kokoro voice (`af_*` for English, `jf_*` for Japanese). Nepali shown honestly unsupported. Removed stale "Groq", "Kokoro jf_alpha", "Local voice · Groq AI", "Stage 3.5" hardcoded labels.

### Changed
- `HistoryStore.update_message()` added; `UIMessage.id` field added; all store adapters implement message CRUD.
- `SpeechToText.transcribe(audio, language=None)` optional language parameter.
- `EngineBridge` exposes `end_conversation()`, `set_barge_in()`, `set_input_language()`, `engine_status_snapshot()` includes `ai_provider`/`ai_model`/`tts_lang`, `settings_changed` signal.
- `MainWindow` honors `general.startup_page`, calls `chat.restore_last_conversation()`, wires new controls, sidebar dynamic status from bridge.

### Fixed
- MockStore message ID ordering bug (factory function used positional args for dataclass with `id` first).
- VoicePage theme change crash from missing "end" icon (now uses "x" icon).
- ChatPage persistence behavior tests updated to match new restore-on-startup behavior.

### Tests
**All 320 tests passing** (302 unit + 18 integration).

## [Unreleased]

### Added / changed (2026-12-19, uncommitted)
- Conversation persistence/recovery: chat messages persist to SQLite (with DB IDs), and ChatPage restores the last conversation on startup when `privacy.save_conversations` is enabled.
- Continuous listening mode (`voice.continuous_listen`, default off): after a wake-word turn, the assistant can keep listening for follow-up utterances without repeating the wake phrase.
- Configurable barge-in (`voice.barge_in`, default on): when off, the assistant finishes speaking before listening resumes.
- Distinct voice controls: **Stop Speaking** (playback only), **Mute Microphone** (input only, Ctrl+M), **End Conversation** (stop/cancel/reset and return to wake/idle).
- Prompt 7 fixes: priority-aware system prompt (`build_system_prompt_with_priority`), wired input-language/reply-language settings, and dynamic Voice/Settings labels for active provider/model/voice.
- Documentation refresh: README rewritten as public-facing doc; internal docs updated for 320-test baseline and current feature set.

### Verification
- `compileall -q app tests` clean.
- `pytest -q` (offscreen): **320 passed**.
- Human mic/speaker/room-noise and restart-persistence smoke still recommended.

### Added / Changed - 2026-12-18 (Stage 8 — optimization, instrumentation, stability)

- **Activity page live metrics:** replaced demo/sample values with real `TimingEvent` data (first audio, STT, first token, text complete, total, RAM and per-turn CPU) and timestamped safe error log.
- **Settings → Performance visibility toggle:** `performance.show_timings` now hides/shows the Activity metric grid; service status comes from a generic bridge snapshot with no credentials/endpoints exposed.
- **Recent errors card:** bounded timestamped safe error log replaces static text.
- **CPU tuning:** conservative OpenMP/MKL/BLAS env defaults (`configure_cpu_environment()`) set before model imports; `torch.set_num_threads(2)` + one interop thread in bootstrap; explicit env overrides respected; Whisper stays `int8`/`beam_size=1`; bounded 160 ms page fade retained.
- **Robustness/stability:** microphone/device, provider/network, TTS/playback, cancellation and idempotent shutdown paths retained by existing tests; safe errors now visible in-app.
- **Profiling helper:** `scripts/profile_activity.py` measures UI overhead (0.010 ms/timing event, ~13 ms/50 errors, ~0.4 ms/status refresh, RAM ~79→81 MB, CPU sampler ~96% of one core during tight offscreen loop).
- **Full suite:** pytest **298 passed**, compileall clean.

### Added / Changed - 2026-12-19 (Stage 9 — web-readiness/FastAPI contract docs)

- **FASTAPI contract doc created**: `docs/FASTAPI_CONTRACT.md` defines API boundaries, event/stream contract (mapping Qt signals to HTTP/SSE endpoints), SQLite considerations (WAL mode, single‑file schema, thread‑safe connection pool, migration table, backup strategy), and guidance for adding a web interface without rewriting the AI/voice core (core modules are PySide6‑free; only `EngineBridge` is UI‑specific).

### Added / Changed - 2026-12-18 (Stage 7.5 Part B - translation model catalog)

- **Argos package catalog:** added `app/translation/catalog.py` for lazy official Argos index fetch + local cache (`translation/catalog/index.json`) with best-effort package size discovery (HTTP HEAD) and offline pinned en<->ja fallback when refresh is unavailable.
- **Broader offline translation directions:** `ArgosTranslator` now supports installing/removing/translating catalog-provided language pairs (not only pinned en<->ja) while keeping filesystem status checks and staged download/verify/install/cancel/remove safety. Pinned en<->ja specs remain built in.
- **Manager/UI catalog flow:** `TranslationManager` exposes cached catalog snapshot + explicit refresh command and accepts catalog package specs for install; `EngineBridge`/`MainWindow` forward catalog events; `TranslationPage` adds a "More models" catalog browser (refresh/filter/install/remove) and dynamic source/target language selection from known/installed/catalog languages.
- **Auto-detect remains honest:** source auto-detect still uses Unicode/script rules for English/Japanese only; unsupported/ambiguous scripts require manual source selection. No silent language guess.
- **Translation page performance fix:** opening the Translation page no longer rebuilds the catalog list. Catalog rows build only when the user expands "Browse models", refreshes the catalog, or types a filter (debounced), 25 rows at a time with "Show more"; unchanged model statuses and language lists skip redundant widget/icon work.
- **Tests:** added `tests/unit/test_translation_catalog.py` and `tests/unit/test_translation_manager_catalog.py`; updated translation manager/UI tests for new catalog-aware behavior. Full suite: **293 passed**.

### Added / Changed ? 2026-12-18 (Stage 7.5 Part A ? AI provider & connection management)

- **Provider-agnostic AI backend:** extended `ChatProvider` with capabilities/model discovery/connection test/close; added shared HTTP/SSE/error-redaction helpers; added OpenAI-compatible `httpx` adapter (SSE streaming, `/models`, test) plus Ollama, Google Gemini, Cohere v2, and Cloudflare Workers AI adapters; added `ProviderSpec` catalog separated into Online/Local providers and provider factory.
- **Runtime switching & fallback:** added `ActiveConnectionManager` + `UnifiedAIService` with hot-swappable active provider and optional single-hop backup fallback (disabled by default); fallback usage emits a safe `BackupFallbackUsed` event and assistant notice.
- **Secure saved connections:** added Windows DPAPI secret protector (`app/storage/secrets.py`), SQLite schema v2 `ai_connections` table, and `AIConnectionStore` CRUD/active/fallback/test-status persistence. Legacy Groq/custom env/settings are migrated once without making Groq mandatory. API keys are never shown after save and are not stored in plaintext.
- **Settings UI redesign:** Settings ? AI now has separate Online APIs / Local APIs sections, saved connection cards, Add/Edit connection dialog (provider-specific fields, model refresh/manual entry, Test Connection), Activate/Delete actions, and optional Backup Fallback controls. Privacy note updated for DPAPI-stored keys.
- **Bridge/bootstrap wiring:** `EngineBridge` exposes AI connection management async operations/signals; bootstrap wires DB/store/manager/service; assistant closes provider on shutdown.
- **Dependencies/tests:** added explicit `httpx==0.29.0` dependency; added provider adapter/storage/service/UI smoke tests (total 288 passed).


### Fixed — 2026-12-18 (Personal memory injection into chat & voice turns)

- **Injected personal memories into AI requests:** Added `format_system_prompt()` and `memories` parameter to `build_messages()` in `app/ai/prompts.py`, added `memory_provider` / `set_memory_provider()` / `_snapshot_memories()` to `Assistant` (`app/core/assistant.py`), and wired `memory_store.get_all_memories_text` in `app/core/bootstrap.py`. Enabled memories saved on the Memory page now take effect immediately on the next chat or voice turn without restart.
- **Synced Settings memory toggle:** `SettingsPage` (`app/interface/pages/settings_page.py`) now initializes its Privacy memory toggle from `store.memory_enabled` and keeps `privacy.memory_enabled` in sync when toggled on either page.
- **Start on new chat:** `ChatPage` (`app/interface/pages/chat_page.py`) now starts on a fresh new conversation on launch instead of auto-loading the most recent saved conversation (previous conversations remain available in Chat history).
- **Tests (+6):** Added prompt, Assistant, UI smoke, and UI↔SQLite integration tests (`272 passed`).

### Added — 2026-12-18 (Stage 7 — Settings & personalization)

- **Persistent validated settings store** (`app/core/settings.py`): `SettingsStore`
  backed by `app_settings` SQLite table with 30+ settings, validation, defaults,
  thread-safe cache, atomic multi-set, JSON import/export, section reset.
- **Settings applied at startup** (`app/core/bootstrap.py`): `SettingsStore`
  created, runtime settings applied to engine (VAD sensitivity, silence timeout,
  wake enabled/phrase, TTS voice/speed/lang, system prompt with custom instructions
  + reply language injected after "You are Personal AI…" identity line D-022).
- **Assistant runtime settings commands**: `set_vad_sensitivity`,
  `set_silence_timeout`, `set_tts_voice`, `set_tts_speed`, `set_tts_lang`,
  `set_system_prompt` processed on worker thread for immediate effect.
- **EngineBridge** exposes `settings_store()`, `get_setting()`,
  `get_all_settings()`, `set_setting()`, `set_settings()`,
  `reset_settings_to_defaults()`, plus runtime voice/AI commands.
- **Complete SettingsPage rewrite** (`app/interface/pages/settings_page.py`):
  5 sections (General, AI, Voice, Performance, Privacy) all wired to persistent
  store: theme, startup page, app language, notifications; AI provider/model/
  custom, response style, max tokens, custom instructions, reply language;
  16 verified Kokoro voices, speed, TTS lang, VAD sensitivity, silence timeout,
  wake enabled/phrase, mute on start; Whisper model, timing display, debug
  logging; memory toggle, save conversations, auto-delete, delete all history,
  mic/wake status, API key note; syncs with EngineBridge for live changes.

### Added — 2026-12-18 (Stage 6 — Memory)

- **SQLite persistence for conversation history and personal memory.**
  `app/storage/database.py` (WAL, FK, schema versioning), `history.py` (CRUD,
  search, soft/hard delete, restore, provider-format context), `memory.py` (CRUD,
  enabled toggle in `app_settings`, separate from history).
- **Unified store interface** (`app/interface/stores.py`): `StoreInterface`
  protocol + `MockStoreAdapter` (tests), `RealHistoryStoreAdapter`,
  `RealMemoryStoreAdapter`, `CombinedStoreAdapter` with Qt signals for
  reactive UI. UI pages (`HistoryPage`, `MemoryPage`, `ChatPage`, `SettingsPage`)
  all wired to real storage.
- **Bootstrap integration** (`app/core/bootstrap.py`): creates DB/stores on
  startup, attaches to `Assistant`; default history provider reads most recent
  conversation.
- **Personal memories** added explicitly by user only (no auto-extraction);
  toggle persists across restarts.
- **Tests:** All 266 tests pass; existing UI/integration tests work with real
  stores via adapters; storage integration verified in end-to-end test.

### Added — 2026-12-18 (Stage 5 — Wake word)

- **Local wake word (openWakeWord 0.6.0 ONNX, no account/paid cloud).**
  `app/voice/wake_word.py` provides a PySide6-free `WakeWordEngine` seam,
  `OpenWakeWordEngine` with one-time atomic download (~3.6 MB) of the shared
  feature models + selected phrase model into
  `%LOCALAPPDATA%\PersonalAI\wakeword\models`, int16 PCM frame buffering,
  threshold/patience/cooldown tuning and safe `WakeWordError` handling. Audio
  scoring is completely local: wake-wait microphone audio is never sent to STT,
  the provider, or the network.
- **Built-in selectable wake phrases:** Hey Jarvis (default), Alexa, Hey
  Mycroft, Hey Rhasspy; phrase switch reloads the selected ONNX model. Custom
  Japanese/Nepali phrases remain a future backend/training option.
- **Wake session + microphone controls:** Voice mode waits in `awaiting_wake`
  feeding chunks only to the wake engine; detection starts one normal
  VAD/STT capture/reply and returns to wake waiting (8 s capture timeout).
  Wake off/muted/unavailable keeps the microphone closed; disabling during
  post-wake capture closes it immediately. Added `set_wake_word_enabled`,
  `set_wake_phrase`, `push_to_talk`, `WakeWordDetected`/`WakeStateChanged`/
  `MicStatusChanged` events and `awaiting_wake` state.
- **Push-to-talk fallback:** Voice page button and `Assistant.push_to_talk()`
  capture one utterance without the wake phrase; also used automatically with a
  safe message when the wake model cannot download/load (8 s timeout, idle).
- **UI:** live microphone status indicator on Voice page and Settings
  Voice/Privacy, wake toggle, phrase selector, Push to talk button and
  detection feedback; wired through `EngineBridge` commands/signals.
- **Measurements and tests:** `scripts/measure_wakeword.py` (local QA) reports
  8.9 ms/frame wall / 8.65 ms CPU (~10.8% of one core at real time), 0
  quiet-noise detections, 0/6 false activations on 17.1 s synthetic negative
  clips and 2/2 positive detections; ONNX load ~5–8.6 s. Added 26 tests
  (`test_wake_word.py`, `test_assistant_wake.py`, UI smoke + integration) →
  **266 passed**; stabilized a pre-existing translation copy-feedback timer
  race in its test. Human microphone/room-noise and speaker echo checks remain
  pending; `openwakeword==0.6.0` pinned in requirements/lock (D-028).

### Added — 2026-12-18 (Stage 4 — Streaming pipeline)

- **Streaming replies and sentence-level speech.** Groq replies now stream via
  `ChatProvider.stream_chat()` / `GroqProvider.stream_chat()` (cancellable,
  closes the stream, maps errors, rejects empty responses) and are rendered as
  incremental chat bubbles.
- **Sentence buffer** (`app/ai/streaming.py`): Japanese, English and Nepali
  sentence boundaries (closing quotes kept, decimals/abbreviations/initials
  protected, newline splits, `max_chars` fallback) so speech never cuts
  mid-sentence.
- **Streaming voice pipeline:** provider deltas → sentence buffer → bounded
  sentence queue → Kokoro worker (existing request-id/cancel protocol) →
  bounded audio queue → ordered, non-overlapping playback that starts before
  the full reply finishes.
- **Cancellation everywhere:** Stop, barge-in, preemption and session end cancel
  streaming/TTS cooperatively, delete queued/current WAV files and guarantee
  stale audio never plays. Per-turn monotonic `turn_id`.
- **Timing instrumentation:** one `TimingEvent` per turn (capture, STT, first
  token, text completion, first audio, total, RAM, cancelled) forwarded by
  `EngineBridge.timing`; Windows process-RAM sampling without extra
  dependencies.
- **Error handling:** mid-stream provider errors report `ErrorOccurred` and
  clean up synthesized audio; TTS/playback errors keep the completed reply and
  recover cleanly. Typed text-only turns still never speak or open the mic;
  `speak=True` typed replies play without barge-in.
- **Tests:** 240 passing (+22: sentence buffer, provider streaming,
  `test_assistant_streaming.py`, UI delta append, UI↔engine streamed reply +
  timing). Live Groq streaming smoke passed (9 deltas, first token 1.84 s).

### Added — 2026-12-17 (Stage 3.5 — Offline English ↔ Japanese translation)

- Added a dedicated **Translation** workspace page (`app/interface/pages/translation_page.py`,
  sidebar entry + `Ctrl+3` shortcut, 3 new SVG icons `languages`,
  `arrow-left-right`, `download`, and dark/light QSS styling) for offline
  English ↔ Japanese translation without touching Groq or conversation history.
- Added the PySide6-free translation package (`app/translation/`):
  - `language_detector.py`: Unicode script detection for English and Japanese;
    explicit user-safe errors for unsupported languages (including Nepali) and
    ambiguous kanji-only text (suggests manual 日本語 selection).
  - `translator.py`: lazy `argostranslate==1.11.0` wrapper storing all data
    under `%LOCALAPPDATA%\PersonalAI\translation`, filesystem-only model status
    checks, streamed `.argosmodel` install with progress/cancel, safe removal,
    and an offline Stanza patch (`DownloadMethod.NONE`) with a deterministic
    punctuation sentence splitter fallback (`_split_sentences_offline`).
  - `translation_manager.py`: bounded-queue worker thread delivering text-first
    results (`TranslationStarted`/`TranslationCompleted`/`TranslationFailed`),
    click-only speech (`jf_alpha` `lang='j'` for Japanese, `af_heart` `lang='a'`
    for English) with a replay WAV cache, model install/cancel/remove events,
    and clean shutdown that preserves shared resources.
- Shared the single `AudioManager` and persistent Kokoro `TTSManager` between
  `Assistant` and `TranslationManager` via `app/core/bootstrap.py`, with
  cross-feature speech preemption so chat/voice and translation audio never
  overlap; wired translation commands/signals through `EngineBridge` and
  `MainWindow` (leaving the Translation page stops playback while keeping the
  replay cache; Clear discards it).
- Pinned `argostranslate==1.11.0` (+ 5 transitive dependencies) in
  `requirements.txt` and `requirements.lock.txt` (D-025).
- Added 108 new automated tests (`test_translation_language_detector.py`,
  `test_translation_translator.py`, `test_translation_manager.py`,
  `test_ui_translation.py`, plus Assistant preemption and UI↔engine integration
  tests; **218 passed** total) and verified real offline `en↔ja` translation
  and click-only Kokoro speech with network sockets blocked.

### Added — 2026-12-17 (Text-only vs Text + voice reply mode)

- Added a reply-mode toggle to the chat composer: **Text only** (default) or
  **Text + voice**. With “Text + voice” chosen, a typed message still shows its
  text reply immediately, then Personal AI speaks the reply through the local
  Kokoro voice without opening the microphone. Stop cancels the speech (or the
  reply) as usual, and the choice applies to Send and Retry until toggled back.
- Switching “Text + voice” on pre-starts the speech worker in the background
  so the first spoken answer loads faster; text-only chat is unchanged and
  never opens the microphone or the speech worker.
- Spoken typed replies handle speech/playback errors with the normal error
  state, delete temporary audio files after playback or cancellation, and
  return to listening if Voice mode is active.
- Added `speak` keyword options to `Assistant.send_text` / `regenerate` (and
  the `EngineBridge` forwarders) plus a `warmup_tts` command; added the
  `volume-2` icon; updated tests to **110 passed** (15 new) and verified the
  flow live with real Groq + Kokoro (fake playback guard, no microphone).

### Added — 2026-12-17 (Stage 3 — Existing voice integration)

- Added the PySide6-free voice engine under `app/voice/`: bounded-queue
  microphone capture (`microphone.py`), Silero VAD + reset-safe utterance
  detector (`vad.py`), Faster-Whisper `base` CPU int8 singleton
  (`speech_to_text.py`), persistent Kokoro worker subprocess ported onto the
  project venv (`tts_worker.py`) with a manager supporting request ids,
  cooperative cancellation, late-file cleanup and crash restart
  (`text_to_speech.py`), and the single-owner `AudioManager`
  (`audio_manager.py`) with immediate playback stop and input flush. Added
  typed user-safe voice errors (`errors.py`).
- Added the AI layer under `app/ai/`: `ChatProvider` interface with typed
  provider errors, `GroqProvider` (`openai/gpt-oss-20b`, `GROQ_API_KEY` from
  `.env`, error mapping) and prompt/message builder (`prompts.py`).
  Stage 3 calls are non-streaming; streaming arrives in Stage 4.
- Added the orchestrator `Assistant` (`app/core/assistant.py`) and plain-Python
  events (`app/core/events.py`) plus the production factory
  (`app/core/bootstrap.py`): text turns (no speech, no mic), voice turns
  (transcribe → reply → speak → listen), voice barge-in with complete new
  utterance capture, Stop during thinking/speech generation/playback, Mute,
  Try again/restart, held ERROR state for missing API key or microphone
  failure, lazy model warmup and clean shutdown.
- Connected the desktop UI to the live engine through `EngineBridge`
  (`app/interface/bridge.py`): Chat now sends real messages via Groq with
  Stop/Retry/error bubbles, and voice utterances/replies appear in the same
  timeline. Voice mode shows real engine states, with working Stop speaking,
  Try again and Mute (Ctrl+M); the Stage 2 preview-state grid and simulated
  demo reply were removed. Leaving Voice mode stops the session; closing the
  window shuts down the engine, audio and speech worker.
- Updated status texts: top bar “Chat & voice live”, sidebar “Local voice ·
  Groq AI” and “v0.1.0 · Stage 3 voice engine”, clearer Voice state
  descriptions and composer mic tooltip.
- Added tests: `test_ai_provider.py` (9), `test_voice_input.py` (10),
  `test_tts_manager.py` (6), `test_speech_to_text.py` (5),
  `test_assistant.py` (25), rewritten `test_ui_smoke.py` (30) and new
  `tests/integration/test_ui_engine_integration.py` (3). Total suite: **95
  passing**.
- Verified real Silero VAD, Whisper, Kokoro worker (TTS→STT round trip), real
  microphone open/read, real playback, and real bootstrap + UI wiring with no
  key (clear missing-key message).
- Verified live after the user approved copying `GROQ_API_KEY` into the
  git-ignored project `.env`: Groq text chat through the UI bridge (Japanese +
  English follow-up using history), the real-model voice loop (Kokoro →
  Silero → Whisper → Groq → Kokoro → playback, with synthetic mic audio) and
  barge-in with real models (playback stopped, new utterance captured, reply
  spoken).
- Fixed the assistant’s self-introduction: the live model called itself
  “ChatGPT” with the prototype prompt, so `DEFAULT_SYSTEM_PROMPT` now opens
  with “You are Personal AI, …” (re-verified live).
- Still pending: a human speaking into the real microphone in the GUI, and the
  speakers-vs-headphones barge-in/echo comparison.

### Added — 2026-12-17 (Stage 2 — Desktop UI preview)

- Added the PySide6 desktop application shell (`app/interface/main_window.py`):
  sidebar navigation, top bar, stacked pages, page fade, Ctrl+N / Ctrl+1…6
  shortcuts, Fusion style and font fallbacks. `main.py` now launches the UI.
- Added the dark (default) + light theme system with design tokens, a QSS
  builder and `ThemeManager`; switching is live from the top bar or Settings.
- Added 27 line SVG icons recolored per theme, plus the painted brand mark.
- Added reusable components: `Sidebar`, `TopBar`, `NavItem`, `StatusPill`,
  `ToggleSwitch`, `Waveform`, `EmptyState`, `MessageBubble`, `ChatComposer`,
  `ConfirmDialog`, `TextInputDialog`.
- Added all six pages backed by an in-memory mock store (clearly labelled as a
  preview): Chat with a simulated streamed demo reply (Stop, Copy, Retry),
  Voice mode with all 10 state previews and animated waveform, Chat history
  (search/open/rename/delete), Memory (add/edit/delete + enable toggle),
  Activity (sample timing cards, model status, recent errors) and Settings
  (General, AI, Voice, Performance, Privacy; live theme + memory toggle and
  clear-history, other controls marked as placeholders).
- Added 19 headless Qt smoke tests (`tests/unit/test_ui_smoke.py`); total suite
  is 26 passing. Verified Japanese/Nepali/English text rendering and layouts in
  dark and light themes on the real Windows platform plugin.
- Fixed a page-fade crash found during the first live click-through: the second
  animated page switch touched a deleted animation object and logged a
  `RuntimeError` (fade silently skipped). The fade reference is now cleared on
  finish, and the voice/chat page-switch signals use bound methods.
- No AI, microphone, speech or database features are connected yet (Stage 3+).

### Added — 2026-12-17 (Stage 0 + Stage 1)

- Inspected the two existing working projects (`japanese-voice-ai`, `kokoro-tts`)
  and documented the reusable components.
- Created the project structure in `C:\Users\user\Desktop\AI assistent` with
  documentation, packages and asset folders.
- Created a clean Python 3.11.9 virtual environment at `venv/` and installed a
  unified dependency set derived from both existing environments.
- Added `requirements.txt`, `requirements-dev.txt` and the full
  `requirements.lock.txt` (reproducible install).
- Added minimal core configuration module (`app/core/config.py`) with unit tests.
- Added `.env.example`, `.gitignore`, `main.py` scaffold, `AGENTS.md`, `README.md`
  and shared docs under `docs/`.
- Initialized Git repository.
- Verified PySide6, Silero VAD, Faster-Whisper, Kokoro (Japanese), sounddevice
  and other core imports inside the new environment.

### Not yet started

- Stage 4 streaming pipeline (Groq streaming + sentence-level Kokoro playback +
  full cancellation), Stage 5 wake word, Stage 6 SQLite memory/history,
  Stage 7 persistent settings, Stage 8 optimization/stability, Stage 9
  web-readiness. History, Memory and Activity pages still show in-memory
  sample data.

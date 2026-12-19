# Tasks

Legend: `[x]` done & verified · `[ ]` not started · `[~]` in progress.
Current focus: Stage 7 — Settings & personalization **in progress**.
Update after every meaningful work session.

## Stage 0 — Inspection and planning ✅

- [x] Read `Desktop\Document1.txt` and `Desktop\Document2.txt`
- [x] Read existing code: `japanese-voice-ai\ai_test.py`, `speech_test.py`, `kokoro-tts\tts_worker.py`
- [x] Inspect original environments (`pip freeze` snapshots saved in `docs/dependency-snapshots/`)
- [x] Identify working components and weaknesses (see ARCHITECTURE §3)
- [x] Plan architecture, risks and stage roadmap (PROJECT_PLAN, ARCHITECTURE, DECISIONS)

## Stage 1 — Project initialization ✅

- [x] Create project structure in `C:\Users\user\Desktop\AI assistent`
- [x] Create shared docs (`AGENTS.md`, `README.md`, `CHANGELOG.md`, `docs/*`)
- [x] Create `requirements.txt`, `requirements-dev.txt`, `requirements.lock.txt`
- [x] Create `.env.example`, `.gitignore` (`.env`, `venv/`, runtime data ignored)
- [x] Create `main.py` scaffold and `app/core/config.py` with unit tests
- [x] Create new Python 3.11.9 `venv/` (original environments untouched)
- [x] Install unified dependency set + `PySide6==6.12.1` + `pytest==9.2.0`
- [x] Verify components in new venv: VAD, Whisper (Japanese), Kokoro (Japanese), PySide6, SDK imports
- [x] Run unit tests (7 passed)
- [x] Initialize Git and commit Stage 1
- [x] Record handoff and next steps

## Stage 2 — Desktop UI ✅

- [x] Theme system: dark (default) + light tokens and QSS (`app/interface/themes/`)
- [x] `main_window.py`: shell, sidebar navigation, top bar, stacked pages, window sizing
- [x] Reusable components: `MessageBubble`, `ChatComposer`, `StatusPill`, `EmptyState`, `ConfirmDialog`, `NavItem`, `Waveform` widget (+ `ToggleSwitch`, `BrandMark`, `TopBar`, `Sidebar`, `TextInputDialog`)
- [x] Chat page with static/mock messages: user/assistant styling, timestamps, copy, retry, stop, text input, mic + voice buttons
- [x] Voice mode page: animated waveform, all 10 state indicators, mute, current language/voice, stop speaking
- [x] Chat history page: list, search box, rename/delete UI (wired to mock history until Stage 6)
- [x] Memory page: list, edit/delete, memory-enabled toggle UI
- [x] Activity page: live timing cards (from real TimingEvent data), model status, RAM/CPU; errors logged with timestamps
- [x] Settings page shell with sections: General, AI, Voice, Performance, Privacy
- [x] Keyboard shortcuts and focus states; light/dark switch

## Stage 5.1 - Voice UX fix (2026-12-19) done

- [x] Keep voice session/TTS alive when navigating away from Voice page (no stop-on-leave).
- [x] Verify UI stays responsive, animations are lightweight, Japanese/Nepali text renders
- [x] UI smoke test / screenshot review (18 Qt smoke tests + real Windows-platform dark/light review), docs updated

## Continuous listening verification (2026-12-19, uncommitted)

- [x] Inspect existing 7-file continuous listening implementation (`assistant.py`, `bootstrap.py`, `settings.py`, `bridge.py`, `main_window.py`, `settings_page.py`, `voice_page.py`).
- [x] Fix `_run_direct_listen` bug where disabling `continuous_listen` while active kept looping because of a stale local flag and `deadline=None`.
- [x] Add automated test coverage (+20 tests: `test_assistant_continuous_listen.py` 17, `test_ui_smoke.py` +1, `test_ui_engine_integration.py` +1) covering continuous ON/OFF, mid-turn/idle disable, wake fallback, mute/unmute, single-utterance PTT, barge-in, Stop Speaking, processing serialization, state transitions, repeated toggles, shutdown, settings validation/persistence, and UI sync/integration.
- [x] Verify full suite (**318 passed** in 55.77s, prior baselines 298 / 317) and `compileall -q app tests`.
- [ ] Manual hardware check: real mic wake-once multi-turn continuous listening, room noise, and headphones vs open speakers echo/barge-in.
- [x] Follow-up cleanup (2026-12-19): fix `" · continuous"` separator in `voice_page.py`, persist `VoicePage` toggle to `SettingsStore` without duplicate writes/recursion, remove duplicate `settings.continuous_listen_changed -> _bridge.set_continuous_listen` connection and unused `_on_settings_continuous_listen_changed` in `main_window.py`, add persistence/restart regression tests.

## Stage 3 — Existing voice integration ✅ (live Groq + real-model voice loop/barge-in verified; human speaker/headphone check recommended)

- [x] Port microphone capture (16 kHz mono float32, 512-frame blocks, bounded queue) — `app/voice/microphone.py`; unit tests + real device smoke
- [x] Port Silero VAD (threshold, pre-roll, silence timeout, min speech, reset-safe) — `app/voice/vad.py`; pure-Python `SpeechDetector` + `SileroVadModel`
- [x] Port Faster-Whisper singleton (base, CPU, int8, language detection) — `app/voice/speech_to_text.py`; fake-model unit tests + real model smoke
- [x] Provider interface + Groq provider (`openai/gpt-oss-20b`, env key, error mapping) — `app/ai/providers/`; fake-client unit tests + live Groq text chat (2026-12-17)
- [x] Port Kokoro persistent worker onto project venv (`KPipeline(lang_code='j')`, `jf_alpha`) — `app/voice/tts_worker.py` + `text_to_speech.py`; fake-worker tests + real synthesis
- [x] `AudioManager` single owner: playback, stop, queue flush, device changes/errors — `app/voice/audio_manager.py`; real mic/playback smoke
- [x] `Assistant` orchestrator state machine + events wired to UI — `app/core/assistant.py`, `events.py`, `bootstrap.py`, `app/interface/bridge.py`; Chat/Voice pages wired to live engine
- [x] Interruption/barge-in with complete new utterance capture — unit + UI integration tests with mocks (real speakers/headphones check below)
- [~] Evaluation notes: echo/noise behaviour on speakers vs headphones; mic sensitivity settings — notes/baseline written in `docs/TESTING.md`; live speaker-vs-headphone comparison and user-facing mic sensitivity controls (Stage 7) still pending
- [~] Integration tests with mocks + manual hardware test record — 3 UI→bridge→Assistant integration tests + real model/device smoke + live Groq text/voice/barge-in with real models (synthetic mic audio) recorded in `docs/TESTING.md`; human microphone voice loop and speakers-vs-headphones barge-in comparison still pending

## Stage 3 follow-up — Reply mode: Text only / Text + voice ✅

- [x] Composer reply-mode toggle: “Text only” (default) ↔ “Text + voice” with `volume-x`/`volume-2` icons; captured at send/retry, disabled while busy (`chat_composer.py`, new `assets/icons/volume-2.svg`)
- [x] `speak` flag through `EngineBridge.send_text/regenerate` → `Assistant.send_text/regenerate(..., *, speak=False)`; typed replies with `speak=True` run reply → GENERATING_SPEECH → `_synthesize_with_cancel` → SPEAKING → `_play_text_audio` → IDLE without ever opening the microphone
- [x] Stop cancels spoken typed replies during synthesis or playback (WAV deleted, INTERRUPTED → IDLE); TTS/playback errors show ERROR then return to IDLE; works inside an active voice session (returns to LISTENING)
- [x] `warmup_tts` command pre-starts only the speech worker when the toggle is switched on (no VAD/Whisper/mic)
- [x] `ChatPage` keeps the composer busy with Stop after `ReplyFinished` until speech finishes; Retry uses the current toggle; error bubbles stay display-only; text-only default unchanged
- [x] Tests: +15 (assistant 25→33, UI smoke 30→34, UI↔engine integration 3→6) = **110 passed**
- [x] Live real-model smoke (real Groq + real Kokoro worker, guarded fake playback, no mic): text+voice reply, natural end, Stop during speech (0.02 s interrupt), no leftover WAVs — recorded in `docs/TESTING.md` / `docs/DEVELOPMENT_STATUS.md`
- [x] Docs updated (`DECISIONS.md` D-024, `TESTING.md`, `DEVELOPMENT_STATUS.md`, `HANDOFF.md`, `CHANGELOG.md`, `ARCHITECTURE.md`, `README.md`, `AGENTS.md`)

## Stage 3.5 — Offline English ↔ Japanese translation ✅

Design/groundwork done:
- [x] Inspect existing engine/UI/Kokoro architecture and Argos Translate internals (settings env/import behavior, index/install/uninstall, stored sentencizer, package URLs)
- [x] Real Argos probe: both official models (`en_ja` v1.1, `ja_en` v1.1) work offline on CPU; cold ~3.0 s / ~1.1 s, warm ~0.07–0.16 s; realistic quality; per-model ~117–120 MB zip, ~130 MB installed
- [x] English Kokoro pipeline probe via existing worker: `lang="a"`, `voice="af_heart"` (cold 23.55 s incl. pipeline load, warm 2.91 s)
- [x] Dependency compatibility: `argostranslate==1.11.0` installs into project venv without downgrades; adds `emoji`, `minisbd`, `sacremoses`, `sentencepiece`, `stanza`
- [x] Update `PROJECT_PLAN.md`, `TASKS.md`, `DEVELOPMENT_STATUS.md`, `DECISIONS.md` with the design before coding

Implementation:
- [x] Add `argostranslate==1.11.0` to `requirements.txt`; regenerate `requirements.lock.txt`; document dependency trade-off
- [x] `app/translation/` (PySide6-free): `language_detector.py` (en/ja auto detection; explicit error for unsupported languages such as Nepali, no silent fallback), `translator.py` (lazy Argos wrapper, storage redirected under `<data_dir>/translation`, en↔ja only, offline-safe stanza patch + offline punctuation SBD fallback, filesystem model status, streaming install with progress/cancel, remove), `translation_manager.py` (bounded command queues + controlled workers, text-first results, explicit speech on click, replay cache, model operations, independent of Groq)
- [x] Share the single `TTSManager` + `AudioManager` between `Assistant` and `TranslationManager` via `bootstrap`; coordinate speech preemption so chat/voice/translation playback never overlaps; translation shutdown never kills the shared speech worker while chat/voice still needs it
- [x] Add `Translation` page + sidebar entry + `EngineBridge` translation forwarding/signals (UI stays PySide6-only; no engine/audio logic): source/target selectors, Auto-detect + manual source, swap, clear, translate, result area, copy, speaker/replay with loading indicator, copy feedback, missing-model hints, model status/install/remove UI with progress + cancel/remove confirmation
- [x] New icons (`languages`, `arrow-left-right`, `download`) and QSS for translation panels/progress/notice states, consistent in dark/light themes
- [x] Unit & integration tests: language detection (`test_translation_language_detector.py`, 26), Argos wrapper with fake backend/download (`test_translation_translator.py`, 23), manager with fakes (`test_translation_manager.py`, 33), UI tests (`test_ui_translation.py`, 16), Assistant preemption (`test_assistant.py`, +4), and UI↔engine integration (`test_ui_engine_integration.py`, +6) — **218 passed** total
- [x] Real offline verification script: installed both models via app installer into `%LOCALAPPDATA%\PersonalAI\translation`, blocked network sockets, verified `en→ja` & `ja→en`, text-first/no autoplay, click-only real Kokoro speech (`jf_alpha` + `af_heart`) & replay cache, Assistant/Groq untouched, error/missing-model paths, no leftover WAVs, stray `.local` Argos dirs cleaned
- [x] Full pytest (`218 passed`) + `compileall`, docs updated (`DEVELOPMENT_STATUS.md`, `HANDOFF.md`, `TESTING.md`, `DECISIONS.md`, `ARCHITECTURE.md`, `CHANGELOG.md`, `README.md`, `AGENTS.md`), committed on `main`

## Stage 4 — Streaming pipeline ✅

- [x] Groq streaming response with cancellation
- [x] Sentence buffer with Japanese/English/Nepali boundary rules (no mid-sentence cuts)
- [x] Bounded sentence queue → Kokoro worker request-id protocol
- [x] Ordered, non-overlapping playback starting before full response completes
- [x] Cancellation at every stage; stale audio can never play after interruption
- [x] Timings instrumentation: capture, STT, first token, completion, first audio, total, RAM
- [x] Error handling for network/API/TTS failures without crashing

## Stage 5 — Wake word

- [x] Compare and select lightweight local engine (openWakeWord vs Porcupine vs Vosk — D-006 → final D-028): openWakeWord local ONNX, no account/paid service; PySide6-free `WakeWordEngine` seam
- [x] Mic active indicator + mute/disable controls; mic inactive when feature disabled: live mic pill/status in Voice page + Settings, wake toggle + phrase selector, mute/disable closes microphone (`MicStatusChanged`, `WakeStateChanged`)
- [x] Wake detection separate from normal STT; configurable/selectable built-in English wake phrase where supported: wake engine scores mic chunks only while `awaiting_wake`; VAD/STT run only after detection; catalog Hey Jarvis (default) / Alexa / Hey Mycroft / Hey Rhasspy
- [x] False-activation and CPU usage measurements: `scripts/measure_wakeword.py` → 0/6 synthetic negative clips (17.1 s), 0 quiet-noise detections over 60 s, 2/2 synthetic positive clips; ~8.9 ms/frame wall / 8.65 ms CPU (~10.8% of one core at real time); recorded in `docs/TESTING.md` / D-028; human room-noise check still recommended
- [x] Push-to-talk / manual activation fallback: `Assistant.push_to_talk()` / Voice page button captures one utterance without wake phrase; wake engine unavailable/failure falls back to Push to talk; 8 s capture timeout returns to `idle`
- [x] Automated tests + docs: +26 tests (266 passed), compileall clean, terse UI wording, one-time model download + safe errors, shutdown closes wake engine/mic; human microphone hardware check pending (see `docs/TESTING.md`)

## Stage 6 — Memory

- [x] SQLite database + schema migrations (`database.py`)
- [x] Conversation history CRUD, search, rename, delete, ordered messages with timestamps (`history.py`)
- [x] Personal memory CRUD + disable toggle, separate from history (`memory.py`)
- [x] Rules for what gets saved as personal memory (not every chat)
- [x] Wire history/memory pages to real storage
- [x] Tests for storage, search, cascade deletes, ordering

## Stage 7 — Settings & personalization

- [x] Persistent settings store with validation and defaults (`app/core/settings.py`)
- [x] General (theme, startup, app language, notifications)
- [x] AI (provider/model selection, response style, max length)
- [x] Custom instructions + reply-language preset (Auto / English / Japanese / free-form rule) persisted and injected into the system prompt after the "You are Personal AI…" identity line (D-022)
- [x] Voice (mic, speaker, input/output language, voice, speed, VAD sensitivity, silence timeout, wake word, mute)
- [x] Performance (model settings, CPU/RAM, timing, debug logging)
- [x] Privacy (memory toggle, storage controls, delete history, microphone/wake status)
- [x] Voice previews and available Kokoro voice list (verified against actual model); per-request voice/lang/speed wired through `TTSManager` for replies and translation
- [ ] Settings persist across restart; tests

## Stage 7.5 ? AI providers & translation model catalog

### Part A ? AI provider & connection management (committed; GUI/network/restart smoke passed 2026-12-18)
- [x] Provider-agnostic backend: `ChatProvider` capabilities/test/discovery/close; OpenAI-compatible (`httpx`) adapter with SSE streaming + model discovery; native adapters for Ollama (`/api/tags`), Google Gemini, Cohere v2, Cloudflare Workers AI; `ProviderSpec` catalog split into Online/Local; `ActiveConnectionManager` + `UnifiedAIService` with hot-switch and optional single-hop backup fallback (disabled by default).
- [x] Secure storage: Windows DPAPI-protected API keys (`app/storage/secrets.py`), SQLite `ai_connections` schema v2 + `AIConnectionStore` CRUD/active/fallback/test status, one-time legacy Groq/custom migration from old settings/`.env` without making Groq mandatory.
- [x] Core/UI wiring: `AIConnectionService` + bootstrap wiring; `EngineBridge` exposes connection CRUD/test/discovery/activate/fallback signals/commands (no forbidden engine strings); `Assistant` closes provider on shutdown and emits safe fallback-used notice.
- [x] Settings ? AI redesign: separate Online APIs / Local APIs sections, saved-connection cards (status, active badge, Edit/Test/Activate/Delete), Add/Edit dialog with provider dropdown + dynamic fields + model refresh/discovery + manual model + Test Connection + DPAPI-safe key handling, optional Backup fallback controls, updated Privacy note.
- [x] Tests: provider adapter tests (`httpx.MockTransport`), secrets/connection-store CRUD+no-plaintext-key+migration, UnifiedAIService hot-switch/fallback, AIConnectionService add/update/activate/delete/test, Settings UI smoke for add/activate/fallback/delete (`288 passed` total).

### Part B ? Translation model catalog (committed; verified by automated tests and real GUI/network smoke)
- [x] Translation model catalog: lazy online Argos package index fetch + local cache (`app/translation/catalog.py`); browse available language pairs/versions with size/metadata in Translation page; download/install through existing safe staging + progress/cancel and remove; pinned en?ja entries kept as offline-safe fallback when index is unavailable.
- [x] Expand translation language support beyond en?ja: manual source/target selection includes installed/catalog languages; install/remove works for catalog directions; auto-detect remains honest (Unicode/script rules for en/ja only; unsupported/ambiguous scripts require manual selection); translation stays fully offline once models are installed.
- [x] Real GUI smoke (Settings AI + Translation catalog browse/install/remove flows, no Translation page lag) and real-network provider/catalog smoke; restart smoke for new provider connections/settings persistence (user confirmed 2026-12-18).

## Stage 8 — Optimization, testing, stability (complete 2026-12-18)

- [x] Profile speed (time to first spoken response) and RAM: real smoke records for TTFA/first token/cold speech remain in `docs/TESTING.md`; new `scripts/profile_activity.py` measures live Activity UI update cost (0.010 ms per timing event, 13 ms/50 errors, 0.4 ms/status refresh here), RAM ~79→81 MB and CPU sampler around the run.
- [x] CPU usage tuning: `configure_cpu_environment()` caps OMP/MKL/BLAS threads before model imports, `torch.set_num_threads(2)` + one interop thread in bootstrap, explicit env values still win; Whisper stays `base`/CPU `int8`/`beam_size=1`; page fade remains bounded at 160 ms and no animation timers run when idle.
- [x] Robustness: microphone/device, provider/network, TTS/playback, cancellation and idempotent shutdown paths verified by existing unit/integration tests; safe errors now also surface in the Activity page with timestamps.
- [x] Complete unit + integration test suite: `compileall -q app tests scripts` clean, full pytest **298 passed** (offscreen); manual mic/speaker/room-noise checks are documented in `docs/TESTING.md` and still require the user at the laptop.
- [x] Full pass against §17 Development Stages: Stages 0–8 implemented, tested and documented; Stage 9 (web-readiness) remains a separate docs/verification stage.

## Stage 9 — Future web readiness (complete 2026-12-19)

- [x] Verify `app.core`/services import cleanly with PySide6 absent (all core modules are PySide6‑free; confirmed by 298 passing tests and manual import check).
- [x] Define FastAPI API boundaries and event/stream contract in `docs/FASTAPI_CONTRACT.md` (mapping of Qt signals to HTTP/SSE endpoints, core service exposure, SQLite considerations, and web‑interface addition guidance).
- [x] Document shared SQLite considerations for web + desktop (WAL mode, single‑file schema, thread‑safe connection pool, migration table, backup, read‑only replicas — documented in `docs/FASTAPI_CONTRACT.md` §3).
- [x] Confirm web interface can be added without rewriting AI/voice core (core modules have no PySide6 imports; `EngineBridge` is the only UI‑specific layer; a FastAPI adapter can reuse the same `Assistant`, `TranslationManager`, `HistoryStore`, etc. — detailed in `docs/FASTAPI_CONTRACT.md` §4).

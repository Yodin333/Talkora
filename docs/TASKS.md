# Tasks

Legend: `[x]` done & verified · `[ ]` not started · `[~]` in progress.
Current focus: Stage 5 — Wake word **complete** (automated + real ONNX measurement; human mic check pending); Stage 6 — Memory is next.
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
- [x] Activity page: timing cards, model status, RAM/CPU placeholders wired to metrics later
- [x] Settings page shell with sections: General, AI, Voice, Performance, Privacy
- [x] Keyboard shortcuts and focus states; light/dark switch
- [x] Verify UI stays responsive, animations are lightweight, Japanese/Nepali text renders
- [x] UI smoke test / screenshot review (18 Qt smoke tests + real Windows-platform dark/light review), docs updated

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

- [ ] SQLite database + schema migrations (`database.py`)
- [ ] Conversation history CRUD, search, rename, delete, ordered messages with timestamps (`history.py`)
- [ ] Personal memory CRUD + disable toggle, separate from history (`memory.py`)
- [ ] Rules for what gets saved as personal memory (not every chat)
- [ ] Wire history/memory pages to real storage
- [ ] Tests for storage, search, cascade deletes, ordering

## Stage 7 — Settings & personalization

- [ ] Persistent settings store with validation and defaults
- [ ] General (theme, startup, app language, notifications)
- [ ] AI (provider/model selection, response style, max length)
- [ ] Custom instructions + reply-language preset (Auto / English / Japanese / free-form rule) persisted and injected into the system prompt after the "You are Personal AI…" identity line (D-022)
- [ ] Voice (mic, speaker, input/output language, voice, speed, VAD sensitivity, silence timeout, wake word, mute)
- [ ] Performance (model settings, CPU/RAM, timing, debug logging)
- [ ] Privacy (memory toggle, storage controls, delete history, microphone/wake status)
- [ ] Voice previews and available Kokoro voice list (verified against actual model); per-request voice/lang/speed wired through `TTSManager` for replies and translation
- [ ] Settings persist across restart; tests

## Stage 7.5 — AI providers & translation model catalog

- [ ] OpenAI-compatible chat provider (`base_url`, model, optional API key) supporting streaming + cancellation + typed error mapping; default remains Groq; local Ollama/LM Studio endpoints supported via the same provider (app connects to user-run server, no bundled local model runtime); SSE parsing via explicit `httpx` dependency (already present transitively)
- [ ] Settings → AI provider management: choose Groq or custom/local endpoint, edit base URL/model/key, "Test connection"; API keys stored encrypted at rest with Windows DPAPI (`.env`/env override still honored); never logged/committed
- [ ] Translation model catalog: lazy online Argos package index fetch + local cache; browse available language pairs/versions with size/metadata; download/install through existing safe staging + progress/cancel and remove; pinned en↔ja entries kept as offline-safe fallback
- [ ] Expand translation language support beyond en↔ja: manual source/target selection from installed/downloadable pairs; auto-detect stays honest (Unicode script rules or explicit manual selection where detection is ambiguous); keep translation itself fully offline once models are installed
- [ ] Tests: provider streaming/cancel/error/SSE, key storage (no plaintext assertions leaking keys), catalog parsing/install/remove/offline errors, settings UI + persistence across restart

## Stage 8 — Optimization, testing, stability

- [ ] Profile speed (time to first spoken response) and RAM; document measurements before/after
- [ ] CPU usage tuning (torch threads, Whisper options, animation cost)
- [ ] Robustness: disconnected microphone, API failures, TTS errors, safe shutdown/release
- [ ] Complete unit + integration test suite; document manual hardware/network tests
- [ ] Full pass against §17 Definition of Completion

## Stage 9 — Future web readiness

- [ ] Verify `app.core`/services import cleanly with PySide6 absent
- [ ] Define FastAPI API boundaries and event/stream contract in docs
- [ ] Document shared SQLite considerations for web + desktop
- [ ] Confirm web interface can be added without rewriting AI/voice core

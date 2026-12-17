# Tasks

Legend: `[x]` done & verified · `[ ]` not started · `[~]` in progress.
Current focus: **Stage 3.5 — Offline English ↔ Japanese translation** (before Stage 4).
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

## Stage 3.5 — Offline English ↔ Japanese translation (in progress, before Stage 4)

Design/groundwork done:
- [x] Inspect existing engine/UI/Kokoro architecture and Argos Translate internals (settings env/import behavior, index/install/uninstall, stored sentencizer, package URLs)
- [x] Real Argos probe: both official models (`en_ja` v1.1, `ja_en` v1.1) work offline on CPU; cold ~3.0 s / ~1.1 s, warm ~0.07–0.16 s; realistic quality; per-model ~117–120 MB zip, ~130 MB installed
- [x] English Kokoro pipeline probe via existing worker: `lang="a"`, `voice="af_heart"` (cold 23.55 s incl. pipeline load, warm 2.91 s)
- [x] Dependency compatibility: `argostranslate==1.11.0` installs into project venv without downgrades; adds `emoji`, `minisbd`, `sacremoses`, `sentencepiece`, `stanza`
- [x] Update `PROJECT_PLAN.md`, `TASKS.md`, `DEVELOPMENT_STATUS.md`, `DECISIONS.md` with the design before coding

Implementation (planned):
- [ ] Add `argostranslate==1.11.0` to `requirements.txt`; regenerate `requirements.lock.txt`; document dependency trade-off
- [ ] `app/translation/` (PySide6-free): `language_detector.py` (en/ja auto detection; explicit error for unsupported languages such as Nepali, no silent fallback), `translator.py` (lazy Argos wrapper, storage redirected under `<data_dir>/translation`, en↔ja only, offline-safe stanza sentencizer, filesystem model status, streaming install with progress/cancel, remove), `translation_manager.py` (bounded command queues + controlled workers, text-first results, explicit speech on click, replay cache, model operations, independent of Groq)
- [ ] Share the single `TTSManager` + `AudioManager` between `Assistant` and `TranslationManager` via `bootstrap`; coordinate speech preemption so chat/voice/translation playback never overlaps; translation shutdown never kills the shared speech worker while chat/voice still needs it
- [ ] Add `Translation` page + sidebar entry + `EngineBridge` translation forwarding/signals (UI stays PySide6-only; no engine/audio logic): source/target selectors, Auto-detect + manual source, swap, clear, translate, result area, copy, speaker/replay with loading indicator, copy feedback, missing-model hints, model status/install/remove UI with progress + cancel/remove confirmation
- [ ] New icons (`languages`, `arrow-left-right`, `download`) and QSS for translation panels/progress/notice states, consistent in dark/light themes
- [ ] Unit tests: language detection; Argos wrapper with fake backend/download (status/install/remove/progress/cancel/errors, no Argos import for status); manager with fakes (text-first/no autoplay, en→ja & ja→en, auto/manual, missing models, speech generate/replay/stop/error, non-overlap, shutdown ownership, callbacks); UI tests (selectors, swap, translate/clear/copy, speaker loading/replay/error, model manage); integration tests with real manager/bridge/UI + fakes
- [ ] Real offline verification script: install models with app installer into app data dir, block network sockets, translate both directions; confirm text event arrives before any speech, no autoplay, click-only real speech via shared worker (Japanese `jf_alpha`, English `af_heart`), replay, Groq conversation untouched, errors/missing model messages, no leftover WAVs
- [ ] Full pytest + `compileall`, docs update (`DEVELOPMENT_STATUS.md`, `HANDOFF.md`, `TESTING.md`, `DECISIONS.md`, `ARCHITECTURE.md`, `CHANGELOG.md`, `README.md`, `AGENTS.md`), clean up stray probe dirs, commit on `main`

## Stage 4 — Streaming pipeline (next after translation)

- [ ] Groq streaming response with cancellation
- [ ] Sentence buffer with Japanese/English/Nepali boundary rules (no mid-sentence cuts)
- [ ] Bounded sentence queue → Kokoro worker request-id protocol
- [ ] Ordered, non-overlapping playback starting before full response completes
- [ ] Cancellation at every stage; stale audio can never play after interruption
- [ ] Timings instrumentation: capture, STT, first token, completion, first audio, total, RAM
- [ ] Error handling for network/API/TTS failures without crashing

## Stage 5 — Wake word

- [ ] Compare and select lightweight local engine (openWakeWord vs Porcupine vs Vosk — see D-006)
- [ ] Mic active indicator + mute/disable controls; mic inactive when feature disabled
- [ ] Wake detection separate from normal STT; configurable/selectable wake phrase where supported
- [ ] False-activation and CPU usage measurements
- [ ] Push-to-talk / manual activation fallback

## Stage 6 — Memory

- [ ] SQLite database + schema migrations (`database.py`)
- [ ] Conversation history CRUD, search, rename, delete, ordered messages with timestamps (`history.py`)
- [ ] Personal memory CRUD + disable toggle, separate from history (`memory.py`)
- [ ] Rules for what gets saved as personal memory (not every chat)
- [ ] Wire history/memory pages to real storage
- [ ] Tests for storage, search, cascade deletes, ordering

## Stage 7 — Settings

- [ ] Persistent settings store with validation and defaults
- [ ] General (theme, startup, app language, notifications)
- [ ] AI (provider, model, response style, max length)
- [ ] Voice (mic, speaker, input/output language, voice, speed, VAD sensitivity, silence timeout, wake word, mute)
- [ ] Performance (model settings, CPU/RAM, timing, debug logging)
- [ ] Privacy (memory toggle, storage controls, delete history, microphone/wake status)
- [ ] Voice previews and available Kokoro voice list (verified against actual model)
- [ ] Settings persist across restart; tests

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

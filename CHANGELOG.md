# Changelog

All notable changes to Personal AI are recorded here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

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

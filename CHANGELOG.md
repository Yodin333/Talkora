# Changelog

All notable changes to Personal AI are recorded here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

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

- Stage 3 voice integration (real microphone/VAD/STT/Groq/Kokoro), streaming
  pipeline, wake word, SQLite memory/history, persistent settings, optimization
  and web-readiness.

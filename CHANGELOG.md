# Changelog

All notable changes to Personal AI are recorded here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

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

- Stage 2 desktop interface, voice integration, streaming, wake word, memory,
  settings, optimization and web-readiness.

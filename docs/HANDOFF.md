# Handoff — Personal AI

**Date:** 2026-12-17
**Session covered:** Stage 0 (inspection) + Stage 1 (initialization)
**Repository:** `C:\Users\user\Desktop\AI assistent` (Git, branch `main`)

## TL;DR for the next agent

The project is initialized, dependencies are installed and verified, and the
docs are complete. **Nothing of the actual app is built yet.** The next task is
**Stage 2 — Desktop UI** (PySide6), per `docs/TASKS.md` and the user's master
prompt. Before starting, read `AGENTS.md`, this file, `DEVELOPMENT_STATUS.md`,
`TASKS.md`, then `ARCHITECTURE.md` + `DESIGN_SYSTEM.md`. Show the user progress
in short, simple steps.

## What was done this session

1. Read both spec documents (`Desktop\Document1.txt`, `Desktop\Document2.txt`)
   and all existing prototype code:
   - `Desktop\japanese-voice-ai\ai_test.py` — working single-file voice loop:
     16 kHz/512-frame mic → Silero VAD (threshold 0.5, 0.7 s silence, 8-chunk
     pre-roll) → Faster-Whisper `base` int8 → Groq `openai/gpt-oss-20b` →
     Kokoro worker subprocess → `sd.play` with barge-in while playing.
   - `Desktop\japanese-voice-ai\speech_test.py` — simple Whisper mic test.
   - `Desktop\kokoro-tts\tts_worker.py` — persistent Kokoro worker: JSON line
     text in on stdin, `KPipeline(lang_code='j')`, voice `jf_alpha`, speed 1.0,
     writes `japanese-voice-ai\response.wav`, prints `DONE`/`ERROR` on stdout.
2. Exported `pip freeze` of both original envs into
   `docs/dependency-snapshots/` and merged them (see
   `docs/DEPENDENCY_MIGRATION.md` for the 8 conflict resolutions).
3. Created the full folder tree and files in `C:\Users\user\Desktop\AI assistent`:
   docs (all 8 shared docs + migration report), `AGENTS.md`, `README.md`,
   `CHANGELOG.md`, `requirements*.txt`, `.env.example`, `.gitignore`, `main.py`,
   `app/` packages, `tests/`, `assets/`.
4. Implemented `app/core/config.py` (paths + `.env` loading) and 7 unit tests in
   `tests/unit/test_config.py` — all pass.
5. Created `venv/` with Python 3.11.9 and installed the unified stack +
   `PySide6==6.12.1` + `pytest==9.2.0` (124 packages, `requirements.lock.txt`).
6. Verified in the new venv: all key imports, PySide6 offscreen app creation,
   Silero VAD, Whisper transcription of `kokoro-tts\audio\japanese_full.wav`
   (Japanese detected), Kokoro Japanese synthesis (3.08 s audio), sounddevice
   device enumeration.
7. Initialized Git, committed Stage 1 (see `git log`).

## What is verified vs not

- **Verified:** environment, imports, VAD/Whisper/Kokoro functional smoke tests,
  unit tests, PySide6 offscreen startup.
- **Not verified yet:** real desktop window rendering, live mic/speaker usage,
  barge-in echo behavior, live Groq calls (no key was placed in the project),
  and of course every feature from Stage 2 onward.

## Important paths & commands

```powershell
cd "C:\Users\user\Desktop\AI assistent"

# Always use the project venv
.\venv\Scripts\python.exe main.py
.\venv\Scripts\python.exe -m pytest

# Activate interactively
.\venv\Scripts\Activate.ps1

# Git
git status
git log --oneline -5
```

- Original prototypes (read-only, never modify):
  `C:\Users\user\Desktop\japanese-voice-ai`, `C:\Users\user\Desktop\kokoro-tts`
- User's Groq key exists only in `japanese-voice-ai\.env`; the new project has
  only `.env.example`. **Do not copy the key or print it.** The user will create
  the project `.env` themselves (or explicitly ask to copy it).
- HF model caches used by tests already exist in
  `%USERPROFILE%\.cache\huggingface\hub` (`faster-whisper-base`, `Kokoro-82M`).

## Gotchas discovered

- Default PowerShell console is cp1252: printing Japanese from Python raises
  `UnicodeEncodeError`. Use `$env:PYTHONIOENCODING='utf-8'` for CLI checks; Qt UI
  is fine.
- `pip install` of `en_core_web_sm` from its GitHub URL fails with a 0-byte
  download/hash mismatch; use `curl.exe -L` + local wheel (it's already
  installed in `venv/`). Docs have the command.
- `KPipeline` prints non-protocol output; worker stdout must stay protocol-only
  (redirect library stdout to stderr as the prototype does).
- Folder name contains a space — quote paths in PowerShell.
- Disk is tight-ish (~6 GB free before install, venv ≈ 2.25 GB). Avoid
  reinstalling large packages unnecessarily; don't delete caches without asking.

## Suggested first steps for Stage 2 (Desktop UI)

1. Skim `docs/DESIGN_SYSTEM.md` + `ARCHITECTURE.md` §4 (interface modules).
2. Create theme tokens/QSS (`app/interface/themes/`) with dark default + light.
3. Build `app/interface/main_window.py` with sidebar navigation: New conversation,
   Chat history, Voice mode, Memory, Activity, Settings; stacked pages; top bar.
4. Build reusable components (`MessageBubble`, `ChatComposer`, `Waveform`,
   `StatusPill`, `EmptyState`, `ConfirmDialog`) and wire pages with **static/mock
   data only** (no AI/audio integration yet — that's Stages 3–4).
5. Verify: `.\venv\Scripts\python.exe main.py` opens the window; pages switch;
   theme toggle works; animations idle when inactive; Japanese/Nepali text renders.
6. Update `TASKS.md`, `DEVELOPMENT_STATUS.md`, `TESTING.md`, `HANDOFF.md`,
   `CHANGELOG.md`; commit. Then report to the user and ask to review before Stage 3.

## Open questions / notes for the user

- The user may want to review the scaffold before Stage 2 starts (per master
  prompt §20: "Do not begin implementing the full application until the user has
  reviewed the initial structure and setup").
- Project `.env` still needs the user's `GROQ_API_KEY` before live AI works
  (Stage 3+); not needed for Stage 2 UI.

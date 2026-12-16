# AGENTS.md — Shared instructions for coding agents

This repository is developed by multiple coding agents (OpenCode, Antigravity,
or others). **Do not keep important knowledge in chat history only.** Everything
needed to continue belongs in this repository.

## Read first (every session)

1. `AGENTS.md` (this file)
2. `docs/HANDOFF.md`
3. `docs/DEVELOPMENT_STATUS.md`
4. `docs/TASKS.md`
5. `docs/DECISIONS.md`
6. `docs/ARCHITECTURE.md` before touching code

## Project at a glance

- **Product:** Personal AI — Windows desktop voice + text assistant (PySide6).
- **Project root:** `C:\Users\user\Desktop\AI assistent` (note the space; the
  folder name was chosen by the user).
- **Python:** 3.11.9 in the project-local `venv/` — always run code with
  `.\venv\Scripts\python.exe`.
- **Status:** Stage 0, 1 and 2 complete (desktop UI preview with mock data).
  **Stage 3 (existing voice integration) is next.**
- **Spec sources:** `Desktop\Document1.txt` (specification) and
  `Desktop\Document2.txt` (master prompt). Their requirements are summarized in
  `docs/PROJECT_PLAN.md` and `docs/ARCHITECTURE.md`.

## Hard rules

1. **Never modify or delete** `C:\Users\user\Desktop\japanese-voice-ai` or
   `C:\Users\user\Desktop\kokoro-tts` (original working prototypes and their
   environments are read-only references).
2. Never copy their `.env` secrets, `venv`/`.venv` folders, caches or generated
   audio into this repository.
3. **Never commit or log secrets.** `.env` is git-ignored; only `.env.example`
   is tracked. Never print API keys or `.env` values in terminal output or logs.
4. Do not create files outside the project root without explicit user approval.
5. Do not let two agents edit the same working tree at once. Check
   `git status` before making changes. Never overwrite uncommitted work from
   another agent.
6. Do not mark work complete unless it works, is tested, handles errors, and
   documentation is updated.
7. Do not use placeholder implementations for core features and do not claim
   performance gains without measurements.
8. Do not add paid services, large local LLMs or unnecessary dependencies
   without explaining the trade-off and getting approval.

## Environment commands (PowerShell)

```powershell
cd "C:\Users\user\Desktop\AI assistent"

# Run Python inside the project venv (do not rely on global python)
.\venv\Scripts\python.exe main.py
.\venv\Scripts\python.exe -m pytest

# Install/refresh dependencies (keep both files in sync + documented)
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
# After changing dependencies, regenerate the lock and update docs/DECISIONS.md:
.\venv\Scripts\python.exe -m pip freeze > requirements.lock.txt
```

- Activate in an interactive shell: `.\venv\Scripts\Activate.ps1`
- Console encoding: use UTF-8 when printing Japanese (`$env:PYTHONIOENCODING='utf-8'`).
  Default Windows cp1252 consoles raise `UnicodeEncodeError` on Japanese text.

## Architecture rules

Dependency direction (never reverse it):

```
app.interface  →  app.core  →  app.voice / app.ai / app.storage
```

- `app.core` and all services must stay **independent of PySide6** (future
  FastAPI web backend reuses them).
- The UI must never call `sounddevice`, Whisper, Groq or Kokoro directly; it
  sends commands to core services and renders state/events.
- One central `AudioManager` owns microphone/speaker resources. No other module
  opens audio devices independently.
- Load models once (Whisper, Silero, Kokoro worker, Kokoro pipeline). Reuse
  across requests.
- Use bounded queues, controlled workers/processes, explicit cancellation and
  safe shutdown. No uncontrolled thread creation.
- Speech streaming is **sentence-level** (Groq text stream → sentence buffer →
  persistent Kokoro worker → ordered playback). Never call it token-level audio
  streaming.
- Keep modules cohesive and reasonably small; no giant single-file UI.

## Working style (user preferences)

- Short, simple explanations; step-by-step guidance; practical instructions.
- Complete working code rather than scattered fragments.
- At the end of each stage report: what was created, what works, what was
  tested, what still needs work, known problems, next stage.

## Documentation workflow (every meaningful session)

Update before finishing:

- `docs/TASKS.md` — check off completed tasks, add new ones
- `docs/DEVELOPMENT_STATUS.md` — current state, timings, known issues
- `docs/DECISIONS.md` — any important technical decision + trade-offs
- `docs/TESTING.md` — what was tested and results
- `docs/HANDOFF.md` — clear summary for the next agent
- `CHANGELOG.md` — user-visible changes

Then check `git status` and commit completed milestones on `main` (or a feature
branch) when safe. Git identity is configured globally on this machine.

## Current next step

**Stage 3 — Existing voice integration** (see `docs/TASKS.md` and
`docs/HANDOFF.md`): port microphone capture, Silero VAD, Faster-Whisper, Groq
provider, Kokoro persistent worker and `AudioManager` into PySide6-free
packages, then connect them to the Stage 2 UI through a Qt adapter. Stage 2
(desktop UI preview, mock data) is complete; check with the user before
replacing the preview/demo data with live engine state.

## Known gotchas

- pip fails downloading `en_core_web_sm` from GitHub with a hash mismatch /
  0-byte file; download with `curl.exe -L` and install the local wheel (see
  `docs/DEPENDENCY_MIGRATION.md`). It is already installed in `venv/`.
- Kokoro's `KPipeline` prints to stdout; in any Kokoro worker keep **stdout
  reserved for protocol messages** and redirect library output to stderr
  (existing worker does this with `contextlib.redirect_stdout(sys.stderr)`).
- Torch in `venv/` is CPU-only (`2.15.0+cpu`); target hardware has no discrete GPU.
- `venv/` already includes `PySide6_Addons`/`PySide6_WebEngine` pulled by the
  `PySide6` meta-package; do not add extra Qt packages.
- Qt UI theming: connect `ThemeManager.theme_changed` only to **bound methods**
  of QObject widgets, never lambdas that capture widgets — deleted widgets
  (chat bubbles, cards) would otherwise raise `RuntimeError` on theme switch.
- Qt `offscreen` platform has no system fonts on this machine (screenshots show
  missing-glyph boxes). Automated UI tests run offscreen; visual checks need the
  default `windows` platform.
- UI tests (`tests/unit/test_ui_smoke.py`) flush deferred deletes in teardown;
  keep that or old windows pile up and slow later tests.

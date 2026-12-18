# AGENTS.md — Shared instructions for coding agents

This repository is developed by multiple coding agents (OpenCode, Antigravity,
or others). **Do not keep important knowledge in chat history only.** Everything
needed to continue belongs in this repository.

## Read first (every session)

1. `AGENTS.md` (this file)
2. `AGENT_HANDOFF.md`
3. `IMPLEMENTATION_PLAN.md`
4. `PROJECT_SPEC.md`
5. `docs/HANDOFF.md`
6. `docs/DEVELOPMENT_STATUS.md`
7. `docs/TASKS.md`
8. `docs/DECISIONS.md`
9. `docs/ARCHITECTURE.md` before touching code

## Project at a glance

- **Product:** Personal AI — Windows desktop voice + text assistant (PySide6).
- **Project root:** `C:\Users\user\Desktop\AI assistent` (note the space; the
  folder name was chosen by the user).
- **Python:** 3.11.9 in the project-local `venv/` — always run code with
  `.\venv\Scripts\python.exe`.
- **Status:** Stages 0–7 implemented (Stage 7 = persistent validated settings
  store with 30+ settings across General/AI/Voice/Performance/Privacy, custom
  instructions + reply-language injection after identity line (D-022), 16
  verified Kokoro voices with speed/lang, VAD/silence/wake runtime controls,
  all wired through EngineBridge; Stage 6 = SQLite conversation history
  + personal memory with CRUD, search, soft/hard delete, restore, provider-format
  context window, memory toggle persisted in `app_settings`; Stage 5 = local
  openWakeWord wake word with built-in phrase catalog, `awaiting_wake` session
  loop, live mic indicator, enable/disable/mute, Push to talk fallback, and
  real ONNX CPU/false-activation measurements; Stage 4 = sentence-level
  streaming reply → speech with cancellable `stream_chat`, `SentenceBuffer`
  ja/en/ne, bounded queue/audio pipeline, ordered playback, timing events).
  **266 tests passing**. Typed replies can be text-only (default) or text +
  spoken voice via the composer toggle (D-024). Live Groq streaming smoke
  passed 2026-12-17/18 (9 deltas, first token ~1.8 s); wake measurements
  2026-12-18 recorded in D-028 / `docs/TESTING.md`. Human microphone / wake
  room-noise / speakers-vs-headphones check still recommended. **Stage 7.5
  (Providers & translation catalog) is next.** Activity page still uses in-memory
  sample data.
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
app.interface  →  app.core  →  app.voice / app.ai / app.translation / app.storage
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

- `AGENT_HANDOFF.md` — exact current progress, modified files, unfinished work, next steps
- `IMPLEMENTATION_PLAN.md` — completed/pending stages and tasks, test baseline
- `PROJECT_SPEC.md` — requirements, architecture, or decision changes
- `docs/TASKS.md` — check off completed tasks, add new ones
- `docs/DEVELOPMENT_STATUS.md` — current state, timings, known issues
- `docs/DECISIONS.md` — any important technical decision + trade-offs
- `docs/TESTING.md` — what was tested and results
- `docs/HANDOFF.md` — clear summary for the next agent
- `CHANGELOG.md` — user-visible changes

Then check `git status` and commit completed milestones on `main` (or a feature
branch) when safe. Git identity is configured globally on this machine.

## Current next step

**Stage 6 — Memory** (see `docs/TASKS.md` and `docs/HANDOFF.md`): SQLite
conversation/history + personal memory CRUD, search/rename/delete, memory
toggle, wire History/Memory pages to real storage, tests and docs. Stage 5
(wake word) is complete and tested; its engine sits behind the PySide6-free
`app/voice/wake_word.py` interface (D-028). A human hardware check (real
microphone voice loop, wake false activations on room noise, barge-in on laptop
speakers vs headphones) is still worth doing and recording in
`docs/TESTING.md` when the user is at the laptop. Keep the “You are Personal
AI…” identity line in the system prompt (D-022). Never log/commit `.env` or
secrets; never modify the prototype folders.

Stage 5 wake-word gotchas: openWakeWord requires int16-PCM-range frames (keep
`_to_int16` scaling), models download once on first Voice session, and wake
wait audio must never reach VAD/STT/provider. Stage 3/5 details, file map and
gotchas are in `docs/HANDOFF.md`; do not re-port the voice engine — it exists
and is tested.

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
- UI tests (`tests/unit/test_ui_smoke.py`) and the real-window integration
  tests (`tests/integration/test_ui_engine_integration.py`) must `deleteLater()`
  their `MainWindow` and flush deferred deletes (`sendPostedEvents(None,
  DeferredDelete)`) in teardown; otherwise hidden windows pile up and every
  later `theme.apply()` becomes ~10× slower.
- Raw-source UI test: `app/interface/main_window.py` and `bridge.py` must not
  contain the strings `sounddevice`, `faster_whisper`, `groq`, `kokoro`,
  `sqlite3` even in comments/docstrings. `main_window.run()` imports
  `app.core.bootstrap.create_assistant` lazily (local import).
- Windows PowerShell 5.1 `$OutputEncoding` is ASCII by default: piping Japanese
  via a here-string into `python -` turns text into `?`. Set
  `$OutputEncoding = [System.Text.UTF8Encoding]::new($false)` first, or run a
  script file / `-c`.
- Stage 3 voice engine: `Assistant` is non-streaming (one provider `complete()`
  + one `tts.synthesize()` per reply) with one worker thread, bounded command
  queue and helper threads polled every 50 ms. First Kokoro synthesis includes
  a one-time pipeline load (26–43 s measured); warmup runs in a background
  thread when a configured voice session starts.
- No echo cancellation: barge-in listens through the mic while speaking, so
  open speakers can self-trigger; headphones are the documented default.
- Project `.env` now exists locally (git-ignored) with `GROQ_API_KEY`, copied
  from `japanese-voice-ai\.env` with the user's explicit approval (2026-12-17);
  never print/log/commit it, and never re-copy secrets from the prototype
  folders. Live voice/barge-in verification used real Silero/Whisper/Kokoro/Groq
  with a fake mic fed by real Kokoro-synthesized speech (no human voice yet).

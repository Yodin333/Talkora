# Personal AI

A fast, reliable, multilingual personal AI voice assistant for Windows — with a
polished PySide6 desktop interface, local speech recognition (Faster-Whisper),
local voice activity detection (Silero VAD), Groq streaming AI responses, local
Japanese speech generation (Kokoro TTS), interruption, wake word, conversation
history and personal memory.

> **Current status: Stage 0, 1 and 2 complete — interactive desktop UI preview.**
> The UI runs with demo/mock data (simulated replies, sample timings, in-memory
> history and memory). Real voice, AI, storage and persistent settings arrive in
> Stages 3–7. See [`docs/DEVELOPMENT_STATUS.md`](docs/DEVELOPMENT_STATUS.md) and
> [`docs/TASKS.md`](docs/TASKS.md).

## Project location

```
C:\Users\user\Desktop\AI assistent
```

The original working prototypes on the Desktop (`japanese-voice-ai` and
`kokoro-tts`) are **read-only references** and are never modified by this
project.

## Requirements

- Windows 10/11 (x64), 8 GB RAM target, CPU-first operation
- Python **3.11.9** (existing installation via `py -3.11`)
- Internet connection for Groq AI
- A Groq API key (your own — never commit it)

## Environment setup (Windows PowerShell)

The project already has a virtual environment at `venv/` with all dependencies
installed. To use it:

```powershell
cd "C:\Users\user\Desktop\AI assistent"
.\venv\Scripts\Activate.ps1
```

To recreate the environment from scratch:

```powershell
py -3.11 -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install -r requirements.lock.txt
```

- `requirements.txt` — direct runtime dependencies (pinned to verified versions)
- `requirements-dev.txt` — runtime + test tools (`pytest`)
- `requirements.lock.txt` — full transitive lock that was actually installed and verified

> Note: installing `requirements.lock.txt` also needs the spaCy English model
> `en_core_web_sm` (used by Kokoro's English text processing). pip may fail on
> the GitHub redirect with a 0-byte download; if so download the wheel manually
> (see `docs/DEPENDENCY_MIGRATION.md`).

## Configuration

Never commit secrets. Copy the template and fill in your own key:

```powershell
Copy-Item .env.example .env
notepad .env
```

`.env` is ignored by Git. See `.env.example` for the supported variables.

## Running

```powershell
.\venv\Scripts\python.exe main.py
```

This opens the **Personal AI** desktop window (UI preview, no API key needed).
Useful shortcuts: `Ctrl+N` new conversation, `Ctrl+1…6` switch pages, `Ctrl+M`
mute microphone in Voice mode, `Enter` send / `Shift+Enter` new line.

> The preview uses in-memory demo data only — history and memories reset when
> you close the app, and replies are simulated. Live AI/speech start in Stage 3
> (which needs your `GROQ_API_KEY` in `.env`).

## Running tests

```powershell
.\venv\Scripts\python.exe -m pytest
```

## Project layout

```
AI assistent/
├── AGENTS.md                  # Shared instructions for every coding agent
├── README.md
├── CHANGELOG.md
├── main.py                    # Application entry point
├── requirements.txt           # Direct runtime dependencies
├── requirements-dev.txt       # + pytest
├── requirements.lock.txt      # Full tested lock
├── .env.example               # Environment template (copy to .env)
├── .gitignore
├── docs/
│   ├── PROJECT_PLAN.md        # Scope, stages, roadmap, risks
│   ├── ARCHITECTURE.md        # Layers, data flow, threading, storage, API boundary
│   ├── DESIGN_SYSTEM.md       # Colors, typography, spacing, motion, components
│   ├── DEVELOPMENT_STATUS.md  # What exists, what works, what is left
│   ├── TASKS.md               # Living task list by stage
│   ├── DECISIONS.md           # Technical decisions and trade-offs
│   ├── TESTING.md             # Test strategy and verification results
│   ├── HANDOFF.md             # Summary for the next coding agent
│   ├── DEPENDENCY_MIGRATION.md
│   └── dependency-snapshots/  # pip freeze of the two original environments
├── app/
│   ├── core/                  # config.py (paths + .env); events/logging/assistant later
│   ├── interface/             # main_window, pages, components, themes, icons, mock_data
│   ├── voice/                 # microphone, vad, stt, tts, audio_manager, wake_word (Stage 3+)
│   ├── ai/                    # providers, streaming, conversation, prompts (Stage 3+)
│   └── storage/               # database, history, memory (Stage 6)
├── assets/
│   ├── icons/                 # 27 line SVG icons, recolored per theme
│   └── sounds/
├── tests/
│   ├── unit/
│   └── integration/
└── venv/                      # Local virtual environment (ignored by Git)
```

## How the pieces fit

```
Microphone → Silero VAD → Faster-Whisper → Groq (streaming text)
                                                ↓ sentence buffer
Speaker ← AudioManager ← Kokoro worker (sentence-level TTS, 24 kHz)
```

The interface only talks to the core service layer. The core layer never imports
PySide6, so a future FastAPI backend and web frontend can reuse it unchanged.

## Documentation index

| Document | Purpose |
|---|---|
| [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md) | Scope, priorities, stages, risks |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Technical design and module contracts |
| [docs/DESIGN_SYSTEM.md](docs/DESIGN_SYSTEM.md) | Visual language and UI states |
| [docs/DEVELOPMENT_STATUS.md](docs/DEVELOPMENT_STATUS.md) | Current verified state |
| [docs/TASKS.md](docs/TASKS.md) | Task list and next work |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decisions, alternatives, trade-offs |
| [docs/TESTING.md](docs/TESTING.md) | Test plan and results |
| [docs/HANDOFF.md](docs/HANDOFF.md) | Handoff for the next agent/session |
| [docs/DEPENDENCY_MIGRATION.md](docs/DEPENDENCY_MIGRATION.md) | How the venv was unified |
| [AGENTS.md](AGENTS.md) | Rules every coding agent must follow |

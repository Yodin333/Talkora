# Personal AI

A fast, reliable, multilingual personal AI voice assistant for Windows — with a
polished PySide6 desktop interface, local speech recognition (Faster-Whisper),
local voice activity detection (Silero VAD), Groq streaming AI responses, local
Japanese speech generation (Kokoro TTS), interruption, wake word, conversation
history and personal memory.

> **Current status: Stages 0–7 implemented — live streaming text chat, Voice
> mode with local wake word (openWakeWord: Hey Jarvis default / Alexa / Hey
> Mycroft / Hey Rhasspy + Push to talk fallback, live mic indicator and
> enable/disable), offline English ↔ Japanese translation, SQLite-backed
> conversation history + personal memory, and full persistent settings with
> custom instructions, selectable Kokoro voices, and runtime voice/AI controls.**
> Chat and Voice mode use the real engine (Groq streaming, Silero VAD,
> Faster-Whisper, Kokoro TTS) when `GROQ_API_KEY` is set in `.env`; without a
> key Voice mode shows a clear missing-key message. Typed messages are answered
> as text only by default, or as text + spoken voice with the composer's "Text
> only / Text + voice" toggle. Wake-word models (~3.6 MB ONNX) download once on
> first voice use into `%LOCALAPPDATA%\PersonalAI\wakeword\models`; audio
> scoring stays local. **Translation** runs 100% offline via Argos Translate
> (`en ↔ ja` only, one-time model download in the app) with click-only Kokoro
> speech sharing the single speech worker. **History and Memory pages now use
> real SQLite storage (Stage 6 complete); Settings page fully persistent (Stage 7 complete); Activity page shows live timing/error/status data from real engine events (Stage 8 complete).** See
> [`docs/DEVELOPMENT_STATUS.md`](docs/DEVELOPMENT_STATUS.md) and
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

Wake-word usage needs a one-time internet connection on the first Voice session
to download the ~3.6 MB openWakeWord ONNX models into the per-user data folder
(`%LOCALAPPDATA%\PersonalAI\wakeword\models`); afterwards detection is local.
If that download/load fails, the app keeps working with the Push to talk
button and a clear message.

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

This opens the **Personal AI** desktop window. Useful shortcuts: `Ctrl+N` new
conversation, `Ctrl+1…7` switch pages, `Ctrl+M` mute microphone in Voice mode,
`Enter` send / `Shift+Enter` new line (`Ctrl+Enter` translates on the
Translation page). Open **Voice mode** to start a voice session (microphone
opens only while that page is open). Open **Translation** for offline English ↔
Japanese translation and click-only speech (models download once in **Offline
models** and then work without internet).

> **Chat** needs `GROQ_API_KEY` in `.env` for live replies; without it an error
> bubble explains what to add. **Voice mode** also needs the key (it shows a
> “Try again” button). Speech recognition and speech generation run locally
> with Silero, Faster-Whisper and Kokoro; the first voice reply is slow because
> models load once. Conversations/history/memories are still in-memory and
> reset on exit (Stage 6 adds SQLite). Use headphones for voice mode — there is
> no echo cancellation yet.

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
│   ├── core/                  # config, events, assistant orchestrator, bootstrap
│   ├── interface/             # main_window, bridge, pages, components, themes, icons, mock_data
│   ├── voice/                 # microphone, vad, speech_to_text, tts_worker, text_to_speech, audio_manager, errors
│   ├── translation/           # offline en<->ja Argos wrapper, language_detector, translation_manager, errors
│   ├── ai/                    # prompts, providers/ (base, groq_provider); streaming in Stage 4
│   └── storage/               # database, history, memory (Stage 6)
├── assets/
│   ├── icons/                 # 31 line SVG icons, recolored per theme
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

Stage 3 currently does this **non-streaming** (one full reply, then one Kokoro
synthesis of the whole reply); Stage 4 replaces the text step with streaming +
sentence-level TTS. The interface only talks to the core service layer through
`EngineBridge`. The core layer never imports PySide6, so a future FastAPI
backend and web frontend can reuse it unchanged.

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

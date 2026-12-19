# Personal AI

A fast, multilingual personal AI voice assistant for Windows. It combines local speech recognition, wake-word detection, and text-to-speech with configurable AI providers — all through a polished PySide6 desktop interface.

Personal AI is designed for natural voice conversations: speak and get spoken replies in real time, interrupt the assistant at any moment (barge-in), or type messages for text-only or text-plus-voice replies. Everything runs on your machine except the AI provider itself, so speech recognition, VAD, wake-word detection, and speech generation stay local and offline once the models are downloaded.

## Features

**Voice conversations**  
- Real-time voice chat: microphone → local wake word or push-to-talk → VAD → speech-to-text → AI reply → local text-to-speech → speaker playback.  
- Wake-word activation with built-in phrases (Hey Jarvis, Alexa, Hey Mycroft, Hey Rhasspy). Detection runs entirely on your computer.  
- Push-to-talk fallback for manual microphone activation without a wake phrase.  
- Conversation history preserved between restarts (SQLite, optional).  
- Personal memory: save explicit facts that are injected into AI replies.  

**Continuous listening & controls**  
- Continuous listening: stay in conversation across multiple turns without repeating the wake phrase. Toggle on or off from the Voice page or Settings.  
- Barge-in (interrupt while speaking) — configurable on/off. When off, the AI finishes speaking before listening again.  
- **Stop Speaking:** stop playback only; the conversation stays active.  
- **Mute Microphone:** temporarily disable input (Ctrl+M).  
- **End Conversation:** stop playback, close the mic, cancel pending operations, and return to wake-word wait or idle.  

**Multilingual support**  
- Speech recognition: Auto-detect, English, Japanese, or Nepali.  
- AI response language: Auto, English, Japanese, Nepali, or Custom.  
- Combine input and output languages freely — for example, speak English and receive Japanese, or speak Japanese and receive English.  
- Custom instructions set personality and tone, but never override an explicit reply-language choice.  

**AI provider & model configuration**  
- Provider-agnostic AI backend — Groq is the default, but you can add and switch between multiple saved connections.  
- Supported provider types include OpenAI-compatible APIs (cloud or user-run local endpoints such as Ollama/LM Studio), Google Gemini, Cohere, Cloudflare Workers AI, and more.  
- Add, edit, test, activate, or delete connections at runtime without restarting.  
- API keys are encrypted at rest with Windows DPAPI and never shown after saving.  

**Text-to-speech**  
- Local Kokoro TTS with selectable voices and adjustable speed.  
- Voices are matched to the chosen reply language (English-capable voices for English, Japanese voices for Japanese).  
- Shared speech worker so chat, voice, and translation audio never overlap.  

**Offline translation (English ↔ Japanese)**  
- Dedicated Translation page, independent of AI providers and conversation history.  
- Text-first results with click-only local speech via Kokoro.  
- Browse, install, and remove additional Argos translation language pairs through the model catalog; translation works offline once models are installed.  

**Interface**  
- Dark (default) and light themes, switchable live.  
- Keyboard shortcuts: Ctrl+N new conversation, Ctrl+1…7 switch pages, Ctrl+M mute microphone.  
- Activity page shows live per-turn timings (capture, STT, first token, completion, first audio, total), RAM and CPU.  

## Supported languages

**Speech recognition and AI response languages:**  
- English  
- Japanese  
- Nepali (text detection supported; spoken TTS voices are limited)  

Auto-detect is available for speech recognition. Reply language defaults to responding naturally in the detected input language, or you can choose a fixed output language independently.  

> Note: Nepali is supported as a recognition language, but Kokoro TTS does not currently ship Nepali voices. Japanese output uses `jf_*` voices; English output uses `af_*` voices.  

## Technology stack

**Desktop UI**  
- PySide6 6.12.1 — dark and light themes, Qt widgets  

**Speech recognition**  
- Faster-Whisper 1.2.1 (`base`, CPU, int8)  
- Silero VAD 6.3 (voice activity detection)  

**AI providers**  
- Groq API (`openai/gpt-oss-20b` default)  
- OpenAI-compatible endpoints (httpx 0.29.0) — including user-run Ollama/LM Studio  
- Google Gemini, Cohere v2, Cloudflare Workers AI adapters  

**Text-to-speech**  
- Kokoro 0.9.4 (KPipeline, local persistent subprocess)  

**Offline translation**  
- Argos Translate 1.11.0 (English ↔ Japanese, CPU)  

**Runtime**  
- Python 3.11.9, PyTorch CPU 2.15.0  
- SoundDevice 0.5.6 / SoundFile 0.14.0 — audio I/O  
- openWakeWord 0.6.0 — local wake-word detection  

**Storage**  
- SQLite (WAL mode) — conversation history, personal memory, settings  

**Tests**  
- pytest 9.2.0  

## Screenshots

Application screenshots will go here. Add images to `assets/screenshots/` and reference them:

```markdown
<img width="1366" height="768" alt="image" src="https://github.com/user-attachments/assets/c1694e10-8c79-49ab-b9a1-dae0575b94b9" />

 
![Chat page](assets/screenshots/chat.png)  
![Settings page](assets/screenshots/settings.png)
```

No screenshots are currently included in the repository. Contributions welcome.

## Installation and setup

### Prerequisites  
- Windows 10 or 11 (x64)  
- Python 3.11.9  
- 8 GB RAM recommended (CPU-first; no discrete GPU required)  
- Internet connection for Groq AI and one-time model downloads  

### Install  
Clone the repository, then create and activate the virtual environment:

```powershell
git clone <your-fork-url>
cd "AI assistent"
py -3.11 -m venv venv
.\\venv\\Scripts\\Activate.ps1
.\\venv\\Scripts\\python.exe -m pip install --upgrade pip
.\\venv\\Scripts\\python.exe -m pip install -r requirements.lock.txt
```

### Configure AI provider  
Never commit API keys. Copy the template and add your own:

```powershell
Copy-Item .env.example .env
notepad .env
```

Add your Groq API key (get one at https://console.groq.com/keys):

```text
GROQ_API_KEY=your_key_here
```

`.env` is git-ignored and never tracked. Additional provider connections can be added later from Settings → AI without editing `.env`.

### Run  
```powershell
.\\venv\\Scripts\\python.exe main.py
```

This opens the Personal AI desktop window. Use Voice mode for spoken conversations, Chat for text, Translation for offline English ↔ Japanese translation, and Settings to configure providers, voices, and preferences.

## Usage guide

1. **Start a voice session:** Open Voice mode. If wake word is enabled, say the wake phrase (e.g. "Hey Jarvis"); otherwise click Push to talk.  
2. **Speak:** Your utterance is transcribed locally and sent to the AI provider.  
3. **Listen:** The assistant replies through your speakers. Interrupt anytime by speaking (barge-in) or click Stop Speaking.  
4. **Type a reply:** In Chat mode, type a message. Choose "Text only" (default) or "Text + voice" to also hear the reply spoken.  
5. **Change provider/model:** Open Settings → AI to add, test, or activate a different AI connection.  
6. **Change voice/speed:** Open Settings → Voice to select a Kokoro voice and adjust speech speed.  
7. **Translate:** Open Translation for offline English ↔ Japanese text and click-only speech.  
8. **View history/memory:** Open History or Memory to review past conversations and saved personal facts.  

## Project structure  

```  
AI assistent/  
├── main.py              # Application entry point  
├── README.md  
├── CHANGELOG.md  
├── requirements.txt     # Direct runtime dependencies  
├── requirements-dev.txt # Runtime + test tools  
├── requirements.lock.txt# Full tested dependency lock  
├── .env.example         # Environment template (copy to .env)  
├── .gitignore  
├── AGENTS.md            # Coding-agent instructions (internal)  
├── app/  
│   ├── core/            # Orchestrator, settings, bootstrap, config, events  
│   ├── interface/       # PySide6 UI: windows, pages, components, themes  
│   ├── voice/           # Microphone, VAD, STT, TTS, audio manager, wake word  
│   ├── ai/              # Prompts, providers, streaming  
│   ├── translation/     # Offline Argos translation  
│   └── storage/         # SQLite database, history, memory, secrets  
├── assets/  
│   ├── icons/           # SVG line icons  
│   └── sounds/          # Optional sound cues  
├── docs/                # Internal development documentation  
├── scripts/             # QA and profiling helpers  
└── tests/  
    ├── unit/  
    └── integration/  
```  

`venv/` is the local virtual environment and is not tracked by Git.  

## Roadmap  

The following items are planned but not yet implemented:  

- **Human hardware verification:** real microphone wake-word activation, room noise false-wake testing, and barge-in comparison on speakers vs headphones.  
- **Full web application:** FastAPI backend and web frontend reusing the PySide6-free core (architecture readiness and API boundary docs exist in `docs/FASTAPI_CONTRACT.md`).  
- **Bundled local LLM runtime:** not planned for v1; Stage 7.5 lets you connect to a separately-run OpenAI-compatible local endpoint (Ollama/LM Studio).  
- **Mobile clients.**  
- **Paid services or cloud wake-word.**  

## Contribution  

Contributions are welcome. Please open an issue or pull request to discuss changes before implementing them.  

- Bug reports: describe the expected vs actual behavior and your Windows/Python version.  
- Feature suggestions: explain the use case and keep scope appropriate for a desktop voice assistant.  
- Pull requests: match existing code style, add or update tests, and update affected documentation.  

## License  

No license file is present in this repository. By default, all rights are reserved. If you intend to fork, modify, or distribute this project, please contact the repository owner to clarify licensing terms.  

## Documentation  

| Document | Purpose |  
|---|---|  
| `docs/ARCHITECTURE.md` | Technical design and module contracts |  
| `docs/PROJECT_PLAN.md` | Scope, stages, roadmap, risks |  
| `docs/DEVELOPMENT_STATUS.md` | Current verified state |  
| `docs/TASKS.md` | Task list and next work |  
| `docs/DECISIONS.md` | Technical decisions and trade-offs |  
| `docs/TESTING.md` | Test strategy and verification results |  
| `docs/FASTAPI_CONTRACT.md` | Future FastAPI web backend contract |  
| `docs/DESIGN_SYSTEM.md` | Visual language and UI states |  
| `docs/DEPENDENCY_MIGRATION.md` | How the dependency set was unified |  
| `AGENTS.md` | Rules every coding agent must follow (internal) |

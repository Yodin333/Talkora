# Project Plan — Personal AI

Source documents: `Desktop\Document1.txt` (spec v1.0) and `Desktop\Document2.txt`
(master prompt). This file is the working summary; if they disagree, the source
documents win and this file should be corrected.

## 1. Vision

A modern **personal AI voice assistant** for Windows that feels like a polished
desktop product, not a Python experiment:

- Natural voice conversations with **barge-in** (user can interrupt while the
  assistant speaks).
- Text conversations in the same app and the same conversation timeline.
- Multilingual: **Japanese by default for spoken output**, plus English, Nepali
  and other supported languages (separate input/output language settings).
- **Streaming pipeline:** Groq streams text; completed sentences go to Kokoro;
  playback starts while later sentences are still being generated.
- Local **wake word** (Version 1 requirement), local VAD, local STT and local TTS.
- Conversation history + reviewable/editable personal memory (SQLite).
- Persistent settings, light/dark themes, activity/performance page.
- **Offline English ↔ Japanese translation** (independent of Groq/network after a
  one-time model install), with text-first results and click-to-play local
  speech using the shared speech worker/audio device.

The first release is a Windows desktop app. The core must remain PySide6-free so
a future FastAPI + React (or other) web app can reuse it without rewriting the
AI/voice engine.

## 2. Priorities (in order)

1. Fast response time
2. Natural voice conversations
3. Reliable speech recognition and interruption
4. Modern, attractive interface
5. Useful conversation memory
6. Low RAM and CPU usage
7. Easy customization and future expansion
8. Easy handoff between coding agents

## 3. Target hardware and constraints

- Windows 10/11, Intel Core 3 laptop, **8 GB RAM**, **CPU-first** (no GPU).
- Internet needed for Groq; STT/VAD/TTS run locally.
- Keep peak memory low: load each model once, small Whisper model (`base`,
  int8), Kokoro in a persistent subprocess, bounded queues, lightweight UI
  animations.
- Target hardware is modest; features that would be too heavy are replaced by
  the lightest practical alternative and documented.

## 4. Technology stack (verified in Stage 1)

| Component | Choice | Verified version |
|---|---|---|
| Language | Python | 3.11.9 |
| Desktop UI | PySide6 | 6.12.1 |
| Speech recognition | Faster-Whisper (`base`, CPU, int8) | 1.2.1 |
| VAD | Silero VAD | 6.3 |
| AI | Groq API (`openai/gpt-oss-20b`) | groq 1.7.0 |
| TTS | Kokoro (`KPipeline`, Japanese `lang_code='j'`) | 0.9.4 |
| Audio I/O | SoundDevice + NumPy + SoundFile | 0.5.6 / 2.4.6 / 0.14.0 |
| Offline translation | Argos Translate (en↔ja models, CPU CTranslate2) | argostranslate 1.11.0 |
| DL runtime | PyTorch CPU | 2.15.0+cpu |
| Storage | SQLite (stdlib `sqlite3`) | — |
| Config | `.env` + persistent app settings | python-dotenv 1.2.4 |
| Tests | pytest | 9.2.0 |
| Version control | Git | 2.52.0 |
| Future web | FastAPI + React/other | not installed yet |

## 5. Development stages

| Stage | Scope | Exit criteria |
|---|---|---|
| **0** | Inspect existing code, plan | Source files understood; reusable components and risks documented — **DONE** |
| **1** | Project init | Structure, docs, venv, deps, Git, verification — **DONE** |
| **2** | Desktop UI | Polished dark/light shell with pages (chat, voice, history, memory, activity, settings) using mock/static data; responsive, no AI yet |
| **3** | Voice integration | Mic, Silero, Whisper, Groq, Kokoro, interruption working inside the new architecture — **DONE** |
| **3.5** | Offline translation | Dedicated English ↔ Japanese translation page using Argos Translate (no Groq calls), model install/remove/status UI, auto source detection + manual override, text-first result with click-only local speech via the shared speech worker/audio device — **IN PROGRESS (pre-Stage 4)** |
| **4** | Streaming | Groq token stream → sentence buffer → Kokoro queue → ordered playback; cancellation; measured timings |
| **5** | Wake word | Local wake-word engine, mic indicator, enable/disable, fallback push-to-talk; false-activation and CPU measurements |
| **6** | Memory | SQLite conversations, history search/rename/delete, personal memory CRUD + toggle |
| **7** | Settings | Persistent validated settings for general/AI/voice/performance/privacy |
| **8** | Optimization | Speed/RAM/CPU profiling, error handling, stability pass, full test suite |
| **9** | Web readiness | Verify service layer independence, define API boundaries, document FastAPI integration (no full web app yet) |

## 6. Key risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Echo: assistant's own voice triggers barge-in on speakers | False interruptions | Start with threshold tuning + optional headphones guidance; evaluate OS echo cancellation (`sounddevice`/WASAPI) and test on real hardware; never claim echo cancellation works without testing |
| Wake word CPU/accuracy on Core 3 | Battery/CPU, false wakes | Evaluate lightweight local options (see DECISIONS D-006); measure CPU and false activations; fallback to push-to-talk |
| Kokoro streaming latency | Slow first audio | Sentence-level pipelining with persistent worker; measure first-audio time; keep sentences short by prompt design |
| Kokoro language coverage | Nepali might be unsupported | Check actual Kokoro voices/languages before exposing; graceful fallback (e.g., text-only or alternate voice) with clear UI notice |
| 8 GB RAM with Whisper + Kokoro + PySide6 | Swap / slow | Load once, `base` int8 Whisper, Kokoro isolated in subprocess, bounded queues, free unused audio |
| Groq network/API failures | Broken conversation | Provider interface, retries/clear error states, cancellation-safe |
| Offline translation model size / RAM on 8 GB laptop | Disk/RAM pressure | en↔ja only (no Nepali/other pairs), ~117–120 MB zip each (~130 MB installed each), Argos models loaded lazily and only for directions actually used; no extra background process (translation runs in-process on demand). Installing/removing models is explicit in the UI and requires internet only once; translation itself is fully offline. |
| Two agents editing simultaneously | Lost work | Git discipline + handoff docs + status checks (see AGENTS.md) |

## 7. Out of scope for v1

- Full web application (only architecture readiness + API boundary docs in Stage 9)
- Local LLM inference (Groq is the brain; CPU-only target)
- Paid services or cloud wake-word
- Mobile clients
- Token-level audio streaming claims (implemented pipeline is sentence-level)

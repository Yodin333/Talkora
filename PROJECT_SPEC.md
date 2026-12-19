# Project Specification — Personal AI

**Product:** Personal AI — Windows desktop voice + text + offline translation assistant (PySide6) with a PySide6-free core engine for future web reuse.  
**Project Root:** `C:\Users\user\Desktop\AI assistent`  
**Python Environment:** Python 3.11.9 (`.\venv\Scripts\python.exe`)  
**Target Hardware:** Windows 10/11, Intel Core 3 laptop, 8 GB RAM, CPU-first (no discrete GPU).

> Detailed architecture, decisions, and design system live in `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PROJECT_PLAN.md`, and `docs/DESIGN_SYSTEM.md`. Keep this root summary synchronized with them.

---

## 1. Core Requirements & Agreed Features

1. **Multilingual Voice + Text Assistant**
   - Voice conversations with Silero VAD, local openWakeWord ONNX wake word + Push-to-Talk fallback, Faster-Whisper (`base`, CPU `int8`), streaming LLM replies, sentence-level Kokoro TTS (`KPipeline` persistent subprocess), and voice barge-in (headphones default; no AEC).
   - Text conversations in the same timeline, with a per-session "Text only" (default) vs "Text + voice" reply toggle.
   - Sentence-level streaming (`SentenceBuffer` handling Japanese `。！？`, English `.?!…`, Nepali `।॥`, bounded queues, per-turn cancellation). Never describe it as token-level audio streaming.

2. **Offline English ↔ Japanese Translation (Stage 3.5)**
   - PySide6-free `app/translation/` (`ArgosTranslator` + `TranslationManager`), independent of LLM providers/chat history.
   - Text-first output with explicit click-only Kokoro speech (`jf_alpha` `lang='j'`, `af_heart` `lang='a'`), sharing the single `AudioManager` and `TTSManager` with cross-feature speech preemption.
   - Models stored under `%LOCALAPPDATA%\PersonalAI\translation`. (Stage 7.5 later expands catalog browsing.)

3. **Persistent Storage & Personalization (Stages 6–7)**
   - SQLite database (`%LOCALAPPDATA%\PersonalAI\personal_ai.db`, WAL mode, foreign keys): `conversations`, `messages`, `memories`, `app_settings` (plus `ai_connections` in schema v2).
   - Personal memories are explicit/user-managed (separate from chat history), toggleable, and injected into the system prompt when enabled.
   - Validated `SettingsStore` across General, AI, Voice, Performance, Privacy; custom instructions and reply-language preset injected after the mandatory `"You are Personal AI…"` identity line (D-022).

4. **Provider-Independent AI & Connection Management (Stage 7.5 Part A ? committed, verified)**
   - Decouples runtime from Groq via `ActiveConnectionManager` + `UnifiedAIService` + `ChatProvider` adapters/factory.
   - Separate **Online APIs** (Groq, Kilo, OpenRouter, Cohere, Google Gemini, Cloudflare, SambaNova, Z.ai, NVIDIA, ModelScope, Custom OpenAI-Compatible API) and **Local APIs** (Ollama, LM Studio, Local OpenAI-Compatible Server, Custom Local API).
   - Supports multiple saved connections (including multiple per provider) with add/edit/save/test/activate/delete, connection status, and runtime switching without restart.
   - Dynamic provider-specific forms, model discovery where supported + manual model ID fallback, and live connection testing (without mutating active connection or leaking secrets).
   - Secure credential storage: Windows DPAPI encryption for stored API keys; `.env`/env legacy Groq migration supported; keys never logged/committed/shown.
   - Optional automatic backup fallback (disabled by default, single-hop, clearly indicated, never silently overwrites primary).

5. **Observability & CPU-First Stability (Stage 8, complete)**
   - Activity page shows real per-turn timings (first audio, STT, first token, text complete, total), process RAM and average CPU percent of one core from `TimingEvent`; no demo values.
   - `performance.show_timings` controls metric visibility; generic service status and bounded timestamped safe errors come through `EngineBridge` without exposing credentials, endpoints or engine library names.
   - CPU thread pools for torch/OpenMP/MKL/BLAS are capped conservatively before model imports, with explicit environment overrides; Whisper remains CPU `int8`/`beam_size=1` and UI animations stay bounded.
   - Robustness paths for mic/device failures, provider/network failures, TTS/playback errors, cancellation and safe shutdown are covered by tests and visible in-app as safe errors.

6. **Future Web Readiness (Stage 9)**
   - Keep `app/core`, `app/ai`, `app/voice`, `app/translation`, `app/storage` 100% free of PySide6 so a future FastAPI backend can reuse them cleanly.

---

## 2. Architecture & Dependency Rules

```
app.interface (PySide6 + EngineBridge)
        │
        ▼
app.core (Assistant, SettingsStore, bootstrap, config, events, timing)
        │
        ├──▶ app.ai (UnifiedAIService, ActiveConnectionManager, providers/, prompts, streaming)
        ├──▶ app.voice (AudioManager, MicrophoneStream, SileroVadModel, SpeechToText, TTSManager, OpenWakeWordEngine)
        ├──▶ app.translation (ArgosTranslator, TranslationManager, language_detector)
        └──▶ app.storage (Database, HistoryStore, MemoryStore, secrets, AIConnectionStore)
```

### Non-Negotiable Constraints
- **Dependency direction:** Arrows point down only. `app/interface/main_window.py` and `app/interface/bridge.py` must never contain `sounddevice`, `faster_whisper`, `groq`, `kokoro`, or `sqlite3` (enforced by unit tests).
- **Single audio & TTS owner:** Only `AudioManager` opens audio devices; `TTSManager` manages one persistent Kokoro worker subprocess shared by `Assistant` and `TranslationManager`.
- **Prototypes are read-only:** Never modify or delete `C:\Users\user\Desktop\japanese-voice-ai` or `C:\Users\user\Desktop\kokoro-tts`.
- **No secret leaks:** Never commit, log, or print `.env` or API keys.
- **No bundled local LLM runtime:** Local AI support connects to user-run external servers (Ollama, LM Studio, vLLM, llama.cpp server, etc.).

---

## 3. Key Architectural Decisions Summary

- **D-005 / D-016 / D-026:** Persistent Kokoro worker subprocess; single `assistant-worker` thread + bounded queues + per-turn cancellation.
- **D-007:** Runtime data under `%LOCALAPPDATA%\PersonalAI` (`PERSONAL_AI_DATA_DIR` override).
- **D-013:** Palette tokens + `string.Template` QSS (`theme_changed` connected only to bound methods of `QObject` widgets).
- **D-022:** System prompt always begins with `"You are Personal AI, a helpful multilingual voice assistant."`.
- **D-024:** Typed chat defaults to Text only; "Text + voice" plays via Kokoro without opening the microphone.
- **D-025:** Offline Argos `en↔ja` translation with local `<data_dir>/translation` storage and offline SBD fallback.
- **D-027 / Provider Redesign:** Multi-provider `UnifiedAIService` + `ActiveConnectionManager` + DPAPI-encrypted saved connections + optional single-hop fallback; `httpx` used for HTTP/SSE providers.
- **D-028:** Local openWakeWord ONNX wake engine (`Hey Jarvis` default) + Push-to-Talk fallback.
- **D-029:** SQLite WAL database + unified `StoreInterface` adapters for UI.

# FastAPI Contract — Personal AI Desktop Backend

This document defines the API boundaries and event/stream contract for a future FastAPI web backend that can reuse the existing **PySide6‑free** core (`app.core`, `app.voice`, `app.translation`, `app.storage`). The desktop UI is built on PySide6 + `EngineBridge`; the web layer would be a thin adapter that forwards requests to the same core services.

## 1. Core services exposed

| Service | Module | Key public API (functions / signals) | Notes |
|---|---|---|---|
| **Assistant orchestrator** | `app.core.assistant.Assistant` | `send_text(text, *, speak=False)`, `regenerate(*, speak=False)`, `attach_translation(...)`, `warmup_tts()`, `stop_speech_if_active()`, `set_memory_provider(...)`, `set_vad_sensitivity(...)`, `set_silence_timeout(...)`, `set_tts_voice(...)`, `set_tts_speed(...)`, `set_tts_lang(...)`, `set_system_prompt(...)`, `set_wake_word_enabled(...)`, `set_wake_phrase(...)`, `push_to_talk()`, `shutdown()` | Non‑blocking; all state changes emitted as Qt signals via `EngineBridge` (forwarded to any frontend). |
| **AI connections** | `app.ai.service.UnifiedAIService`, `app.ai.factory`, `app.storage.connections` | `list_connections()`, `get_active_connection()`, `test_connection(config)`, `activate_connection(id)`, `deactivate_connection(id)`, `add_connection(...)`, `remove_connection(id)`, `set_fallback(...)`, `get_setting(key)`, `set_setting(key, value)` | Secure storage via DPAPI; legacy `.env` migration supported. |
| **History / Memory** | `app.storage.database.Database`, `app.storage.history.HistoryStore`, `app.storage.memory.MemoryStore` | `get_all_conversations()`, `get_messages(conversation_id)`, `create_conversation(title)`, `update_conversation(...)`, `soft_delete(...)`, `hard_delete(...)`, `add_memory(...)`, `remove_memory(id)`, `get_all_memories_text()`, `set_memory_enabled(bool)` | SQLite WAL mode; single file `%LOCALAPPDATA%\PersonalAI\personal_ai.db`. Thread‑safe connection pool. |
| **Voice stack** | `app.voice.audio_manager.AudioManager`, `app.voice.speech_to_text.SpeechToText`, `app.voice.text_to_speech.TTSManager`, `app.voice.vad.SileroVadModel`, `app.voice.wake_word.OpenWakeWordEngine` | `start_capture(...)`, `stop_capture()`, `process_chunk(chunk)`, `set_muted(bool)`, `set_volume(float)`, `get_transcript()`, `synthesize(text, voice)` | All modules are pure‑Python / ONNX; no PySide6 imports. |
| **Translation** | `app.translation.translator.ArgosTranslator`, `app.translation.translation_manager.TranslationManager` | `translate(text, from_code, to_code)`, `install_model(package)`, `remove_model(from_code, to_code)`, `refresh_catalog()`, `catalog_snapshot()` | Offline once installed; catalog browse/download needs internet only for initial fetch. |
| **Settings / UI state** | `app.core.settings.SettingsStore`, `app.core.bootstrap` | `get_all_settings()`, `set_setting(key, value)`, `reset_to_defaults()` | 30+ persisted settings (theme, voices, VAD, wake, etc.). JSON‑serialized in `app_settings` SQLite table. |

## 2. Event / stream contract (signals forwarded from `EngineBridge`)

The desktop UI currently receives these Qt signals via `EngineBridge(QObject)`. A FastAPI backend would expose equivalent HTTP endpoints or SSE streams. The mapping is:

| Signal (Qt) | Event name (HTTP / SSE) | Payload (JSON) | Direction |
|---|---|---|---|
| `StateChanged(state)` | `POST /api/state` or `state_changed` SSE | `{ "state": "listening|speaking|awaiting_wake|error|..." }` | Engine → UI |
| `UserUtterance(text, language)` | `POST /api/utterance` or `utterance` SSE | `{ "text": "...", "lang": "en|ja|ne" }` | Speech → text |
| `ReplyStarted(turn_id)` | `POST /api/reply_started` or `reply_started` SSE | `{ "turn_id": 42 }` | Begin of a reply |
| `ReplyDelta(delta_text, is_final)` | `POST /api/reply_delta` or `reply_delta` SSE | `{ "delta": "...", "final": bool }` | Streaming text chunks |
| `ReplyFinished(turn_id, final_text, total_s, ram_mb, cpu_percent, cancelled)` | `POST /api/reply_finished` or `reply_finished` SSE | `{ "turn_id": 42, "text": "...", "total_s": 2.75, "ram_mb": 78.3, "cpu_percent": 18.6, "cancelled": false }` | End of reply, timing info |
| `ErrorOccurred(message)` | `POST /api/error` or `error` SSE | `{ "message": "Microphone disconnected." }` | Safe user‑facing error |
| `TimingEvent(first_audio_s, stt_s, first_token_s, text_complete_s, total_s, ram_mb, cpu_percent)` | `POST /api/timing` or `timing` SSE | `{ "first_audio": 1.25, "stt": 0.4, "first_token": 0.3, "text_complete": 1.1, "total": 2.75, "ram_mb": 78.3, "cpu_percent": 18.6 }` | Per‑turn metrics |
| `WakeWordDetected(phrase)` | `POST /api/wake_detected` or `wake_detected` SSE | `{ "phrase": "hey_jarvis" }` | Wake‑word trigger |
| `WakeStateChanged(enabled, phrase)` | `POST /api/wake_state` or `wake_state` SSE | `{ "enabled": true, "phrase": "hey_jarvis" }` | Wake‑word enable/disable |
| `MicStatusChanged(active)` | `POST /api/mic_status` or `mic_status` SSE | `{ "active": true }` | Microphone on/off |
| `settings_changed(key, value)` | `POST /api/settings` or `settings_changed` SSE | `{ "key": "performance.show_timings", "value": true }` | Settings update |
| `ai_connections_changed()` | `GET /api/connections` or `ai_connections_changed` SSE | List of connection summaries | Connection CRUD completed |
| `translation_models_changed(statuses)` | `GET /api/translation/models` or `translation_models_changed` SSE | Tuple of `ModelStatus` (installed, version, broken) | Translation model status |

## 3. SQLite considerations (shared between desktop and web)

* **Single file** — `%LOCALAPPDATA%\PersonalAI\personal_ai.db` (desktop) or a per‑user path on the web host.
* **WAL mode** — enables concurrent reads during writes; set via `PRAGMA journal_mode=WAL` on connection open.
* **Schema version table** — `schema_version(rows: version INTEGER)` used by migration scripts; increment only on structural changes.
* **Foreign keys** — enforced (`PRAGMA foreign_keys=ON`); tables: `conversations`, `messages`, `memories`, `app_settings`, `ai_connections` (schema v2).
* **Thread‑safe connection pool** — use `check_same_thread=False` for SQLite in multi‑threaded Flask/FastAPI workers; wrap all operations in `async def` with a single engine or use `SQLAlchemy` with `pool_pre_ping=True`.
* **Backup** — periodic copy of the `.db` file; no in‑place ALTER that would break the desktop copy.
* **Read‑only replicas** for web UI read‑only views (e.g., conversation history) can be created via `ATTACH DATABASE` or read‑only connection strings.

## 4. Adding a web interface without rewriting AI/voice core

1. **Core is PySide6‑free** — all modules in `app.core`, `app.voice`, `app.translation`, `app.storage` have **no PySide6 imports**; they can be imported and used in a pure‑Python HTTP server.
2. **EngineBridge** is the sole bridge between UI events and core services. A FastAPI adapter would instantiate the same core objects (`Assistant`, `TranslationManager`, `HistoryStore`, etc.) and forward HTTP requests to their methods.
3. **No UI‑specific code** (PySide6 widgets, Qt signals) needs to be ported; only the thin adapter layer that maps HTTP → core method calls + SSE/JSON responses is required.
4. **Settings and storage** are already centralized in SQLite; the web layer reads/writes the same file, guaranteeing consistency between desktop and web sessions.
5. **Feature parity** — all Stage 0‑8 capabilities (voice, translation, AI provider switching, memory, settings) are exercised through the same core API surface; the web UI merely consumes those APIs.

## 5. Minimal FastAPI skeleton (for reference)

```python
from fastapi import FastAPI, SSEResponse
from fastapi.responses import JSONResponse
import asyncio
from pathlib import Path

app = FastAPI(title="Personal AI API")

# --- Core instantiation (same as desktop bootstrap) ---
from app.core.bootstrap import create_assistant
from app.core.config import default_data_dir
from app.storage.database import create_database
from app.voice.audio_manager import AudioManager
from app.translation.translation_manager import TranslationManager

paths = default_data_dir().ensure()
db = create_database(paths)
assistant = create_assistant(history_provider=lambda: db.get_all_conversations())
# ... other services ...

# --- SSE helpers ---
async def event_stream(queue: asyncio.Queue):
    while True:
        data = await queue.get()
        yield f"data: {data}\\n\\n"

# --- Endpoints ---
@app.post("/api/send_text")
async def send_text(payload: dict):
    text = payload.get("text", "")
    speak = payload.get("speak", False)
    assistant.send_text(text, speak=speak)
    return {"ok": True}

@app.get("/api/state")
async def state_sse():
    # return latest state via SSE or JSON
    return JSONResponse({"state": assistant.current_state.value})

# ... map other signals similarly ...

# --- SSE connection example ---
@app.get("/api/events")
async def events():
    queue = assistant.state_changed_queue  # hypothetical async queue
    return SSEResponse(event_stream(queue))
```

This skeleton shows that **all heavy lifting stays in the existing PySide6‑free core**; the FastAPI app is merely a reverse‑proxy / event forwarder.

---

*Prepared for Stage 9 — Web‑readiness/FastAPI contract documentation.*
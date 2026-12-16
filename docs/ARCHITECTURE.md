# Architecture — Personal AI

Status: **Stage 1 baseline**. This document describes both what exists today and
the target design for the next stages. When the design changes, update this file
and record the reason in `docs/DECISIONS.md`.

## 1. Design principles

1. **Core is UI-independent.** `app.core`, `app.voice`, `app.ai`, `app.storage`
   never import PySide6. The interface observes state/events and sends commands.
2. **One owner per resource.** `AudioManager` owns all audio devices; models
   (Whisper, Silero, Kokoro) are loaded once and reused.
3. **Streaming by default.** Text and speech flow incrementally through bounded
   queues; cancellation is a first-class operation at every stage.
4. **CPU-first and small.** Target 8 GB RAM / Core 3; no heavy local LLMs.
5. **Provider-independent AI.** Groq sits behind a `ChatProvider` interface.
6. **Testable without hardware.** External services and audio devices are
   mockable; unit tests never need a real API key.

## 2. Layers and dependency direction

```
┌─────────────────────────────────────────────────────────────┐
│ app.interface (PySide6)                                     │
│  main_window.py · pages/ · components/ · themes/            │
└───────────────▲───────────────────────────┬─────────────────┘
                │ state / events / signals  │ commands (send, stop, mute, …)
┌───────────────┴───────────────────────────▼─────────────────┐
│ app.core                                                    │
│  assistant.py (orchestrator) · events.py · config.py ·      │
│  logging.py                                                 │
└───────┬───────────────────┬───────────────────┬─────────────┘
        │                   │                   │
┌───────▼────────┐  ┌───────▼────────┐  ┌───────▼─────────────┐
│ app.voice      │  │ app.ai         │  │ app.storage         │
│ microphone.py  │  │ streaming.py   │  │ database.py         │
│ vad.py         │  │ conversation.py│  │ history.py          │
│ speech_to_text │  │ prompts.py     │  │ memory.py           │
│ text_to_speech │  │ providers/     │  │                     │
│ audio_manager  │  │  base.py groq  │  │                     │
│ wake_word.py   │  │                │  │                     │
└────────────────┘  └────────────────┘  └─────────────────────┘
```

Rule: arrows only point **down**. `app.voice`/`app.ai`/`app.storage` must not
import `app.interface` or PySide6. `app.core.assistant` is the only place that
coordinates voice + AI + storage for a conversation turn.

## 3. Existing working prototype (Stage 0 findings)

Reference files (read-only): `Desktop\japanese-voice-ai\ai_test.py`,
`speech_test.py`, `Desktop\kokoro-tts\tts_worker.py`.

What works today and **must be preserved/reused**:

| Feature | Current implementation | Notes for port |
|---|---|---|
| Mic capture | `sounddevice.InputStream`, 16 kHz, mono, float32, blocksize 512 (32 ms), callback puts copies into `queue.Queue` | Move into `microphone.py`; bounded queue; drop-oldest policy |
| VAD | Silero `load_silero_vad()`, threshold `0.5`, 8-chunk pre-roll (~256 ms), silence limit `0.7 s` (≈22 chunks), min speech `0.4 s` | Move into `vad.py`; settings-adjustable; model loaded once, `reset_states()` between utterances |
| STT | `WhisperModel("base", device="cpu", compute_type="int8")`, `beam_size=1`, `vad_filter=False`, `condition_on_previous_text=False`; language auto-detected | Move into `speech_to_text.py`; singleton model; expose quality/speed options |
| AI | Groq SDK, model `openai/gpt-oss-20b`, plain `messages` list with a Japanese-default system prompt (1–3 sentences by default) | Wrap behind `ChatProvider`; add streaming, cancellation, errors |
| TTS | Persistent subprocess (`kokoro-tts` venv + `tts_worker.py`), JSON line request on stdin, writes WAV, prints `DONE`/`ERROR` on stdout; `KPipeline(lang_code='j')`, voice `jf_alpha`, speed `1.0`, 24 kHz, `split_pattern=r'\n+'` | Port worker into this repo (`app/voice/tts_worker.py` or similar) running on the **project venv**; evolve protocol to request ids + chunked audio; keep stdout protocol-only |
| Playback + barge-in | `sd.play(audio, sr)` then poll mic chunks with VAD; on speech: `sd.stop()`, keep pre-roll, capture full new utterance, transcribe and continue loop | Move into `audio_manager.py` + `assistant.py`; must be cancellation-safe and not play stale queued audio |
| Conversation state | In-memory `messages` list | Persist via SQLite in Stage 6; keep working context window in `conversation.py` |

Known weaknesses to fix in the redesign: hard-coded absolute paths, JSON-only
non-streaming Groq call, WAV temp file per sentence, blocking single loop,
unbounded `queue.Queue`, no echo protection, no wake word, no graceful device
error recovery, no timing measurements.

## 4. Target modules and responsibilities

### app/core
- `config.py` — **exists**: project root, per-user data dir
  (`%LOCALAPPDATA%\PersonalAI` or `PERSONAL_AI_DATA_DIR`), DB path, logs dir,
  audio cache dir, `.env` loading (no override, no logging of values).
- `events.py` — typed application events/state enum (Idle, Listening,
  SpeechDetected, Transcribing, Thinking, GeneratingSpeech, Speaking,
  Interrupted, Error, Offline) so UI stays decoupled (Qt signals in an adapter).
- `logging.py` — rotating file logging in `logs_dir`, redaction of secrets,
  debug toggle.
- `assistant.py` — orchestrator/state machine; owns turn lifecycle, connects
  VAD/STT/AI/TTS/audio; exposes command methods (`start_listening`,
  `send_text`, `stop_response`, `interrupt`, `shutdown`) and event stream.

### app/voice
- `microphone.py` — device enumeration/selection, bound stream, disconnect
  handling, mute.
- `vad.py` — Silero wrapper, pre-roll ring buffer, speech start/stop detection,
  configurable threshold/silence/min-speech, reset-safe.
- `speech_to_text.py` — Faster-Whisper singleton, transcribe float32 16 kHz
  mono, returns text + detected language + timings.
- `text_to_speech.py` — manager for the persistent Kokoro worker process
  (start/stop/restart/cancel, request ids, ordered chunks, protocol framing).
- `audio_manager.py` — **single owner** of audio I/O: input queue, VAD feed,
  playback queue, immediate stop + queue flush, device change/disconnect,
  cleanup.
- `wake_word.py` — local wake-word detection isolated from normal STT;
  mic only active while feature enabled; Stage 5.
- `tts_worker.py` (new, ported) — subprocess entry point, loads Kokoro once,
  reads JSON-line requests `{id, text, voice, speed, lang}`, replies with
  chunk events (`{id, type: "audio", path|pcm, sample_rate}` / `done` / `error`).

### app/ai
- `providers/base.py` — `ChatProvider` protocol: `stream_chat(messages, **opts)`
  yields text deltas; supports cancellation; raises typed provider errors.
- `providers/groq_provider.py` — Groq implementation using env key, model from
  settings (default `openai/gpt-oss-20b`), timeouts and error mapping.
- `streaming.py` — incremental sentence splitter (handles `。！？`, `.?!`, `\n`,
  quotes/brackets not split mid-sentence), feeds bounded TTS queue.
- `prompts.py` — system prompts: default Japanese reply, short natural answers,
  two styles (helpful assistant / conversation partner), memory injection.
- `conversation.py` — builds message context from history + memory, manages
  turn-taking, cancellation propagation.

### app/storage
- `database.py` — SQLite connection management (WAL, foreign keys), migrations.
- `history.py` — conversations/messages CRUD, search, rename, delete, restore,
  timestamps, order.
- `memory.py` — personal memory CRUD + enabled flag; separate from history;
  only explicit/appropriate facts are saved (never auto-save whole chats).

### app/interface
- `main_window.py` — shell, navigation sidebar (New conversation, Chat history,
  Voice mode, Memory, Activity, Settings), stacked pages, wires core events.
- `themes/` — design tokens + QSS for dark (default) and light themes.
- `components/` — MessageBubble, SidebarItem, Waveform, StatusIndicator,
  VoiceOrb/mic button, toast/banner, settings controls.
- `pages/` — `chat_page.py`, `voice_page.py`, `history_page.py`,
  `memory_page.py`, `activity_page.py`, `settings_page.py`.

## 5. Streaming speech pipeline (Stage 4)

```
User speech
  → VAD detects end of utterance
  → Whisper transcribes (complete utterance incl. interruption speech)
  → Groq stream_chat(messages) yields text deltas
  → SentenceBuffer emits completed sentences (ja/en/ne punctuation aware)
  → bounded sentence queue (e.g. maxsize 8)
  → Kokoro worker generates audio per sentence (persistent process)
  → AudioManager plays chunks strictly in order (no overlap)
  → user can interrupt at any point → token generation cancelled, TTS queue
    flushed, Kokoro response cancelled/ignored by request id, playback stopped
```

Guarantees:
- Never cut sentences mid-way; keep sentence order; no overlapping playback.
- A monotonic **turn id / generation id** tags text, TTS requests and audio
  chunks; anything from an older generation is dropped even if it arrives late.
- Cancellation is cooperative (`threading.Event`) and checked in loops; workers
  join with timeout on shutdown; no leaked threads/processes.
- UI updates are emitted as throttled events, never blocking workers.

## 6. Application state model

```
IDLE → LISTENING → SPEECH_DETECTED → TRANSCRIBING → THINKING
     → GENERATING_SPEECH → SPEAKING → (IDLE | INTERRUPTED → …)
any → ERROR / OFFLINE (recoverable → IDLE)
```

`INTERRUPTED` is shown briefly when barge-in stops playback; the captured new
utterance immediately re-enters at `TRANSCRIBING`.

## 7. Concurrency model

- **UI thread:** Qt event loop only; receives events through queued signals;
  never blocks on models, network or audio.
- **Capture:** `sounddevice` callback puts copies into a bounded queue; a worker
  consumes chunks for VAD/pre-roll.
- **Voice worker(s):** dedicated long-lived thread(s) for VAD/STT and one for AI
  streaming + TTS coordination in `app.core.assistant` (or small executor), all
  stoppable via events; explicit lifecycle owned by `Assistant`.
- **Kokoro:** separate persistent subprocess so its memory can be reclaimed and
  a crash does not take down the UI; restarted lazily.
- **Playback:** `AudioManager` playback thread/stream; `stop_playback()` stops
  stream and flushes queued audio atomically with generation bump.
- All queues bounded; drop stale audio on interruption; `queue.task_done()` and
  sentinel-based shutdown.

## 8. Data storage (Stage 6; schema draft)

SQLite at `AppPaths.database_path`. Draft tables:

```sql
conversations(id INTEGER PK, title TEXT NOT NULL, created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL, deleted_at TEXT NULL)
messages(id INTEGER PK, conversation_id INTEGER NOT NULL REFERENCES conversations(id)
         ON DELETE CASCADE, role TEXT CHECK(role IN ('user','assistant','system')),
         content TEXT NOT NULL, modality TEXT CHECK(modality IN ('text','voice')),
         language TEXT NULL, created_at TEXT NOT NULL, meta_json TEXT NULL)
memories(id INTEGER PK, content TEXT NOT NULL, created_at TEXT NOT NULL,
         updated_at TEXT NOT NULL)
app_settings(key TEXT PK, value_json TEXT NOT NULL)
```

- Timestamps stored as ISO-8601 UTC. Message order by `id` (monotonic) with
  `created_at` for display.
- History search via `LIKE` on title/content (FTS5 optional if available in the
  bundled SQLite).
- Personal memory is independent from history and can be disabled; nothing is
  written to `memories` without an explicit rule (Stage 6).

## 9. Configuration

- **Secrets:** `.env` at project root (`GROQ_API_KEY`), loaded via
  `app.core.config.load_env()`; never logged, never committed.
- **App settings:** persisted separately (Stage 7) — theme, startup behavior,
  app/input/output language, microphone/speaker device, voice, speed, VAD
  sensitivity, silence timeout, wake word, provider/model/response style,
  memory/privacy toggles. Validate before applying; sensible defaults.
- **Paths:** `AppPaths` (`%LOCALAPPDATA%\PersonalAI` by default).

## 10. Future web application (Stage 9)

- Core services already expose command/event APIs without Qt.
- Planned FastAPI layer: REST/SSE or WebSocket endpoints for text chat streaming,
  conversation history, memory CRUD, settings; voice audio stream endpoints as a
  later extension.
- Desktop and web adapters both depend on `app.core`; they never import each
  other. Shared SQLite database where appropriate (consider concurrency/locking).
- This document will gain an "API boundary" section in Stage 9; no web app is
  built in v1 unless explicitly requested.

# Architecture — Personal AI

Status: **Stages 0?9 implemented** (320 tests passing). This document describes the current architecture and the remaining web-readiness target. Stages 3?5 (voice/translation/streaming/wake word), Stage 6 (persistence), Stage 7/7.5 (settings + provider connections), Stage 8 (optimization/instrumentation), and Stage 9 (FastAPI contract docs) are complete. The 2026-12-19 working tree also includes conversation persistence/restore, continuous listening, configurable barge-in, and distinct Stop Speaking / Mute Microphone / End Conversation controls. When the design changes, update this file and record the reason in `docs/DECISIONS.md`.

## 1. Design principles

1. **Core is UI-independent.** `app.core`, `app.voice`, `app.ai`,
   `app.translation`, `app.storage` never import PySide6. The interface observes
   state/events and sends commands.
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
│  main_window.py · bridge.py · pages/ · components/ · themes/│
└───────────────▲───────────────────────────┬─────────────────┘
                │ queued Qt signals (events)│ commands (send, stop, mute, …)
┌───────────────┴───────────────────────────▼─────────────────┐
│ app.core                                                    │
│  assistant.py (orchestrator) · events.py · bootstrap.py ·   │
│  config.py · logging.py (later)                             │
└───────┬───────────────────┬───────────────────┬─────────────┘
        │                   │                   │
┌───────▼────────┐  ┌───────▼────────┐  ┌───────▼─────────────┐
│ app.voice      │  │ app.ai         │  │ app.storage         │
│ microphone.py  │  │ streaming.py*  │  │ database.py*        │
│ vad.py         │  │ conversation.py*│ │ history.py*         │
│ speech_to_text │  │ prompts.py     │  │ memory.py*          │
│ text_to_speech │  │ providers/     │  │                     │
│ tts_worker.py  │  │  base.py groq  │  │                     │
│ audio_manager  │  │                │  │                     │
│ errors.py      │  │                │  │                     │
│ wake_word.py   │  │                │  │                     │
└────────────────┘  └────────────────┘  └─────────────────────┘
                                                   * = later stage
```

Rule: arrows only point **down**. `app.voice`/`app.ai`/`app.translation`/`app.storage`
must not import `app.interface` or PySide6. `app.core.assistant` coordinates
voice + AI + storage for a conversation turn and coordinates speaker preemption
with `app.translation.TranslationManager` (both share the single `TTSManager` and
`AudioManager` owned by the application).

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
- `events.py` — **exists (Stage 3, extended Stage 4/5)**: plain-Python
  dataclasses `StateChanged`, `UserUtterance`, `ReplyStarted`, `ReplyDelta`,
  `ReplyFinished`, `ErrorOccurred`, `TimingEvent`, `WakeWordDetected`,
  `WakeStateChanged`, `MicStatusChanged`, and `AssistantState` enum including
  `awaiting_wake` (all UI state keys).
- `assistant.py` — **exists (Stage 3, extended Stage 4/5)**: orchestrator/state
  machine; single worker thread + bounded command queue; owns turn lifecycle
  and connects VAD/STT/AI/TTS/audio/wake engine; commands `start_session`,
  `stop_session`, `restart_session`, `send_text(text, history, *, speak=False)`,
  `regenerate(history, *, speak=False)`, `warmup_tts`, `stop_response`,
  `set_muted`, `set_wake_word_enabled`, `set_wake_phrase`, `push_to_talk`,
  `shutdown`; emits events to listeners. Stage 4 adds streaming turns; Stage 5
  adds local wake waiting + push-to-talk fallback (wake disabled/muted keeps the
  mic closed; wake capture has 8 s timeout).
- `bootstrap.py` — **exists (Stage 3, extended Stage 3.5/5)**: `create_assistant()`
  builds the real engine (loads `.env`, ensures data dirs, constructs shared
  `AudioManager` and `TTSManager`, injects `OpenWakeWordEngine`, wires
  `Assistant` and attaches `TranslationManager`).
- `logging.py` — rotating file logging in `logs_dir`, redaction of secrets,
  debug toggle (later stage).

### app/voice
- `microphone.py` — **exists**: device listing, `MicrophoneStream` bound to
  16 kHz mono float32 / 512-frame blocks, bounded drop-oldest queue, friendly
  start errors.
- `vad.py` — **exists**: `SpeechDetector` (pre-roll ring buffer, threshold,
  silence timeout, min speech, reset-safe), `SileroVadModel` wrapper
  (loaded once, `reset_states()` between utterances).
- `speech_to_text.py` — **exists**: Faster-Whisper singleton (base, CPU, int8),
  returns text + detected language + timings.
- `text_to_speech.py` — **exists**: manager for the persistent Kokoro worker
  (start/stop/restart, request ids, cooperative cancel, late-file cleanup,
  protocol framing).
- `audio_manager.py` — **exists**: **single owner** of audio I/O: input
  open/close/flush/read, playback start/stop/poll, device setters, cleanup.
- `tts_worker.py` — **exists**: subprocess entry point, loads Kokoro once,
  reads JSON-line requests `{id, text, voice, speed, lang, out}`, replies with
  protocol events (`ready` / `done {id, out, sample_rate, duration_s}` /
  `error` / `fatal`). Stage 4 adds sentence-chunk events if needed.
- `errors.py` — **exists**: typed user-safe voice errors.
- `wake_word.py` — **exists (Stage 5)**: local openWakeWord ONNX wake-word
  engine behind the `WakeWordEngine` protocol (`WakeDetection`,
  `OpenWakeWordEngine`, built-in `WAKE_PHRASES` catalog: Hey Jarvis default,
  Alexa, Hey Mycroft, Hey Rhasspy; `get_wake_phrase` fallback). Lazy one-time
  atomic download of `melspectrogram.onnx`, `embedding_model.onnx` and selected
  phrase model into `<data_dir>/wakeword/models`; 16 kHz mic chunks scaled to
  int16 and buffered into 1280-sample frames; threshold 0.5 with 2-frame
  patience + 1.5 s cooldown. Audio scoring is completely local/offline
  (no audio leaves the machine; STT is never fed wake-wait audio).

### app/ai
- `providers/base.py` — **exists**: `ChatProvider` ABC with
  `complete(messages)` (Stage 3), `is_configured()`,
  `missing_configuration_message()` and typed `ProviderError` subclasses.
  Stage 4 adds `stream_chat(messages, *, cancel_event)` yielding text deltas.
- `providers/groq_provider.py` — **exists**: Groq implementation using env key,
  model `openai/gpt-oss-20b`, timeout/retries and error mapping.
- `prompts.py` — **exists**: `DEFAULT_SYSTEM_PROMPT` (short Japanese-default
  replies), `clean_history`, `build_messages`; response styles and memory
  injection later.
- `streaming.py` — incremental sentence splitter (handles `。！？`, `.?!`,
  `\n`, Nepali danda, quotes/brackets not split mid-sentence), feeds bounded
  TTS queue (Stage 4).
- `conversation.py` — builds message context from history + memory, manages
  turn-taking, cancellation propagation (later).

### app/translation (Stage 3.5 — PySide6-free, independent of AI/Groq)
- `errors.py` — typed, user-safe translation/model errors.
- `language_detector.py` — `en`/`ja` Unicode script detection; explicit errors
  for unsupported scripts (e.g. Nepali) and ambiguous Han-only text.
- `translator.py` — lazy `ArgosTranslator` redirecting Argos data/config/cache
  to `<data_dir>/translation`, filesystem-only status, streamed `.argosmodel`
  install with progress/cancel, removal with cache clear/GC, offline Stanza SBD
  patch + punctuation fallback (`_split_sentences_offline`).
- `translation_manager.py` — `TranslationManager` worker thread + bounded command
  queue, text-first translation events, click-only Kokoro speech (`jf_alpha`
  `lang='j'`, `af_heart` `lang='a'`) with replay cache, cross-feature speaker
  preemption with `Assistant`, and model management jobs.

### app/storage (Stage 6)
- `database.py` — SQLite connection management (WAL, foreign keys), migrations.
- `history.py` — conversations/messages CRUD, search, rename, delete, restore,
  timestamps, order.
- `memory.py` — personal memory CRUD + enabled flag; separate from history;
  only explicit/appropriate facts are saved (never auto-save whole chats).

### app/interface
- `main_window.py` — **exists**: shell, sidebar, stacked pages; builds
  `EngineBridge` wiring (Chat/Voice ⇄ engine), starts/stops the voice session
  on entering/leaving Voice mode, shuts the engine down on close; `run()`
  lazily imports `app.core.bootstrap`.
- `bridge.py` — **exists (Stage 3)**: `EngineBridge(QObject)` — converts
  Assistant events to queued Qt signals, forwards commands, owns the
  thread-safe history snapshot registered as the history provider.
- `themes/` — design tokens + QSS for dark (default) and light themes.
- `components/` — Sidebar, TopBar, NavItem, BrandMark, StatusPill,
  ToggleSwitch, Waveform, EmptyState, MessageBubble, ChatComposer (including
  the “Text only / Text + voice” reply-mode toggle), ConfirmDialog,
  TextInputDialog.
- `pages/` — `chat_page.py`, `voice_page.py` (Stage 3) & `translation_page.py`
  (Stage 3.5) wired to live engines; `history_page.py`, `memory_page.py`,
  `activity_page.py`, `settings_page.py` (Activity uses live timing/error/status
  events; History/Memory use real SQLite stores; Settings is persistent).
- `mock_data.py` — in-memory `MockStore` (Stage 6 replaces with SQLite).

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

**Stage 4 implemented flow (sentence-level streaming):**

- **Provider:** `ChatProvider.stream_chat(messages, *, cancel_event=None)` is a
  generator (non-abstract; default delegates to `complete()` and yields the
  whole reply once). `GroqProvider.stream_chat` calls the SDK with
  `stream=True`, checks `cancel_event` before/between/after chunks, closes the
  stream in `finally`, maps errors with `_map_exception`, and raises
  `ProviderResponseError("Groq returned an empty response. Please try again.")`
  when nothing was produced.
- **SentenceBuffer (`app/ai/streaming.py`):** `push(delta)` emits completed
  sentences (ja `。！？`, en `.?!…`, ne `।॥`, closers attached, newline splits,
  decimal/abbreviation/initial look-ahead; `max_chars=220` soft/hard fallback)
  and `flush()` returns the tail. It is fed only on the worker thread.
- **Turn helper threads:** provider deltas → bounded `delta_q` (64) → worker
  buffer/pending deque (16 max backpressure) → bounded `sentence_q` (8) → TTS
  helper thread calls `TTSManager.synthesize(..., cancel_event=...)` per
  sentence → bounded `audio_q` (4) → worker plays strictly in sentence index
  order, one file at a time (never overlapping). Text-only turns never start
  TTS or open the mic; `speak=True` text turns play without barge-in; voice
  turns read mic chunks during playback for barge-in.
- **Events:** `ReplyStarted` → incremental `ReplyDelta` chunks (appended to the
  chat bubble) → `ReplyFinished(full_text, cancelled)` when the provider stream
  ends + buffer flushes, before speech finishes. Empty stripped replies raise
  `ErrorOccurred` + `ReplyFinished("", True)` + ERROR. Speech errors
  (`ErrorOccurred`) keep the completed reply and enter ERROR. Cancellation
  before `ReplyFinished` emits `ReplyFinished(partial_text, True)`. In voice
  mode `GENERATING_SPEECH`/`SPEAKING` follow `ReplyFinished` (generation state
  waits until the stream or one poll tick completes for immediate one-sentence
  replies).
- **Cancellation:** each turn has a monotonic `turn_id` and a `_TurnCancel`
  view (`external` Stop/preemption/session event + `internal` barge-in event).
  Stop, session end, preemption and barge-in set the turn cancel, set
  `sentence_done`, join the TTS thread (0.5 s), stop playback and unlink the
  current/queued/drained WAVs; helper threads use bounded puts that abort on
  cancel, and stale audio queued before cancel is never played.
- **Timing:** `TimingEvent(turn_id, capture_s, stt_s, first_token_s,
  text_complete_s, first_audio_s, total_s, ram_mb, cancelled)` emitted once per
  turn; `app/core/timing.py` samples process RAM (Windows
  `K32GetProcessMemoryInfo`, optional psutil). `EngineBridge.timing` forwards
  as a Qt signal.
- `INTERRUPTED` is shown briefly when barge-in stops playback; the captured new
  utterance immediately re-enters at `TRANSCRIBING`. `LISTENING`/`IDLE`/`ERROR`
  transitions otherwise match the Stage 3 flow below, now with streamed deltas.

## 5b. Wake word + microphone status (Stage 5)

```
Voice session starts (wake engine configured)
  → warmup thread loads VAD + Whisper + starts Kokoro worker + wake.ensure_ready()
  → wake enabled, unmuted, available:
       AWAITING_WAKE (mic OPEN; chunks fed ONLY to local wake engine)
         → WakeWordDetected → normal VAD/STT capture for one utterance (8 s cap)
         → THINKING → GENERATING_SPEECH → SPEAKING → AWAITING_WAKE
         → capture times out/empty → AWAITING_WAKE
       ctx: speech in wake-wait audio never reaches VAD/STT/provider
  → wake disabled / muted / unavailable:
       IDLE (mic CLOSED; wake-off detail / safe error)
       Push to talk (command/button) → open mic → LISTENING → one capture →
       reply → IDLE (or back to AWAITING_WAKE if wake was re-enabled)
  → set_wake_word_enabled(True) reopens mic + AWAITING_WAKE;
    wake engine failure emits ErrorOccurred + WakeStateChanged(available=False)
    and keeps Push to talk working; disabling wake during post-wake capture
    closes the mic immediately; shutdown resets/closes wake engine + mic.
```

- `Assistant(..., wake=<WakeWordEngine>)`: when `wake is None` (tests/legacy)
  the Stage 3/4 direct-listen path is unchanged; production `bootstrap`
  injects `OpenWakeWordEngine` with `wake_enabled=True`.
- UI receives `WakeStateChanged(enabled, phrase_key, label, available, detail)`,
  `WakeWordDetected(phrase, score)` and `MicStatusChanged(active, muted,
  detail)` through queued `EngineBridge` signals; Voice/Settings page controls
  send `set_wake_word_enabled`, `set_wake_phrase`, `push_to_talk` commands.
  `awaiting_wake` is a UI state key in `VOICE_STATES`.
- The wake engine/model is owned by `Assistant`'s worker (constructed once in
  `bootstrap`); `AudioManager` remains the sole audio-device owner. The engine
  never downloads during `process()` — only `ensure_ready()` on first use does
  the one-time ONNX download (user data dir). Wake phrase selection is
  session-only for now; persistence belongs to Stage 7 settings.

## 6. Application state model

```
IDLE → AWAITING_WAKE → (WakeWordDetected) → LISTENING → SPEECH_DETECTED →
TRANSCRIBING → THINKING → GENERATING_SPEECH → SPEAKING → AWAITING_WAKE
IDLE ⇄ LISTENING (legacy direct-listen when no wake engine; or Push to talk)
any → ERROR / OFFLINE (recoverable → IDLE / session state)
```

`INTERRUPTED` is shown briefly when barge-in stops playback; the captured new
utterance immediately re-enters at `TRANSCRIBING`.

**Stage 3/4 implemented flow (non-streaming voice engine, streaming replies):**

- Voice session: `start_session()` → if provider unconfigured → `ERROR` (held,
  no mic) until restart/stop. Otherwise LISTENING (mic open) (or AWAITING_WAKE
  when Stage 5 wake engine is enabled; see §5b).
  Speech → SPEECH_DETECTED → TRANSCRIBING → THINKING (`ReplyStarted`,
  `ReplyDelta(full)`, `ReplyFinished`) → GENERATING_SPEECH (Kokoro) → SPEAKING
  (playback, mic still fed to VAD) → LISTENING. Barge-in during SPEAKING →
  INTERRUPTED → capture complete new utterance → TRANSCRIBING …; Stop (explicit)
  during THINKING/GENERATING_SPEECH/SPEAKING → INTERRUPTED (~0.5 s) → LISTENING.
- Text turns: THINKING → `ReplyFinished` → IDLE; cancelled → INTERRUPTED → IDLE;
  error → ERROR (2 s) → IDLE. They never emit `UserUtterance` and never open
  the microphone. Text-only (default) never speaks. With `speak=True` (the
  composer’s “Text + voice” toggle) the turn continues after `ReplyFinished`:
  GENERATING_SPEECH (Kokoro) → SPEAKING (playback only, no mic/barge-in) → IDLE
  (or LISTENING inside a voice session); Stop cancels synthesis/playback →
  INTERRUPTED → IDLE; TTS/playback errors → ERROR (2 s) → IDLE.
- Recoverable turn errors (provider/STT/TTS): ERROR (`detail` = message) for
  `error_display_s` (2 s) → LISTENING/IDLE. Unrecoverable-for-now conditions
  (missing API key at session start, microphone cannot open): ERROR held until
  “Try again” (`restart_session`) or `stop_session`.
- Mute: LISTENING with `detail="Microphone muted"`, microphone closed; unmute
  reopens + flushes + resets VAD/detector.

## 7. Concurrency model

- **UI thread:** Qt event loop only; receives events through queued signals
  (`EngineBridge` converts worker-thread events to Qt signals); never blocks on
  models, network or audio. Widgets send commands through the bridge.
- **Assistant worker:** one daemon thread (`assistant-worker`) runs the state
  machine. Public methods enqueue commands into a bounded queue (64, drop
  oldest on overflow); the worker pumps commands inside every poll loop so
  `stop_session`, `stop_response`, `set_muted`, `restart_session` and
  `shutdown` are handled promptly.
- **Helper threads:** Stage 4 runs provider `stream_chat()` on
  `assistant-provider` and sentence TTS on `assistant-tts-stream`, feeding
  bounded `delta_q` (64), `sentence_q` (8) and `audio_q` (4); the single
  `assistant-worker` loop pumps all of them plus the playback state and
  commands. Each turn has a monotonic `turn_id` and `_TurnCancel`; Stop,
  session end, preemption and barge-in cancel helpers cooperatively, join the
  TTS thread with timeout, and drop/unlink current + queued WAVs so stale
  audio can never play. A warmup daemon thread loads Silero → Whisper →
  starts the Kokoro worker on the first configured session.
- **Capture:** `sounddevice` callback puts copies into a bounded drop-oldest
  queue (`MicrophoneStream`, 64 chunks); `AudioManager` is the sole owner;
  the worker reads chunks and feeds Silero + `SpeechDetector` during normal
  capture, or feeds only the local wake engine while `AWAITING_WAKE`. Wake
  engine inference runs on the same `assistant-worker` thread (bounded by mic
  cadence, ~9 ms per 80 ms frame measured) — no extra wake thread is created.
- **Kokoro:** separate persistent subprocess (`python -m app.voice.tts_worker`)
  so its memory can be reclaimed and a crash does not take down the UI; the
  manager restarts it lazily on the next request. `TTSManager` uses request ids
  and a stdout reader thread; cancelled ids are discarded.
- **Playback:** `AudioManager` wraps `sounddevice` non-blocking playback;
  `stop_playback()` (callable from any thread) stops immediately. During
  playback the worker keeps reading mic chunks for barge-in detection.
- **Shutdown:** `Assistant.shutdown()` flags shutdown, joins the worker (6 s),
  then `tts.shutdown(3 s)` (stdin close → wait → terminate → kill) and
  `audio.close()`; idempotent. Per-turn cancel + `turn_id` guarantees late
  sentence audio can never play.
- All queues bounded; drop stale input on mute/unmute and after turns.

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
  `app.core.config.load_env()`; never logged, never committed. Stage 7.5 adds
  API-key/endpoint management for custom or local OpenAI-compatible providers,
  stored encrypted at rest with Windows DPAPI (env/`.env` override still
  honored).
- **App settings:** persisted separately (Stage 7) — theme, startup behavior,
  app/input/output language, custom instructions + reply language, response
  style/max length, microphone/speaker device, Kokoro voice/speed, VAD
  sensitivity, silence timeout, wake word, provider/model/base URL, memory/
  privacy toggles. Validate before applying; sensible defaults.
- **Provider scope:** Groq remains the default; optional OpenAI-compatible
  endpoints (cloud or user-run local Ollama/LM Studio) implement the same
  streaming `ChatProvider` contract (sentence-level streaming preserved; the
  app does not bundle a local model runtime). Translation models are browsed/
  downloaded from the Argos package index (Stage 7.5) with pinned en↔ja
  fallback; translation stays offline once installed.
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

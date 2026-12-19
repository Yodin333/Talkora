# Decisions Log

Record important technical decisions here with context, alternatives and
consequences. Statuses: `Accepted`, `Proposed`, `Superseded`.

---

## D-001 — Project root is `C:\Users\user\Desktop\AI assistent`
**Date:** 2026-12-17 · **Status:** Accepted

The user designated this folder (spelling as given, with a space) as the new
project location. The Python package inside is simply `app`; no extra nested
`PersonalAI/` folder was created so paths stay short. All docs/commands quote
the path.

## D-002 — Python 3.11.9 and a new project-local `venv/`
**Date:** 2026-12-17 · **Status:** Accepted

Both prototypes use 3.11.9, which is well supported by torch/Kokoro/Faster-Whisper.
A brand-new `venv/` was created with `py -3.11 -m venv`. Original environments
were only read (`pip freeze`, size/python checks) and remain untouched.

Alternatives: reuse one of the existing venvs (rejected: mixes concerns, risks
modifying originals, not self-contained); Python 3.14 (rejected: preview-era
wheel support risk for audio/ML stack).

## D-003 — Unified dependency set = merge of both freezes, newest version on conflicts
**Date:** 2026-12-17 · **Status:** Accepted

Both environments already agreed on torch 2.15.0, numpy 2.4.6, soundfile 0.14.0,
tokenizers 0.23.3, etc. Eight version conflicts (transitive utilities) were
resolved by taking the newer version from the `japanese-voice-ai` env:
`filelock 4.6.1, hf-xet 1.8.2, httpcore2 2.18.1, httpx2 2.18.1,
huggingface_hub 2.7.0, idna 3.22, PyYAML 6.0.5, tqdm 4.70.2`.
`en_core_web_sm 3.8.0` (spaCy English model used by Kokoro's G2P fallback) is
kept as a direct URL package.

Outcome: 124 packages installed; imports, Silero VAD, Whisper Japanese STT and
Kokoro Japanese TTS all verified. Details: `docs/DEPENDENCY_MIGRATION.md`.

Alternatives: install only `kokoro` + `faster-whisper` + `PySide6` and let pip
resolve from scratch (rejected: risks pulling untested versions and re-downloading
hundreds of MB; merged freeze reuses cached wheels).

## D-004 — Dependency pinning strategy
**Date:** 2026-12-17 · **Status:** Accepted

- `requirements.txt` — direct runtime deps with tested versions.
- `requirements-dev.txt` — `-r requirements.txt` + pytest.
- `requirements.lock.txt` — full transitive lock actually installed (source of
  truth for reproducing the verified environment).

Any dependency change must update all three (when relevant), be re-verified,
and update D-003/`DEPENDENCY_MIGRATION.md`.

## D-005 — Reuse prototypes by porting logic into modules; Kokoro stays a persistent subprocess
**Date:** 2026-12-17 · **Status:** Accepted

`ai_test.py` proves the pipeline works but is a single blocking script with
hard-coded paths. We port its logic into `app/voice/*`, `app/ai/*`, `app/core/*`
instead of rewriting algorithms. Kokoro keeps running in a dedicated persistent
subprocess (worker) launched with the **project** `venv`, loading `KPipeline`
once. Reasons: isolates Kokoro's memory footprint on an 8 GB laptop, a worker
crash doesn't kill the UI, and the protocol can be evolved to sentence-level
streaming with request ids.

Worker protocol direction (Stage 4): JSON lines on stdin
`{id, text, voice, speed, lang}`; stdout reserved for protocol events
(`audio`/`chunk`, `done`, `error`, each with `id`); all library prints redirected
to stderr. Cancellation drops late replies by id. This is **sentence-level**
streaming, never described as token-level audio streaming.

## D-006 — Wake-word engine: evaluate lightweight local options, provisional openWakeWord
**Date:** 2026-12-17 · **Status:** Superseded by D-028 (2026-12-18) — final selection openWakeWord

| Option | Pros | Cons |
|---|---|---|
| **openWakeWord** (ONNX, Apache-2.0) | Very light CPU, pure local, pip-installable, no account; multiple built-in phrases; custom phrases possible via training | Custom phrase needs training/data; built-in phrase set limited; Nepali/Japanese phrases not practical |
| **Porcupine** (Picovoice) | Accurate, easy custom phrases, low CPU | Free tier requires access key; custom phrase licensing limits; not fully open source |
| **Vosk small model + grammar** | Any configurable phrase incl. Japanese/Nepali, offline | Higher RAM/CPU than openWakeWord; grammar setup more complex |

Provisional plan: openWakeWord with a built-in English wake phrase selectable in
settings, local-only, disabled by default if CPU/false-activation is poor; fall
back to push-to-talk. Keep engine behind `wake_word.py` interface so a different
backend can replace it. Never upload mic audio for wake detection.

- **Stage 5 wake word (D-028):** `openwakeword==0.6.0` added to
  `requirements.txt` / `requirements.lock.txt` (adds `scipy==1.17.1`,
  `scikit-learn==1.9.1`, `narwhals==2.31.0`, `threadpoolctl==3.8.0`, ~45 MB;
  `onnxruntime==1.32.0` was already present). Selected for local ONNX wake
  detection with no account/paid service and a swappable engine seam; the
  first Voice session downloads ~3.6 MB of ONNX model files into
  `<data_dir>/wakeword/models` (one-time). Alternative engines (Porcupine
  access key/licensing, Vosk grammar heavier RAM/CPU) were rejected for v1.

## D-007 - Runtime data lives under `%LOCALAPPDATA%\PersonalAI`
**Date:** 2026-12-17 · **Status:** Accepted

SQLite database, logs and generated audio cache go to the per-user data dir
(overridable via `PERSONAL_AI_DATA_DIR`), not inside the repo, so Git stays
clean and installed copies work read-only. Implemented in `app/core/config.py`.

## D-008 — Core remains UI-independent; events bridge to Qt
**Date:** 2026-12-17 · **Status:** Accepted

`app.core`/`app.voice`/`app.ai`/`app.storage` never import PySide6. The
orchestrator exposes commands and emits plain-Python events/state changes; a Qt
adapter converts them to signals with queued connections. This enables the
future FastAPI backend (Stage 9) without rewriting the engine.

## D-009 — Groq model `openai/gpt-oss-20b` behind `ChatProvider`
**Date:** 2026-12-17 · **Status:** Accepted

Preserves the existing working configuration from `ai_test.py`. The provider
interface hides Groq specifics (streaming deltas, errors, cancellation) so other
OpenAI-compatible providers can be added later. API key comes from `GROQ_API_KEY`
via `.env`; key is never copied into this repo or logged.

## D-010 — Audio baseline constants preserved from prototype
**Date:** 2026-12-17 · **Status:** Accepted (tunable via settings in Stage 7)

- Capture: 16 kHz, mono, float32, 512-frame blocks (32 ms); pre-roll ~8 chunks.
- Silero threshold 0.5, silence limit 0.7 s, min speech 0.4 s.
- Whisper `base`, CPU, int8, beam_size 1, language auto-detect.
- Kokoro `lang_code='j'`, voice `jf_alpha`, speed 1.0, 24 kHz output.

These are the tested baseline; settings expose adjustments later. Any change
must be measured.

## D-011 — Git workflow
**Date:** 2026-12-17 · **Status:** Accepted

Single shared repository on `main`; commit each completed milestone. Agents
must check `git status` first, never overwrite uncommitted work, and update
`HANDOFF.md` each session. Git identity is configured globally
(`Yodin333 <yodintamang33@gmail.com>`).

## D-012 — Tests run without API keys; hardware/network tests are documented separately
**Date:** 2026-12-17 · **Status:** Accepted

Unit tests mock external services and never read real keys. Tests requiring a
microphone, speaker or network are marked/documented in `docs/TESTING.md` and run
manually during the relevant stage. Stage 1 adds the first unit tests for
configuration loading.

## D-013 — UI theming via palette tokens + generated QSS + dynamic properties
**Date:** 2026-12-17 · **Status:** Accepted

One frozen `Palette` dataclass per theme (`DARK`, `LIGHT`) feeds a
`string.Template` QSS stylesheet applied at `QApplication` level with the Fusion
style. Styling variants are chosen with Qt dynamic properties (`variant`, `chip`,
`card`, `tone`, `focused`), so widgets stay free of hard-coded colors.
Custom-painted widgets (`BrandMark`, `Waveform`, `ToggleSwitch`, status dots)
read the palette from `ThemeManager` and repaint on `theme_changed`. Icons are
line SVGs with `stroke="currentColor"`, recolored at render time and cached.

Consequences: adding a token means editing `tokens.py` (+ `styles.py` if used in
QSS); a full theme switch costs ~0.7 s because the whole stylesheet is
re-polished (measured, accepted for an occasional action). `theme_changed`
subscribers must be bound methods of QObject widgets, never free lambdas, so Qt
auto-disconnects them when widgets are deleted (bubbles/cards are recreated
often).

## D-014 — Stage 2 UI uses an in-memory MockStore with a store-like API
**Date:** 2026-12-17 · **Status:** Accepted

Pages never hard-code sample data. They read/write a small `MockStore(QObject)`
that exposes conversations/memories collections and `*_changed` signals, with
CRUD methods (`create_conversation`, `delete_conversation`,
`clear_conversations`, `add_memory`, `update_memory`, `delete_memory`,
`set_memory_enabled`). Chat replies are generated by a timed simulated stream
in `ChatPage` so Stop/Copy/Retry can be exercised without Groq or Kokoro.

Consequences: Stage 6 can swap in a SQLite-backed store/signals with limited
page changes; Stage 3/4 replace the demo reply with real events. All mock/demo
data is labelled in the UI. Nothing persists across restarts yet.

## D-015 — No new dependencies for Stage 2; two small UI deviations for legibility
**Date:** 2026-12-17 · **Status:** Accepted

No new dependencies were added for Stage 2 — `PySide6` (with `QtSvg`) sufficed.
Two minor deviations from `DESIGN_SYSTEM.md` for legibility: settings sub-nav
buttons use the checkable `NavItem` variant (`subnav`), and a `on_danger` token
was added so text/icons on the red danger button stay readable in both themes
(dark text on the light-red dark-theme button).

## D-016 — Stage 3 orchestrator: one worker thread + bounded command queue + polled helper threads
**Date:** 2026-12-17 · **Status:** Accepted

`app.core.assistant.Assistant` owns one daemon worker thread (`assistant-worker`)
that runs the whole state machine. Public methods (`start_session`,
`stop_session`, `restart_session`, `send_text(text, history)`,
`regenerate(history)`, `stop_response`, `set_muted`, `shutdown`) only enqueue
small commands into a bounded queue (max 64, drop-oldest on overflow). Events
are plain dataclasses (`app.core.events`) delivered to listeners on the worker
thread; `EngineBridge` turns them into queued Qt signals.

Calls that can block (Groq `complete()`, TTS synthesis) run on short-lived
daemon helper threads; the worker polls the result queue every `poll_interval_s`
(50 ms) while pumping commands, so Stop/session end stay responsive without
needing to interrupt a network call. Cancellation uses a per-reply
`threading.Event` (`_active_cancel`) plus a `_stop_requested` flag; a
`session_token` Event marks whether the voice session is still alive. Late
provider/TTS results after cancellation are ignored (late WAVs are deleted).
Stage 3 does not hard-kill the Groq HTTP request — the reply is simply dropped.

Alternatives: asyncio event loop (would add async plumbing to the Qt bridge and
make blocking Whisper/Kokoro calls awkward); one thread per turn (rejected:
uncontrolled threads and race-prone state).

## D-017 — Stage 3 keeps the prototype's non-streaming turns; Stage 4 adds streaming
**Date:** 2026-12-17 · **Status:** Accepted

Matching the existing working prototype (`ai_test.py`), a voice turn is:
transcribe → one complete Groq reply → one Kokoro synthesis of the whole reply
→ playback. `ReplyStarted` → `ReplyDelta(full text)` → `ReplyFinished(text,
False)` still emits through the same event API that Stage 4 will use for token
deltas, so the UI needs no change when streaming arrives. `ReplyFinished` is
emitted **before** TTS starts, so the chat bubble is final while the voice page
shows Generating speech / Speaking.

Text turns (Chat page) only call the provider: they never speak and never emit
`UserUtterance` or open the microphone. Voice turns snapshot conversation
history *before* emitting `UserUtterance`, so the new utterance is included in
the provider request exactly once even though the UI adds it to history when it
receives the event.

## D-018 — Error policy: recoverable errors auto-return, configuration/device errors wait for “Try again”
**Date:** 2026-12-17 · **Status:** Accepted

- Provider/STT/TTS errors during a turn emit `ErrorOccurred(message)` +
  `ReplyFinished("", True)` and show the ERROR state for `error_display_s`
  (2.0 s), then return to LISTENING (voice session active) or IDLE (text turn).
- Errors that make listening impossible — missing `GROQ_API_KEY` at session
  start, microphone cannot open / fails during a session — show ERROR and stay
  there (no mic, no warmup) until `restart_session` (“Try again”) or
  `stop_session`. This avoids a silent retry loop on a hot error.
- In Chat, an error bubble is display-only: the bubble shows the message, but
  the message content in history stays empty so errors are never sent back to
  the model; Retry removes the bubble and calls `regenerate(history)`.
- Provider errors are typed (`ProviderError` subclasses) with user-safe
  messages; raw exceptions/SDK details are logged by type only (never the key).
- `ChatProvider.missing_configuration_message()` lets the provider supply a
  specific hint; `GroqProvider` says to add `GROQ_API_KEY` to `.env` and restart.

## D-019 — Barge-in and echo behaviour: same detector, no echo cancellation
**Date:** 2026-12-17 · **Status:** Accepted (hardware comparison pending)

While the assistant speaks, microphone chunks are still read from
`AudioManager` and fed to the same Silero model + `SpeechDetector` used for
listening (the detector keeps a pre-roll ring buffer and was reset at playback
start). When `SPEECH_STARTED` fires, playback stops immediately, the state
becomes INTERRUPTED, and `_capture_barge_in()` keeps feeding the same detector
until `SPEECH_ENDED` (or `SPEECH_TOO_SHORT` aborts) so the user's complete new
utterance — including its first chunk — is transcribed and processed as the
next turn. The UI theme and voice page are unchanged.

There is **no acoustic echo cancellation (AEC)**. On open speakers the
assistant's own voice can be picked up by the microphone and trigger a false
barge-in (self-interruption loop); headphones are the supported default. Real
speaker-vs-headphone behaviour still has to be recorded manually in
`docs/TESTING.md`. Mic sensitivity settings are deferred to Stage 7; baseline
constants (threshold 0.5, min speech 0.4 s, silence 0.7 s, pre-roll 8 chunks)
stay as in D-010.

## D-020 — Engine lifecycle in the desktop app
**Date:** 2026-12-17 · **Status:** Accepted

- `run()` lazily imports `app.core.bootstrap.create_assistant()` (keeps
  `main_window.py` free of AI/audio imports), wraps it in `EngineBridge`, and
  injects the bridge into `MainWindow(theme, bridge=...)`.
- The voice session is active only while the Voice mode page is open:
  entering the page calls `bridge.start_session()`, leaving it calls
  `stop_session()`. Switching between other pages does nothing.
- Models load lazily on the first voice session via a daemon warmup thread (in
  order: Silero → Whisper → Kokoro worker `start()`), guarded by
  `_tts_lifecycle_lock` so shutdown cannot race a worker start. First Kokoro
  reply pays the one-time pipeline load (~26–43 s measured).
- `shutdown()` (also called from `MainWindow.closeEvent` and `run()`'s
  `finally`) flags shutdown, wakes the worker, joins it (6 s timeout), then
  calls `tts.shutdown(timeout=3)` and `audio.close()`; idempotent.
- `EngineBridge` also owns the thread-safe history snapshot (`snapshot_history`)
  registered as the Assistant's `history_provider`; `ChatPage.history_changed`
  feeds `bridge.set_history`.
- VoicePage mute now emits `mute_changed(bool)` → `bridge.set_muted`; the
  engine closes the microphone and shows LISTENING with detail
  “Microphone muted”; unmuting reopens, flushes and resets VAD/detector.

## D-021 — Stage 3 UI wiring: demo logic removed, pages stay dumb
**Date:** 2026-12-17 · **Status:** Accepted

`ChatPage(theme, store, bridge)` no longer contains timers or demo replies. It
adds a hidden assistant placeholder on `ReplyStarted`, fills it on
`ReplyDelta`, finalizes on `ReplyFinished` and shows errors via
`ErrorOccurred`. Voice utterances and replies from the engine appear in the
same timeline, so voice and text conversations share one history (in-memory
until Stage 6). `Pending`/empty cancelled placeholders are removed. `send_text`
and `regenerate` pass the history captured before the user message so the
engine adds the new user message itself.

`VoicePage` lost the Stage 2 preview state grid (states now come only from the
engine) and gained signals `stop_requested`, `restart_requested`,
`mute_changed(bool)` plus a hidden “Try again” button shown in `error`/
`offline`. State pills/labels updated: top bar “Chat & voice live”, sidebar
“Local voice · Groq AI” / “v0.1.0 · Stage 3 voice engine”, composer mic tooltip
“Microphone — opens Voice mode”. History, Memory and Activity pages remain
sample/mock data until later stages.

## D-022 — System prompt names the assistant “Personal AI”
**Date:** 2026-12-17 · **Status:** Accepted

The prototype system prompt (`Desktop\japanese-voice-ai\ai_test.py`) only said
“You are a helpful multilingual voice assistant.” In the first live Groq test
the model introduced itself as “ChatGPT” (「私はChatGPT、あなたのAIアシスタント
です。」), which is wrong for this product. The first line of
`DEFAULT_SYSTEM_PROMPT` is now `You are Personal AI, a helpful multilingual
voice assistant.`; everything else (understand the user's language, reply in
Japanese by default unless asked otherwise, short 1–3 sentence replies, avoid
unnecessary introductions/repetition) is unchanged from the prototype.
Trade-off: none technically — one line of prompt text. Live re-test confirmed
the reply 「私はPersonal AIです、あなたの音声アシスタントとしてお手伝いします。」.
Keep the identity line when prompts gain styles/memory injection in later
stages.

## D-023 — Live-test `.env` key handling
**Date:** 2026-12-17 · **Status:** Accepted

For the live Groq test the user explicitly approved copying only the
`GROQ_API_KEY` value from `Desktop\japanese-voice-ai\.env` into the project
`.env` (created from scratch, LF, no BOM). The value was written by script
without being printed, the file is listed in `.gitignore` (verified with
`git check-ignore -v .env`), and `git status` stays clean of it. Only
`.env.example` is tracked. Tests never read this key (they use
`monkeypatch.delenv` / explicit fake keys).

## D-024 — Typed replies: Text only (default) or Text + voice
**Date:** 2026-12-17 · **Status:** Accepted

User request: when writing a message in text, be able to choose whether the
reply is text only or both text and spoken voice.

- **UI:** `ChatComposer` has a checkable reply-mode button next to Voice mode:
  “Text only” (default, `volume-x` icon) ↔ “Text + voice” (`volume-2` icon;
  new `assets/icons/volume-2.svg`). The choice is captured when a message is
  sent or retried and the button is disabled while a turn is busy. It is kept
  in memory for the app session; persisting it belongs to Stage 7 settings.
- **Engine API:** `Assistant.send_text(text, history, *, speak=False)`,
  `Assistant.regenerate(history, *, speak=False)`, `EngineBridge.send_text` /
  `regenerate` forward the flag unchanged from `ChatPage`.
- **Text-only (default):** unchanged — THINKING → reply events → IDLE; no TTS,
  no playback, microphone never opened.
- **Text + voice:** the reply still finishes first (`ReplyFinished(text, False)`
  is emitted before speech, so the chat bubble finalizes and history updates).
  Then the engine runs GENERATING_SPEECH → `_synthesize_with_cancel()` →
  SPEAKING → `_play_text_audio()` → IDLE (or LISTENING if a voice session is
  active). The microphone is **never opened** for typed replies, and there is
  no barge-in (Stop cancels synthesis/playback via the existing
  `stop_response` command). TTS/playback errors use the normal recoverable
  ERROR path (`ErrorOccurred` + ERROR for `error_display_s` → IDLE). The temp
  WAV is deleted in `finally` and late cancelled results are discarded.
- **Composer busy state:** with `speak=True`, `ChatPage` keeps the composer
  busy (Stop visible, reply-mode toggle disabled) after `ReplyFinished` until
  the engine reaches a resting state (`idle`, `interrupted`, `error`,
  `listening`), preventing a new message from racing the speech. Text-only
  turns clear busy on `ReplyFinished` as before.
- **Warmup:** switching the toggle on sends `warmup_tts`, a new Assistant
  command that starts only the speech worker (`tts.start()` under
  `_tts_lifecycle_lock`) without loading VAD/Whisper or opening the mic, so
  the first spoken typed reply loads faster (Kokoro pipeline still loads on
  first synthesis; measured 27.47 s to SPEAKING in the live smoke).
- **Trade-off:** spoken typed replies are non-streaming in Stage 3 (the whole
  reply is synthesized after it completes), like voice turns; Stage 4
  streaming/sentence queue will apply to both paths.

## D-025 — Offline translation: Argos Translate, English ↔ Japanese only, dedicated page
**Date:** 2026-12-17 · **Status:** Accepted

User request: a separate offline translation feature that does not depend on
Groq or the conversation system, with modern UI, model management and
click-only local speech.

- **Engine:** `argostranslate==1.11.0` (CPU CTranslate2 + SentencePiece +
  embedded stanza sentencizer). Only `en→ja` and `ja→en` are exposed; Nepali
  and every other language are rejected explicitly. Alternatives considered:
  NLLB-200/M2M100 via transformers (much larger RAM/disk, slower on CPU),
  Helsinki-NLP Marian ONNX (extra runtime, larger combined footprint), cloud
  APIs (violates offline requirement). Argos is lightweight per direction
  (~130 MB installed) and probed at 0.07–0.16 s warm / 1–3 s cold on this
  laptop.
- **Dependency trade-off:** installs `stanza`, `sentencepiece`, `sacremoses`,
  `minisbd`, `emoji`; pip dry-run showed no downgrades of existing packages.
  `requirements.txt` pins `argostranslate==1.11.0` as a direct dependency.
- **Storage/laziness:** all Argos data lives under
  `<data_dir>/translation/` (`argos-data`, `argos-config`, `argos-cache`);
  env vars are set before the first Argos import and settings globals patched
  if it was already imported. Model status reads `metadata.json` from disk
  without importing Argos; Argos is imported lazily on the first translation.
  The stanza sentencizer pipeline is forced to `DownloadMethod.NONE` so it can
  never fetch resources at translation time; if `stanza==1.11.1` raises on the
  older checkpoints bundled inside Argos v1.1 packages when offline (missing
  `resources[lang]['packages']` / `feat_dropout` / `lexicon` / `all_caps`),
  `StanzaSentencizer.split_sentences` falls back automatically to a
  deterministic offline English/Japanese punctuation splitter
  (`_split_sentences_offline`).
- **Model management:** the official v1.1 package URLs are pinned in
  `ModelSpec` (`translate-en_ja-1_1.argosmodel`,
  `translate-ja_en-1_1.argosmodel` on `argos-net.com`). Installation streams
  to a `.part` file with progress and cancellation, validates the zip metadata,
  extracts safely, and deletes the archive (no duplicate 120 MB copies). Remove
  clears Argos caches, collects garbage so Windows releases model files, then
  deletes the package directory. Status checks never touch the network.
- **Auto detection:** pure-Python Unicode script detection. Kana → Japanese;
  Latin-only → English; Devanagari (e.g. Nepali), Hangul, Cyrillic and other
  unsupported scripts raise a clear error; Han-only text without kana is
  reported as ambiguous (manual 日本語 selection is offered) rather than
  silently treated as Japanese. Manual source selection overrides detection.
  With two languages, target 日本語 requires `en→ja` and target English requires
  `ja→en`.
- **Speech and resource sharing:** `bootstrap` creates one `TTSManager` and one
  `AudioManager` shared by `Assistant` and `TranslationManager` (no duplicate
  speech worker process, no second audio owner). Results are text-first and
  never auto-spoken; clicking the speaker icon explicitly calls
  `speak_translation(text, lang)`. Japanese uses `jf_alpha` / `lang='j'`;
  English uses `af_heart` / `lang='a'` (probed in the existing worker: cold
  23.55 s, warm 2.91 s). A replay cache keeps the last generated WAV until the
  result changes, speech is discarded, or shutdown (then deleted). Playback is
  serialized; a new speak request stops the previous playback before starting.
  Cross-feature preemption: translation speech calls `Assistant.
  stop_speech_if_active()` before playing (waits for audio to stop); Assistant
  calls `translation.stop_speech` before it synthesizes its own reply, so chat,
  voice and translation never play over each other. `TranslationManager.
  shutdown()` stops only translation threads/cache/playback — it does not shut
  down the shared speech worker or close the shared audio manager; the app
  owner (`EngineBridge.shutdown → Assistant.shutdown`) closes those once.
- **Independence:** `app/translation` never imports Groq/AI conversation code;
  translation works with sockets blocked once models exist. PySide6-free;
  `EngineBridge` only forwards commands and converts events to queued signals.
  (Stage 7.5/D-027 later adds a browsable catalog and additional language pairs;
  the en↔ja scope here remains the implemented baseline until then.)

## D-026 - Stage 4 streaming: sentence-level pipeline with per-turn cancellation

- **Provider API:** `ChatProvider.stream_chat(messages, *, cancel_event=None)` is
  a generator and deliberately **non-abstract**; the default delegates to
  `complete()` and yields the whole reply once. This keeps every existing fake
  and test working and lets future providers opt in. `GroqProvider` implements
  true streaming (`stream=True`), checks cancellation per chunk, closes the
  stream in `finally`, maps SDK errors through `_map_exception`, and raises
  `ProviderResponseError("Groq returned an empty response. Please try again.")`
  when no content arrives.
- **Sentence buffer:** `app/ai/streaming.SentenceBuffer` is the only place that
  decides sentence boundaries. It is **not thread-safe** and is fed only on the
  `assistant-worker` thread. Japanese/Nepali terminators split immediately;
  ASCII `.` waits for one look-ahead character and protects decimals
  (`3.14`), common abbreviations (`Mr.`, `e.g.`, `U.S.`) and single-letter
  initials; closing quotes/brackets stay attached; newlines split; a
  `max_chars=220` soft break (word boundary when possible, hard split for long
  CJK runs) prevents unbounded sentences. Speech is therefore **sentence-level
  streaming**, never token-level.
- **Single streaming turn:** `Assistant._run_stream_turn` replaces the Stage 3
  `_generate_reply`/`_synthesize_with_cancel`/`_play_with_barge_in` paths for
  both text and voice. Provider deltas feed `ReplyDelta` and the buffer; a
  bounded pending deque (16) provides backpressure on `delta_q` (64);
  completed sentences go to a bounded `sentence_q` (8) consumed by one TTS
  helper thread; its results go to a bounded `audio_q` (4). The worker plays
  strictly by sentence index, one WAV at a time, starting as soon as index 0 is
  ready - before the full reply finishes. Typed text-only turns never start
  TTS; `speak=True` typed turns play without opening the mic or barge-in; voice
  turns keep reading mic chunks during playback.
- **Cancellation:** every turn gets a monotonic `turn_id` and a `_TurnCancel`
  view combining the external event (Stop/preemption/session end) with an
  internal event (barge-in). Barge-in must stop provider/TTS helper threads
  without making `_capture_barge_in` see an external cancel, hence the split.
  On any cancel the worker sets `sentence_done`, joins the TTS thread (0.5 s),
  stops playback and unlinks the current + queued + drained WAVs; helper puts
  are bounded and abort on cancel. `ReplyFinished(partial, True)` is emitted
  only if the full reply was not already finished, so Stop during speech never
  duplicates it. Stale sentence audio can never reach the speaker.
- **State/event ordering:** THINKING → `ReplyStarted` → streamed `ReplyDelta` →
  `ReplyFinished(full, False)` → GENERATING_SPEECH → SPEAKING. For an
  immediate one-sentence reply the GENERATING_SPEECH transition is delayed
  until the provider stream is done or one extra poll tick has passed, so
  `ReplyFinished` always precedes the speech state. Errors: provider failure
  → `ErrorOccurred` → `ReplyFinished("", True)` → ERROR; TTS/playback failure
  keeps the already-finished text, reports `ErrorOccurred`, cleans audio and
  enters ERROR for `error_display_s`.
- **Timing:** one `TimingEvent` per turn with `turn_id`, `capture_s`, `stt_s`,
  `first_token_s`, `text_complete_s`, `first_audio_s`, `total_s`, `ram_mb`,
  `cancelled`. Durations are relative to the turn/provider start; `turn_id`
  comes from `itertools.count(1)`. RAM uses optional `psutil`, otherwise
  Windows `K32GetProcessMemoryInfo` (`psapi.GetProcessMemoryInfo` returned 0 on
  this machine). `EngineBridge.timing` forwards it as a queued Qt signal; the
  UI only appends deltas to the open assistant bubble.
- **Trade-offs:** helper threads are short-lived daemons rather than a fixed
  pool (one provider + one TTS thread per active turn, joined where possible);
  the provider thread is intentionally not joined on cancel because a fake or
  network client may be gated - it sees the cancel event and exits. The TTS
  helper blocks in `synthesize()` but that method checks its cancel event every
  50 ms and abandons/unlinks late WAVs. Memory stays bounded by the three queue
  sizes and the 16-sentence pending cap.

## D-027 - Roadmap additions: personalization, selectable voices, custom/local AI providers, translation catalog

Scope added after Stage 4 review (2026-12-18); Stage 5 (wake word) and Stage 6
(memory) keep their order and scope.

- **Kokoro voice selection (Stage 7):** the voice/speed/lang plumbing already
  accepts per-request values in `TTSManager` and `Assistant.synthesize`; Stage 7
  adds the verified available-Kokoro-voice list, previews, and persistent
  voice/speed settings. When a user selects a voice, verify its language code
  against the actual installed Kokoro model (no invented voice list). Assistant
  replies and the translation page's click-only speech both consume the
  settings through their existing per-request arguments.
- **Custom prompt / reply-language control (Stage 7):** a persisted "Custom
  instructions" text field plus a reply-language preset (Auto / English /
  Japanese / free-form) and existing response-style/max-length controls. Custom
  instructions are appended to `system_prompt` *after* the mandatory
  "You are Personal AI…" identity line (D-022), never replacing it, and are
  built through the existing `build_messages` path. Applies to text and voice
  turns equally and is visible in Settings → AI.
- **Custom and local AI providers (Stage 7.5, separate from Stage 7 settings
  store):** add an OpenAI-compatible `ChatProvider` (streaming + cancellation +
  typed errors, SSE parsing through explicit `httpx`, already present
  transitively). Users can configure an endpoint/base URL/model/optional key,
  including a **user-run** local Ollama/LM Studio server. Decision clarification:
  "local API" means connecting to such an external local endpoint, **not**
  bundling a local inference runtime and **not** exposing Personal AI as a
  local server (the latter remains Stage 9 documentation direction). This
  revises PROJECT_PLAN's old "Local LLM inference is out of scope" wording to
  "bundled local inference/runtime is out of scope". Groq stays the default.
  Settings → AI gets provider selection, endpoint/model/key fields and a "Test
  connection" button. API keys entered in the UI are stored encrypted at rest
  with Windows DPAPI (via `ctypes`, no new dependency); environment/`.env`
  values remain supported and take precedence where set; keys are never logged,
  emitted in events, or committed. The provider must honor sentence-level
  streaming and the existing per-turn cancel/cleanup contract.
- **Translation model catalog (Stage 7.5):** Stage 3.5 stays pinned to en↔ja
  for offline reproducibility. Stage 7.5 adds a "More models / Browse" flow
  using the official Argos package index (`argostranslate.package.
  update_package_index()` / `get_available_packages()`, lazily imported and
  cached locally; browsing/downloading needs internet, translation itself
  stays offline once installed). Existing safe staged install/progress/cancel/
  remove paths are reused. Language support expands via manual source/target
  selection from installed/downloadable pairs; auto-detect stays honest (only
  claims what Unicode-script detection can verify, otherwise prompts manual
  selection). Pin en↔ja metadata as an offline-safe fallback when the index
  cannot be fetched. Disk-size metadata shown per package; no silent downloads.
- **Ordering rationale:** Stage 7's persisted settings store is the foundation
  for personalization and voice selection; Stage 7.5 holds the larger provider
  + catalog extensions so Stage 7 remains cohesive and Stage 8's stability pass
  covers both new surfaces. No implementation is added before Stage 5 starts.

## D-028 - Stage 5 wake word: openWakeWord (local ONNX), built-in English phrases, push-to-talk fallback
**Date:** 2026-12-18 · **Status:** Accepted

**Comparison (revisit of D-006):**

| Option | Pros | Cons | Decision |
|---|---|---|---|
| **openWakeWord** (`openwakeword==0.6.0`, ONNX Runtime, Apache-2.0) | Local CPU inference, no account/key, small shared feature models + one phrase model, pip-installable, easy interface seam | Only built-in English phrases without training; first use downloads ~3.6 MB ONNX files; no Nepali/Japanese phrase | **Selected** |
| Porcupine (Picovoice) | Accurate, easy custom phrases, low CPU | Requires access key, not fully open source, licensing limits for custom phrases | Rejected for v1 (key/account + licensing) |
| Vosk small model + grammar | Any phrase incl. Japanese/Nepali, offline | Higher RAM/CPU than openWakeWord; extra model/grammar complexity and larger download | Rejected for v1 (budget/CPU; can swap behind `WakeWordEngine` later) |

**Selection and integration:**

- `app/voice/wake_word.py` is PySide6-free and exposes `WakeWordEngine`
  protocol, `OpenWakeWordEngine`, `WakeDetection`, the built-in catalog
  (`WAKE_PHRASES`: Hey Jarvis [default], Alexa, Hey Mycroft, Hey Rhasspy) and
  `get_wake_phrase` fallback. `app/core/bootstrap.py` injects a real
  `OpenWakeWordEngine(paths.wakeword_models_dir)` into `Assistant`;
  `wake_models` live under `%LOCALAPPDATA%\PersonalAI\wakeword\models`.
- Model files (`melspectrogram.onnx`, `embedding_model.onnx`, and the selected
  phrase model) are downloaded lazily/once by `OpenWakeWordEngine.ensure_ready`
  from the official openWakeWord v0.5.1 GitHub release (atomic `.part` then
  replace, 30 s timeout, size sanity check, user-safe `WakeWordError`).
  Audio scoring is 100% local; **microphone audio/features are never uploaded**
  and wake inference never calls the provider/STT/network.
- Microphone audio is 16 kHz float32 [-1, 1] on 512-sample (32 ms) chunks;
  the engine buffers to 1280-sample (80 ms) frames and scales float32 to int16
  PCM-range before calling openWakeWord's `Model.predict` (required because
  openWakeWord's mel-spectrogram preprocessor casts to int16). Detection uses
  threshold 0.5, 2 consecutive frames above threshold, 1.5 s cooldown and a
  model reset between phrases/turns.
- **Orchestrator policy (`Assistant`):** `wake_enabled=True` opens the mic only
  while awaiting a local wake phrase (`AWAITING_WAKE`), feeds chunks only to
  the wake engine (never VAD/STT/provider), then performs one normal VAD/STT
  capture/reply and returns to wake waiting. Wake off/unavailable/muted keeps
  the microphone closed and shows `IDLE`; push-to-talk (`push_to_talk()`)
  opens the mic for one utterance and falls back to `IDLE`. Post-wake capture
  has an 8 s timeout and closes the mic if wake is disabled mid-capture.
  Disabling the feature never leaves the mic open. Engine warmup is lazy on
  the first configured voice session; the legacy direct-listen path is kept
  for tests/backward compatibility when `wake=None`.
- **UI:** Voice page has a live mic status pill driven by `MicStatusChanged`
  (`Microphone active / muted / off`), wake toggle, phrase selector
  (built-in catalog), Push to talk button and wake-detection feedback; Settings
  Voice/Privacy expose the same wake toggle/phrase and live mic status. All UI
  wiring goes through `EngineBridge` commands/signals; UI never imports the
  wake engine or audio/STT libraries. Events added: `WakeWordDetected`,
  `WakeStateChanged`, `MicStatusChanged`; state `awaiting_wake`.
- **Dependency trade-off:** `openwakeword==0.6.0` pulls `onnxruntime==1.32.0`
  (already present transitively), `scipy==1.17.1`, `scikit-learn==1.9.1`,
  `narwhals==2.31.0`, `threadpoolctl==3.8.0` (~45 MB installed) and model
  files ~3.6 MB. No paid service, no account, no bundled LLM. Lock updated
  (`requirements.lock.txt`).

**Measurements (2026-12-18, `scripts/measure_wakeword.py`, this laptop, CPU):**

- Single-process CPU, 60 s of low-amplitude deterministic noise fed as app
  512-sample chunks/750 frames: wall 6.69 s, CPU 6.48 s, **8.9 ms/frame wall /
  8.65 ms/frame CPU**, **realtime factor 0.111** (about **10.8% of one core**
  while listening in real time; 97% of one core only when feeding as fast as
  possible), **0 quiet-noise detections**. ONNX load ~5–8.6 s (varies with
  machine load).
- Synthetic Kokoro TTS clips (16 kHz, no human voice): **6 negative clips
  (17.1 s English/Japanese speech) -> 0 false activations** (max score 0.000);
  **2 positive "Hey Jarvis" clips -> 2/2 detected** (max scores 0.999/0.998).
  Detection uses two frames above 0.5, so a single bad frame does not trigger.
- **Limits:** these are synthetic/quiet-audio measurements, not a human
  microphone field test; false wakes on real room noise/speakers and Japanese/
  Nepali speech are still to be checked manually. No echo cancellation:
  speaker playback can be picked up by the mic on open speakers (headphones
  recommended; same caveat as barge-in D-019).

## D-030 - Stage 8 optimization, instrumentation, stability (2026-12-18)

**Date:** 2026-12-18 · **Status:** Accepted

**Scope:** Optimization, instrumentation and stability hardening (on top of Stages 0–7.5).

**Decisions:**
- **Activity page live metrics:** Activity page renders real `TimingEvent` data (first audio, STT, first token, text complete, total, RAM and per-turn CPU) with `—` before the first turn; no demo/sample values.
- **Performance visibility toggle:** `performance.show_timings` controls metric visibility; `EngineBridge.engine_status_snapshot()` supplies generic service status without exposing credentials, endpoints or engine library names.
- **CPU-first tuning:** Conservative OpenMP/MKL/BLAS env defaults (`configure_cpu_environment()`) set before model imports; `torch.set_num_threads(2)` + one interop thread in bootstrap; explicit env overrides still win; Whisper stays CPU `int8`/`beam_size=1`; bounded 160 ms page fade and no idle animation timers retained.
- **Robustness/stability:** Microphone/device, provider/network, TTS/playback, cancellation and idempotent shutdown paths retained by existing tests; safe errors now visible on Activity instead of only in chat.
- **Verification:** `compileall -q app tests scripts` clean; full `pytest -q` **298 passed** (offscreen Qt). Human mic/speaker/room-noise checks documented in `TESTING.md` remain recommended, not automated claims.


## D-029 - Stage 6 memory: SQLite conversation history + personal memory, unified store interface

**Date:** 2026-12-18 · **Status:** Accepted

**Scope:** Persistent storage for conversation history and personal memory (Stage 6).

**Design decisions:**

- **SQLite with WAL mode** (`database.py`): Single file at `%LOCALAPPDATA%\PersonalAI\personal_ai.db`. WAL enables concurrent reads during writes. Foreign keys enforced. Schema version table for future migrations.
- **Schema** (from ARCHITECTURE.md §8):
  - `conversations`: id, title, created_at, updated_at, deleted_at (soft delete)
  - `messages`: id, conversation_id FK (CASCADE), role, content, modality, language, created_at, meta_json
  - `memories`: id, content, created_at, updated_at
  - `app_settings`: key/value_json (stores memory_enabled toggle)
- **HistoryStore** (`history.py`): CRUD for conversations/messages, search (LIKE on title+content), soft/hard delete, provider-format history for Assistant context window.
- **MemoryStore** (`memory.py`): CRUD for personal memories, enabled toggle (persisted in app_settings), separate from history.
- **Unified StoreInterface** (`app/interface/stores.py`): Protocol + adapters so UI pages work with both MockStore (tests) and real stores (production). Adapters emit Qt signals (`conversations_changed`, `memories_changed`, `memory_enabled_changed`) for reactive UI.
- **UI wiring**: `MainWindow` creates `CombinedStoreAdapter` from bridge's stores; `HistoryPage`, `MemoryPage`, `ChatPage`, `SettingsPage` all use the unified interface. `EngineBridge` exposes `history_store()` and `memory_store()`.
- **Bootstrap**: `create_assistant()` creates DB, stores, attaches to Assistant; default history provider reads most recent conversation.
- **No automatic memory extraction**: Personal memories are only added explicitly by user (Stage 6); Stage 7 may add LLM-assisted extraction with confirmation.
- **Tests**: Existing UI smoke/integration tests pass with real stores; MockStoreAdapter preserves test behavior.


## D-034 ? Conversation persistence/restore + explicit voice-control semantics (2026-12-19)
**Date:** 2026-12-19 ? **Status:** Accepted (implemented, uncommitted)

- Chat messages are persisted to SQLite via `HistoryStore` (add/update/delete/get/list) and restored on startup only when `privacy.save_conversations` is enabled. UI messages carry DB IDs to keep UI/storage consistent.
- Voice controls have distinct semantics: **Stop Speaking** stops playback only; **Mute Microphone** disables input; **End Conversation** stops playback/capture/pending work and returns to wake/idle.
- Continuous listening (`voice.continuous_listen`, default off) allows follow-up turns after wake-word activation until muted/disabled/ended. Barge-in (`voice.barge_in`, default on) is configurable and wired end-to-end.
- System prompt assembly uses `build_system_prompt_with_priority()` so explicit reply language overrides custom instructions for language choice; custom instructions remain active for tone/behavior.

**Consequence:** Behavior is more predictable and testable; persistence respects the existing privacy toggle. Real microphone/room-noise/speaker-echo verification remains a manual check.

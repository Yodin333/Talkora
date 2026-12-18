# Development Status

**Last updated:** 2026-12-18
**Current stage:** Stages 0 + 1 + 2 + 3 + 3.5 + **4 (Streaming pipeline)** **implemented & verified** → next: **Stage 5 (Wake word)**
**Pending user input:** none blocking. Human hardware check still
recommended: speak to Voice mode with the real microphone, on headphones vs
laptop speakers (see `TESTING.md`).
**Roadmap note (2026-12-18, D-027):** Stage 7 now includes custom
instructions/reply language and selectable Kokoro voices; a new **Stage 7.5**
adds OpenAI-compatible custom/local (user-run Ollama/LM Studio) AI providers
with DPAPI-encrypted key management and a browsable/downloadable Argos
translation model catalog.

### Stage 4 — Streaming pipeline (complete)
- **Groq streaming:** `GroqProvider.stream_chat()` uses `stream=True`, yields content deltas, checks `cancel_event` before/between/after chunks, closes the stream in `finally`, maps errors to typed `ProviderError` subclasses and rejects empty responses. `ChatProvider.stream_chat()` is a non-abstract generator defaulting to `complete()` for legacy fakes.
- **Sentence buffer (`app/ai/streaming.py`):** `SentenceBuffer`/`split_sentences` split incrementally on Japanese (`。！？`), English (`.?!…`, look-ahead, decimals/abbreviations/initials protected), Nepali (`।॥`) punctuation, closing quotes attached, newline splits, `max_chars=220` fallback.
- **Streaming turn (`app/core/assistant.py`):** provider deltas → `ReplyDelta` events; sentences → bounded queue (8) → Kokoro helper thread (request ids via existing `TTSManager` cancel protocol) → bounded audio queue (4) → ordered non-overlapping playback starting before the reply finishes. Per-turn monotonic `turn_id` and `_TurnCancel`; Stop/barge-in/session end clean up current + queued WAVs so stale audio never plays. Typed replies text-only by default; `speak=True` plays without mic/barge-in.
- **Timings (`app/core/timing.py`, `TimingEvent`):** capture, STT, first token, text completion, first audio, total, RAM (Windows `K32GetProcessMemoryInfo`, optional psutil), `cancelled`; forwarded via `EngineBridge.timing`.
- **Errors:** provider error mid-stream reports `ErrorOccurred` before `ReplyFinished`, cleans audio, ERROR for `error_display_s`; TTS/playback errors keep completed text and clean up. UI appends streamed deltas in `ChatPage`.
- **Verification (2026-12-17/18):** **240 pytest passed** (+22 new tests: `test_streaming.py`, provider streaming cases, `test_assistant_streaming.py`, UI delta append, integration streamed reply + timing) + `compileall` clean. Live Groq streaming smoke: 9 deltas, first token 1.84 s, 2 sentences; no key/secrets printed.

### Stage 3.5 — Offline English ↔ Japanese translation (complete)
- **Engine:** `argostranslate==1.11.0`, English ↔ Japanese only (Nepali and other scripts rejected explicitly; Kanji-only auto-detect prompts manual 日本語 selection).
- **Storage & lazy init:** `<data_dir>/translation/` (`argos-data`, `argos-config`, `argos-cache`, `staging`); filesystem metadata status without importing Argos; streamed `.argosmodel` install with progress/cancel and archive cleanup; remove clears Argos caches + GC. Stanza sentencizer forced offline (`DownloadMethod.NONE`) with a deterministic punctuation SBD fallback (`_split_sentences_offline`) when Stanza 1.11.1 cannot load the older checkpoints bundled inside Argos v1.1 packages offline.
- **Code separation:** PySide6-free `app/translation/{errors.py, language_detector.py, translator.py, translation_manager.py}`; `TranslationPage` + `EngineBridge` forwarding only. Single shared `TTSManager` + `AudioManager` created in `bootstrap` and shared by `Assistant` and `TranslationManager` with cross-feature speech preemption.
- **Text-first & click-only speech:** results arrive as text with no autoplay; speaker button generates/replays speech (`jf_alpha` / `lang='j'` for Japanese, `af_heart` / `lang='a'` for English), shows loading/playing state, stops when leaving the page, and discards cache on Clear or new translation.
- **Verification (2026-12-17):** **218 pytest passed** (+108 new tests) + `compileall` clean; real offline verification with both official v1.1 models installed in `%LOCALAPPDATA%\PersonalAI\translation` and network sockets blocked passed (`en→ja` 5.25 s cold, `ja→en` 0.62 s warm; `jf_alpha` 3.65 s audio in 68.33 s cold worker, 0.016 s cache replay; `af_heart` 2.10 s audio in 11.86 s; Groq/Assistant untouched, zero leftover WAVs).

## Summary

Personal AI now runs a **sentence-level streaming text + voice engine** behind the
PySide6 desktop UI:

- **Chat page** sends text through `EngineBridge` → `Assistant` → Groq
  (`openai/gpt-oss-20b`) and renders streamed deltas, errors, Stop and Retry
  from real engine events. Typed replies are **text only by default**; the composer toggle
  “Text only / Text + voice” makes the engine also speak the reply with Kokoro
  after the text is final (Stop cancels speech; the microphone is never opened
  for typed replies).
- **Voice mode page** starts a live voice session: real microphone capture →
  Silero VAD → Faster-Whisper `base` (CPU int8, language auto-detect) → Groq →
  Kokoro `jf_alpha` worker (24 kHz) → speaker playback, with **voice barge-in**
  (stop playback, capture the complete new utterance) and Stop speaking /
  Mute microphone / Try again controls. Voice utterances and replies appear in
  the Chat timeline.
- Without a key, Voice mode shows a clear ERROR state with “Try again” and the
  app still works (text send shows the error in a bubble).

Still **mock/sample data**: Chat history, Memory, Activity pages, and the
conversation store is in-memory (resets on exit). Persistent storage is Stage 6,
persistent settings + mic sensitivity/device controls Stage 7, wake word
Stage 5, streaming voice pipeline Stage 4.

## What exists

| Area | State |
|---|---|
| Git repository (`main`) | Stage 0+1 `e956ce8`; Stage 2 `e96bbaa`; fade fix `6aa8194`; Stage 3 `96bfbd5`; identity fix + live-test docs `1c4c4b3`; reply-mode follow-up `2eb5186`; Stage 3.5 WIP `65b18aa`; Stage 3.5 completed on top |
| `main.py` | Launches the desktop app via `app.interface.main_window.run()` |
| `app/core/config.py` | `AppPaths`, `default_data_dir`, `get_paths`, `load_env`, `translation_dir` (`<data_dir>/translation`) |
| `app/core/events.py` | `AssistantState` (10 states), `StateChanged`, `UserUtterance`, `ReplyStarted`, `ReplyDelta`, `ReplyFinished`, `ErrorOccurred` |
| `app/core/assistant.py` | `Assistant` orchestrator: worker thread + bounded command queue, text/voice turns, `send_text/regenerate(..., speak=False)` spoken typed replies (no mic; Stop/errors handled), `warmup_tts`, `attach_translation` + `stop_speech_if_active` preemption, barge-in, errors, mute, restart/stop, warmup, shutdown |
| `app/core/bootstrap.py` | `create_assistant()` wires real `AudioManager`, `SileroVadModel`, `SpeechToText`, `TTSManager`, `GroqProvider`, and attaches `TranslationManager(ArgosTranslator(paths.translation_dir), ...)` sharing `AudioManager` + `TTSManager` |
| `app/translation/` | PySide6-free offline translation: `errors.py`, `language_detector.py` (en/ja script detection), `translator.py` (`ArgosTranslator`, lazy init, `<data_dir>/translation`, offline SBD fallback, streamed install/cancel/remove), `translation_manager.py` (worker thread, text-first events, click-only speech + replay cache, cross-feature preemption) |
| `app/ai/prompts.py` | Default system prompt (“You are Personal AI…” — Japanese-first, short replies), `build_messages`, `clean_history` |
| `app/ai/providers/` | `ChatProvider` ABC + typed `ProviderError`s (`base.py`); `GroqProvider` with env key, `complete()`, error mapping (`groq_provider.py`) |
| `app/voice/errors.py` | `VoiceError`, `AudioError`, `MicrophoneError`, `PlaybackError`, `SpeechToTextError`, `TTSError`, `TTSCancelled` |
| `app/voice/microphone.py` | `MicrophoneStream` (16 kHz mono float32, 512-frame blocks, bounded drop-oldest queue), device listing |
| `app/voice/vad.py` | `VadConfig`, `DetectionSignal`, `SpeechDetector` (threshold 0.5, 0.7 s silence, 0.4 s min speech, 8-chunk pre-roll, reset-safe), `SileroVadModel` |
| `app/voice/speech_to_text.py` | `SpeechToText` Faster-Whisper singleton (`base`, CPU, int8, beam 1, no VAD filter, no previous-text conditioning), `TranscriptionResult` |
| `app/voice/text_to_speech.py` | `TTSManager` for persistent worker subprocess: request ids, cooperative cancel, late-file cleanup, crash restart, `shutdown` |
| `app/voice/tts_worker.py` | Ported Kokoro worker (`KPipeline(lang_code='j')` + lazy `'a'`/`'j'` cache, `jf_alpha`/`af_heart`, speed 1.0, 24 kHz, `split_pattern=r'\n+'`), JSON-line protocol, stdout reserved |
| `app/voice/audio_manager.py` | `AudioManager` single owner: input open/close/flush/read, `play_file`/`play_audio`, `stop_playback`, `is_playing`, device setters, `close`; `SoundDevicePlayback` |
| `app/interface/bridge.py` | `EngineBridge(QObject)`: queued signals from Assistant & TranslationManager events, command forwarding (`send_text`/`regenerate` with `speak`, `warmup_tts`, translation/speech/model commands), thread-safe history snapshot |
| `app/interface/pages/chat_page.py` | Live chat: `send_text`, `regenerate` (with `speak` flag), streaming-ready reply handlers, composer busy through spoken replies (`on_engine_state`), error bubbles (display-only), Stop, Retry, voice utterances in timeline |
| `app/interface/pages/voice_page.py` | Live states only (preview grid removed), Stop speaking (thinking/generating_speech/speaking), Try again (error/offline), Mute (Ctrl+M), Switch to chat |
| `app/interface/pages/translation_page.py` | Offline `TranslationPage`: Auto-detect/English/日本語 selectors, Swap, char counter + Ctrl+Enter, Clear/Translate, selectable result, Copy with feedback, click-only Speak/replay with loading/playing status, Offline models install/cancel/remove UI |
| `app/interface/main_window.py` | `MainWindow(theme, store=None, bridge=...)`; starts/stops session entering/leaving Voice page; stops translation speech when leaving Translation page; toggle-on triggers `bridge.warmup_tts()`; `state_changed` also forwarded to ChatPage; `shutdown()` on close; `run()` builds real engine via lazy bootstrap import |
| `app/interface/components/` | `ChatComposer` reply-mode toggle “Text only / Text + voice” (default text-only, disabled while busy) with `volume-2` icon; `Sidebar` entry `"translation"` (`languages` icon, `Ctrl+3`), footer updated to offline translation + `v0.1.0 · Stage 3.5 offline translation`; `TopBar` “Chat & voice live” |
| `app/interface/themes/`, `icons.py`, `mock_data.py`, other pages | `styles.py` adds translation panels/progress/notice QSS; `assets/icons/` now 31 SVGs (+`languages`, `arrow-left-right`, `download`); History/Memory/Activity still sample data |
| `tests/unit/` | `test_config.py` (7), `test_ai_provider.py` (9), `test_voice_input.py` (10), `test_tts_manager.py` (6), `test_speech_to_text.py` (5), `test_assistant.py` (37), `test_ui_smoke.py` (34), `test_translation_language_detector.py` (26), `test_translation_translator.py` (23), `test_translation_manager.py` (33), `test_ui_translation.py` (16) |
| `tests/integration/` | `test_ui_engine_integration.py` (12: 6 chat/voice + 6 translation/preemption) — real MainWindow + EngineBridge + Assistant + TranslationManager with fakes |
| `.env` | Exists locally (git-ignored, never committed): `GROQ_API_KEY` copied from the prototype after explicit user approval (2026-12-17); only `.env.example` is tracked |
| Original prototypes | Untouched (read-only references) |

## Stage 3 — what works

- **Text chat:** Enter/send → user bubble → `ReplyStarted` (hidden placeholder)
  → `ReplyDelta(full reply)` → `ReplyFinished` → assistant bubble + Retry +
  history sync to the bridge. Multi-turn history is passed to the provider
  (system prompt + trimmed history + new user message).
- **Reply mode (Text only / Text + voice):** composer toggle defaults to Text
  only (no TTS, no mic — unchanged). With Text + voice, the text reply is
  finalized first, then GENERATING_SPEECH → Kokoro synthesis → SPEAKING → IDLE
  (or LISTENING inside a voice session); the composer stays busy with Stop
  until speech ends. Stop cancels synthesis or playback (INTERRUPTED → IDLE,
  temp WAV deleted); TTS/playback errors show ERROR for 2 s → IDLE. Switching
  the toggle on calls `warmup_tts()` (starts only the speech worker). Retry
  uses the current toggle. The choice lasts for the app session (persisting it
  is Stage 7).
- **Stop / Retry / errors:** Stop sends `stop_response`; the engine emits
  `ReplyFinished("", True)` (empty placeholder removed) or keeps partial text.
  Errors show in a display-only bubble (not included in history) with Retry
  calling `regenerate(history)`. New conversation / loading another
  conversation cancels an in-flight reply silently.
- **Voice mode:** entering the page starts the session; the engine warms VAD →
  Whisper → Kokoro worker in a background thread, opens the microphone and shows
  LISTENING. Speech → SPEECH_DETECTED → TRANSCRIBING → THINKING →
  GENERATING_SPEECH → SPEAKING → LISTENING.
- **Barge-in:** speech during playback stops playback immediately, shows
  INTERRUPTED, captures the full new utterance and processes it as the next
  turn (speaks the new reply, continues listening).
- **Stop speaking:** works during thinking (cancels the reply), during speech
  generation (cancels TTS, deletes late WAV) and during playback (stops audio,
  INTERRUPTED ~0.5 s, LISTENING). Voice session stays alive.
- **Errors:** provider/STT/TTS errors → ERROR state for 2 s → LISTENING (voice)
  or IDLE (text). Missing API key or microphone failure → ERROR held (no mic)
  until “Try again”/restart or leaving the page. Error messages are user-safe
  typed messages.
- **Mute:** button or Ctrl+M closes the microphone, state LISTENING with detail
  “Microphone muted”; unmuting reopens, flushes stale audio and resets
  VAD/detector.
- **Shutdown:** leaving Voice mode stops the session and releases the mic
  (state IDLE); closing the window joins the worker thread, shuts down the
  Kokoro worker and closes audio.

## Verification (Stage 3, 2026-12-17)

- `.\venv\Scripts\python.exe -m pytest -q` → **110 passed** (104 unit + 6
  integration, 15 added for reply mode), headless
  `QT_QPA_PLATFORM=offscreen`; details in `TESTING.md`.
- **Real-engine/device smoke (manual scripts):**
  - Silero loaded (8.9 s fresh process incl. torch import); silence P 0.011–0.027.
  - Kokoro worker via `TTSManager`: 「こんにちは、今日はいい天気ですね。」 →
    3.05 s of 24 kHz audio; first request 36.9 s incl. one-time pipeline load
    (26–43 s across runs), follow-up 2.65 s audio in 4.0 s; clean shutdown.
  - Whisper: Kokoro WAVs transcribed as 「こんにちは、今日はいい天気ですね。」
    (`ja`, p=0.99, 3.7 s) and 「私はイエアシスタントです。」 (`ja`, p=0.99) —
    real TTS→STT round trip works.
  - Real microphone: default device opened in 0.53 s, 40 chunks read, quiet-room
    RMS 0.0012; real playback: 1.80 s WAV played in 2.08 s.
  - Real bootstrap + UI offscreen with no `.env`: Voice mode ERROR detail =
    exact missing-key message, mic not opened, “Try again” visible; back to chat
    → IDLE; text send → error bubble, history clean; close → worker/TTS stopped.
  - `main.py` launched offscreen and stayed alive 6 s.
- **Live Groq + live voice pipeline (real `.env`, real models, 2026-12-17):**
  - Text chat through offscreen `MainWindow` → `EngineBridge` → `Assistant`:
    Japanese turn 1 in 8.11 s (cold), English follow-up using history in 0.61 s.
    First reply called itself “ChatGPT”, so the system prompt now starts “You
    are Personal AI, …” (D-022); re-run replied 「私はPersonal AIです、あなたの
    音声アシスタントとしてお手伝いします。」 in 1.74 s.
  - Voice loop with real Silero + Whisper + Groq + Kokoro worker (fake mic fed
    real Kokoro-synthesized speech, fake playback): `listening` →
    `speech_detected` → `transcribing` → transcript (`ja`) → `thinking` →
    reply → `generating_speech` → `speaking` → `listening`; clean shutdown, no
    leftover WAVs. First reply TTS ≈ 16–17 s (Kokoro pipeline load), warm ≈ 9.6 s
    for a two-sentence reply; Whisper ≈ 2–3.7 s per clip; Groq ≈ 0.4–1.5 s.
  - Barge-in with real models: second Kokoro-synthesized question pushed during
    playback → playback stopped, `interrupted`, complete new utterance
    transcribed → English reply spoken → `listening`.
- **Live real-model text+voice typed-reply smoke (2026-12-17):** real Groq +
  real Kokoro through `create_assistant()` with guarded fake playback (timer,
  no audible output) and a mic factory that raises if opened: `warmup_tts`
  worker alive in 0.02 s; 「自己紹介を1文でお願いします。」 → reply
  「私はPersonal AIで、あなたの質問や相談に対して日本語でサポートいたします。」;
  `ReplyFinished` 1.77 s, `speaking` 27.47 s (cold Kokoro pipeline load), real
  audio 7.22 s → `idle`; second turn stopped while speaking → `interrupted`
  0.02 s → `idle`; no leftover WAVs, mic never opened, clean shutdown.
- **Not yet verified (human hardware):** a person speaking into the real
  microphone in the GUI with real audible playback, and barge-in on laptop
  speakers vs headphones (echo/noise notes in `TESTING.md`).

## Known issues / limitations

- **Human hardware check pending:** live Groq text, real-model voice loop and
  synthetic-audio barge-in passed, but a human speaking into the real microphone
  in the GUI (and speakers-vs-headphones barge-in/echo behaviour) has not been
  recorded yet. The `.env` key came from the prototype with explicit user
  approval; never print/commit `.env`.
- **Non-streaming voice (by design for Stage 3):** one full Groq reply, then
  one Kokoro synthesis of the whole reply. First spoken reply can take tens of
  seconds on cold start (Kokoro pipeline load 26–43 s; VAD+Whisper warmup too).
  Stage 4 adds sentence-level streaming.
- **No echo cancellation:** on open speakers the assistant's own voice may
  trigger barge-in; headphones are the supported default. Needs the manual test
  and possibly tuning in Stage 7/8.
- **Stop during provider call** drops the reply when it arrives; the Groq HTTP
  request itself is not aborted (no streaming yet).
- **Reply mode is session-only and non-streaming:** the Text only / Text +
  voice toggle resets to Text only on restart (persisted settings are Stage 7),
  and a spoken typed reply waits for the full text reply before Kokoro runs, so
  the first spoken reply is slow on a cold worker (~25.7 s Kokoro load measured
  live).
- **Voice history language:** Whisper auto-detects language; the system prompt
  asks for short Japanese-default replies and the model switches to English
  when the user does (verified live for Japanese and English; Nepali not yet
  tested live).
- **Chat/history/memory still in-memory:** conversations reset on exit; History,
  Memory, Activity pages still show Stage 2 sample data. Settings controls other
  than theme/memory toggle/delete history remain placeholders (Stage 7).
- **Theme switch cost** ~0.7 s (whole-app QSS re-polish), unchanged.
- **Offscreen Qt** has no system fonts here — visual checks need `windows`
  platform; UI tests assert state only.
- **PowerShell piping gotcha:** Japanese piped into `python -` is mangled to
  `?` unless `$OutputEncoding = [System.Text.UTF8Encoding]::new($false)`.
- `venv/` is ~2.25 GB; folder name contains a space — quote paths.

## What is NOT started

Stage 4 streaming pipeline (Groq streaming + sentence buffer + sentence queue +
ordered playback + cancellation at every stage + timing instrumentation),
Stage 5 wake word, Stage 6 SQLite memory/history, Stage 7 persistent settings
(incl. devices, voice, speed, VAD sensitivity), Stage 8 optimization/stability
hardening, Stage 9 web-readiness/API boundary docs.

# Agent Handoff — Personal AI

**Last Updated:** 2026-12-19  
**Git Branch:** `main` (uncommitted working tree: conversation persistence/controls + voice/language UI fixes + docs refresh; awaiting review)
**Test Status:** 320 passed (`.\venv\Scripts\python.exe -m pytest -q`, `$env:QT_QPA_PLATFORM='offscreen'`)

---

## 1. Current State

Stages 0–9 are implemented. Stage 7.5 (provider management + translation model catalog), Stage 8 (optimization/instrumentation/stability), and Stage 9 (web-readiness/FastAPI contract docs) are complete. Human microphone/speaker/room-noise checks remain recommended.

### What is implemented (current working tree, uncommitted)
- **Conversation persistence/recovery:** `ChatPage` restores the last conversation on startup when `privacy.save_conversations` is enabled; messages are persisted to SQLite through `HistoryStore` (add/update/delete/get/list). `UIMessage` preserves DB IDs so UI and storage stay in sync. Error/partial assistant messages are also persisted appropriately.
- **Continuous listening + barge-in control:** `voice.continuous_listen` and `voice.barge_in` are persisted settings (default `False`/`True`). Voice page and Settings toggles stay in sync; turning continuous listening off stops follow-up capture after the current turn. Barge-in can be disabled so the assistant finishes speaking before listening resumes.
- **Distinct voice controls:** `Stop Speaking` stops playback only; `Mute Microphone` (Ctrl+M) disables input; `End Conversation` stops playback/capture/pending work and returns to wake/idle. Voice session is not stopped just by switching pages.
- **Prompt/language/provider UI fixes (Prompt 7):** system prompt is rebuilt from current settings (`build_system_prompt_with_priority`), reply-language/custom instructions are applied correctly, voice input language selector is wired, and voice/provider/model/voice metadata shown in the UI reflects active runtime/settings.
- **Provider/translation/platform baseline (committed earlier):** provider-agnostic AI connections (Online/Local) with DPAPI-encrypted secrets, OpenAI-compatible/Gemini/Cohere/Cloudflare/Ollama adapters, connection tests/model discovery, optional single-hop fallback, offline Argos translation + model catalog, PySide6 UI, local STT/TTS/wake/VAD, activity timings, and FastAPI contract docs.

### Important behavior notes
- Saved API keys are encrypted with Windows DPAPI (CurrentUser) and never shown after save; tests assert no plaintext key in DB.
- Legacy `.env` `GROQ_API_KEY` / old Groq/custom settings migration remains supported when appropriate; Groq is not hard-required as default.
- Backup fallback is opt-in and single-hop; it never silently replaces the active connection.
- Provider/model discovery and connection tests run in background via bridge worker and do not mutate the active runtime connection.
- `app/interface/main_window.py` and `app/interface/bridge.py` still contain none of the forbidden strings (`sounddevice`, `faster_whisper`, `groq`, `kokoro`, `sqlite3`).

### What is implemented
- **Provider core:** `ChatProvider` extended with capabilities/model discovery/test/close (`app/ai/providers/base.py`); shared HTTP/SSE/error-redaction helpers (`http_utils.py`); provider catalog split into Online/Local (`catalog.py`); OpenAI-compatible `httpx` adapter with SSE streaming + `/models` + test (`openai_compatible_provider.py`); Ollama adapter (`ollama_provider.py`); Google Gemini native adapter (`gemini_provider.py`); Cohere v2 adapter (`cohere_provider.py`); Cloudflare Workers AI adapter (`cloudflare_provider.py`); factory (`factory.py`).
- **Runtime:** `ActiveConnectionManager` + `UnifiedAIService` (`app/ai/service.py`) with hot-switch and optional single-hop backup fallback (disabled by default). Fallback use is reported as a safe event (`BackupFallbackUsed`).
- **Secure storage:** DPAPI protector (`app/storage/secrets.py`); SQLite schema v2 `ai_connections` table (`app/storage/database.py`); `AIConnectionStore` CRUD/active/fallback/test status + one-time legacy migration (`app/storage/connections.py`).
- **Core wiring:** `AIConnectionService` (`app/core/ai_connections.py`); bootstrap creates DB/store/manager/service and migrates legacy Groq/custom settings (`app/core/bootstrap.py`); `Assistant` exposes AI service, handles fallback notification, closes provider on shutdown (`app/core/assistant.py`).
- **UI:** `EngineBridge` exposes connection CRUD/test/discovery/activate/fallback async methods + signals (`app/interface/bridge.py`, no forbidden engine strings). Settings ? AI redesigned (`app/interface/pages/settings_page.py`) with Online APIs / Local APIs sections, saved-connection cards (`app/interface/components/connection_card.py`), Add/Edit dialog (`app/interface/components/connection_dialog.py`), dynamic fields, model refresh/manual entry, Test Connection, Activate/Delete, optional Backup Fallback controls, and updated Privacy note (DPAPI).
- **Deps/tests:** `httpx==0.29.0` added to `requirements.txt`. New tests: `tests/unit/test_ai_provider_adapters.py`, `tests/unit/test_ai_connections.py`, `tests/unit/test_ui_ai_connections.py`.

### Important behavior notes
- Saved API keys are encrypted with Windows DPAPI (CurrentUser) and never shown after save; tests assert no plaintext key in DB.
- Legacy `.env` `GROQ_API_KEY` / old Groq/custom settings are migrated once into saved connections when appropriate; Groq is not hard-required as default.
- Backup fallback is opt-in and single-hop; it never silently replaces the active connection.
- Provider/model discovery and connection tests run in background via bridge worker and do not mutate the active runtime connection.
- `app/interface/main_window.py` and `app/interface/bridge.py` still contain none of the forbidden strings (`sounddevice`, `faster_whisper`, `groq`, `kokoro`, `sqlite3`).

## Latest update (2026-12-19)

- Fixed voice navigation: leaving Voice page no longer stops the session, so in-progress TTS continues across page switches (`app/interface/main_window.py`).
- Wake-word custom add/edit/delete experiment was reverted per user request; wake phrase behavior restored to built-in catalog only.
- **Continuous listening (verified by automated tests):** `voice.continuous_listen` defaults to `False` and persists in SQLite. Wake-word-triggered continuous multi-turn listening works without repeating the wake phrase; turning OFF returns to wake-wait after the current turn; mute/unmute, push-to-talk single-utterance behavior, barge-in capture, Stop Speaking, repeated toggles, and shutdown cleanup are covered by tests. Manual real-mic/room-noise/headphones checks remain recommended.
- **Conversation persistence/recovery:** chat history is persisted to SQLite (`HistoryStore`), UI messages keep DB IDs, and ChatPage restores the last conversation on startup when `privacy.save_conversations` is enabled.
- **Voice controls:** distinct Stop Speaking / Mute Microphone (Ctrl+M) / End Conversation controls are wired through bridge/assistant; End Conversation stops playback/capture/pending work and returns to wake/idle.
- **Prompt 7 fixes:** `build_system_prompt_with_priority` applies custom instructions + reply language priority correctly; Voice page/Settings input-language, barge-in, and provider/model/voice metadata are wired to real engine state/settings.
- **Tests/docs:** 320 passed (`.\venv\Scripts\python.exe -m pytest -q`, `$env:QT_QPA_PLATFORM='offscreen'`); `compileall` clean. No commit made — awaiting user approval.

## 2. Remaining Work

### Immediate (before commit)
- [ ] Review `git diff` for accidental noise/secrets; confirm no `.env`, DB, logs, or prototype folders are staged.
- [ ] Human smoke: real microphone wake-word/continuous-listening flow, room-noise false wakes, barge-in on headphones vs speakers, End Conversation / Stop Speaking / Mute behavior.
- [ ] Real GUI smoke for persistence: restart app and confirm last conversation restores (and that privacy toggle disables restore).
- [ ] Decide commit scope/message(s) for the uncommitted feature+docs work (no commit/push performed by this documentation pass).

### Known follow-ups
- [ ] Optional: add a lightweight "Clear current conversation" action that also resets the active persisted conversation context (if desired UX).
- [ ] Optional: add screenshots to `assets/screenshots/` and reference them from README.

## 3. Critical Gotchas

- **Forbidden strings:** `app/interface/main_window.py` and `app/interface/bridge.py` must not contain `sounddevice`, `faster_whisper`, `groq`, `kokoro`, `sqlite3` (even in comments).
- **PySide6-free core:** no PySide6 imports in `app/core`, `app/ai`, `app/voice`, `app/translation`, `app/storage`.
- **Qt signals:** connect `theme_changed` only to bound QObject methods; UI tests must `deleteLater()` and flush deferred deletes.
- **Run commands:** use `.\venv\Scripts\python.exe` and set `$env:PYTHONIOENCODING='utf-8'`; for Qt tests also `$env:QT_QPA_PLATFORM='offscreen'`.
- **Secrets:** `.env` exists locally (git-ignored, untracked) and must never be printed/logged/committed. Never recreate/copy secrets from prototype folders. Do not commit local DB/runtime data.
- **Project path has a space:** use PowerShell `-LiteralPath`/quoting or `workdir`.

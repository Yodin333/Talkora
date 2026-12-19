# Agent Handoff ? Personal AI

**Last Updated:** 2026-12-19  
**Git Branch:** `main` (uncommitted working tree: continuous listening + tests/docs awaiting review)
**Test Status:** 318 passed (`.\venv\Scripts\python.exe -m pytest -q`, `$env:QT_QPA_PLATFORM='offscreen'`)

---

## 1. Current State

Stage 7.5 **Part A (AI Provider & API Connection Management Redesign)** and **Part B (translation model catalog / broader translation support)** are committed and verified. **Stage 8 (optimization/instrumentation/stability)** is implemented and verified by 298 tests; human microphone/speaker checks remain documented recommendations. **Stage 9 (web-readiness/FastAPI contract docs) is complete** — `docs/FASTAPI_CONTRACT.md` defines API boundaries, event/stream contract, SQLite considerations, and confirms the web interface can reuse the PySide6‑free core without rewriting AI/voice logic.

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
- **Continuous listening (uncommitted, verified by automated tests):**
  - Preserved existing 7-file implementation (`assistant.py`, `bootstrap.py`, `settings.py`, `bridge.py`, `main_window.py`, `settings_page.py`, `voice_page.py`). Setting `voice.continuous_listen` defaults to `False` (bool, persisted in SQLite when saved from Settings).
  - **Bug fixed in `app/core/assistant.py` (`_run_direct_listen`):** turning `continuous_listen` OFF while continuous listening was active previously kept looping because the loop checked a stale local `continuous` snapshot and kept `deadline=None`. Now `_run_direct_listen` clears `continuous`/`detail`, restores the capture timeout when idle, and re-checks `self._continuous_listen` after each turn so disabling stops follow-up listening after the current turn completes.
  - **Behavior verified (fakes, no physical mic/speaker):** wake-word-triggered continuous multi-turn listening without repeating wake phrase; OFF returns to `awaiting_wake` (requiring wake phrase again); wake failure/load fallback intact; mute closes mic and blocks capture/follow-up (unmute resumes `awaiting_wake`); Push-to-talk always remains single-utterance with its timeout; barge-in captures interrupting utterance and resumes continuous listening; Stop Speaking cancels the active reply without ending the session; no parallel capture starts while a turn is processing; repeated ON/OFF toggles spawn no duplicate loops; shutdown cleans up worker/mic/wake/TTS.
  - **Added 20 tests total:** `tests/unit/test_assistant_continuous_listen.py` (17), `tests/unit/test_ui_smoke.py` (+1), `tests/integration/test_ui_engine_integration.py` (+2, including persistence/restart/no-duplicate regression test).
  - **Persistence & signal cleanup (2026-12-19 follow-up):** toggling Continuous listening from either `VoicePage` or `SettingsPage` now persists `voice.continuous_listen` exactly once (via `SettingsPage.set_continuous_listen(..., save=True)` from `MainWindow._on_voice_continuous_listen_changed`), syncs both pages silently without recursion, sends exactly one `EngineBridge.set_continuous_listen()` call, and restores on restart. Removed duplicate `settings.continuous_listen_changed -> _bridge.set_continuous_listen` connection and unused `MainWindow._on_settings_continuous_listen_changed`. Fixed `voice_page.py` chip separator from `" ? continuous"` to `" · continuous"`.
  - **Manual hardware checks still required:** real microphone wake-once multi-turn continuous listening, room noise/false triggers, headphones vs open speakers echo/barge-in, Stop Speaking, Mute/Unmute, and ON/OFF toggling mid-session.
  - **Tests:** `318 passed` in 55.77s (`compileall -q app tests` clean; previous baseline 317 passed). No commit made — awaiting user approval.

## 2. Remaining Work

### Immediate (before/with commit)
- [x] Review `git diff` for accidental noise; no `.env` or prototype folders touched.
- [x] Real GUI smoke (launch app, open Settings → AI, add/test/activate/delete a connection and Translation catalog flows; no page lag) — user confirmed 2026-12-18.
- [x] Real network smoke for provider connections and catalog refresh — user confirmed 2026-12-18.

### Stage 7.5 Part B (implemented, GUI/network/restart smoke passed 2026-12-18)
- [x] Translation model catalog: lazy online Argos package index fetch + local cache (`app/translation/catalog.py`); browse/install/remove additional language pairs with progress/cancel; pinned en?ja fallback kept when index unavailable.
- [x] Translation language selection expanded beyond en?ja for manual source/target and installed/catalog pairs; auto-detect remains honest (en/ja script detection only; unsupported/ambiguous scripts require manual choice).
- [x] Translation page lag fix: page activation no longer rebuilds catalog rows; rows build lazily via "Browse models"/refresh/debounced filter in 25-row pages, and unchanged model statuses/language lists skip redundant widget work (measured ~16-90 ms activation with a 100-package cached catalog vs. full rebuild before).
- [x] Real GUI smoke: Settings AI connections + Translation catalog refresh/browse/install/remove/translate flows; Translation page activation no longer lags.
- [x] Real network smoke for provider connections and catalog refresh (user confirmed working 2026-12-18).
- [x] Real restart smoke for provider connection persistence/settings (user confirmed working 2026-12-18).

### Stage 8 (implemented, verified 2026-12-18)
- [x] Activity page now uses real `TimingEvent` values (first audio, STT, first token, text complete, total, RAM and per-turn CPU), shows `—` before the first turn, and lists timestamped safe errors. `performance.show_timings` hides/shows the metric grid; status rows use a generic bridge snapshot with no credentials/endpoints.
- [x] CPU tuning: conservative OpenMP/MKL/BLAS thread defaults set before model imports, torch capped to 2 threads + 1 interop thread, explicit env values respected; Whisper `int8`/`beam_size=1` and bounded 160 ms fade retained.
- [x] Profiling helper `scripts/profile_activity.py` (offscreen, no keys/hardware) plus existing real smoke timings in `docs/TESTING.md`; full suite **298 passed** and compileall clean.
- [ ] Human mic/speaker/room-noise and failure-injection smoke (disconnect mic, offline reply, kill speech worker) still require the user at the laptop; see `docs/TESTING.md`.

### Later stages
- [ ] Stage 9: web-readiness/FastAPI contract docs.

## 3. Critical Gotchas

- **Forbidden strings:** `app/interface/main_window.py` and `app/interface/bridge.py` must not contain `sounddevice`, `faster_whisper`, `groq`, `kokoro`, `sqlite3` (even in comments).
- **PySide6-free core:** no PySide6 imports in `app/core`, `app/ai`, `app/voice`, `app/translation`, `app/storage`.
- **Qt signals:** connect `theme_changed` only to bound QObject methods; UI tests must `deleteLater()` and flush deferred deletes.
- **Run commands:** use `.\venv\Scripts\python.exe` and set `$env:PYTHONIOENCODING='utf-8'`; for Qt tests also `$env:QT_QPA_PLATFORM='offscreen'`.
- **Secrets:** `.env` was deleted locally at the user's request; do not recreate it. Never print/log/commit secrets. Do not commit local DB/runtime data.
- **Project path has a space:** use PowerShell `-LiteralPath`/quoting or `workdir`.

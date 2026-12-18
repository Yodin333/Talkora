# Agent Handoff ? Personal AI

**Last Updated:** 2026-12-18  
**Git Branch:** `main` (HEAD is the Stage 7.5 commit; Parts A+B committed, clean working tree)  
**Test Status:** 293 passed (`.\venv\Scripts\python.exe -m pytest -q`, `$env:QT_QPA_PLATFORM='offscreen'`)

---

## 1. Current State

Stage 7.5 **Part A (AI Provider & API Connection Management Redesign)** and **Part B (translation model catalog / broader translation support)** are committed, verified by automated tests and real GUI/network/restart smoke (2026-12-18).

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

### Later stages
- [ ] Stage 8: performance profiling, real Activity metrics, robustness/error hardening, full completion pass.
- [ ] Stage 9: web-readiness/FastAPI contract docs.

## 3. Critical Gotchas

- **Forbidden strings:** `app/interface/main_window.py` and `app/interface/bridge.py` must not contain `sounddevice`, `faster_whisper`, `groq`, `kokoro`, `sqlite3` (even in comments).
- **PySide6-free core:** no PySide6 imports in `app/core`, `app/ai`, `app/voice`, `app/translation`, `app/storage`.
- **Qt signals:** connect `theme_changed` only to bound QObject methods; UI tests must `deleteLater()` and flush deferred deletes.
- **Run commands:** use `.\venv\Scripts\python.exe` and set `$env:PYTHONIOENCODING='utf-8'`; for Qt tests also `$env:QT_QPA_PLATFORM='offscreen'`.
- **Secrets:** `.env` was deleted locally at the user's request; do not recreate it. Never print/log/commit secrets. Do not commit local DB/runtime data.
- **Project path has a space:** use PowerShell `-LiteralPath`/quoting or `workdir`.

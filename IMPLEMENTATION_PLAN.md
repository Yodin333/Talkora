# Implementation Plan — Personal AI

**Last Updated:** 2026-12-18  
**Current Test Baseline:** 272 passed (`.\venv\Scripts\python.exe -m pytest -q`)  
**Current Focus:** Stage 7.5 — AI Provider & API Connection Management Redesign (in progress).

> Detailed task breakdowns and verification logs also reside in `docs/TASKS.md`, `docs/DEVELOPMENT_STATUS.md`, and `docs/TESTING.md`.

---

## Stage Overview

| Stage | Scope | Status |
|---|---|---|
| **Stage 0** | Prototype inspection & planning | ✅ Done |
| **Stage 1** | Project initialization, venv, dependencies, Git | ✅ Done |
| **Stage 2** | PySide6 desktop UI shell, dark/light themes, pages | ✅ Done |
| **Stage 3** | Voice integration (Mic, Silero VAD, Whisper, Groq, Kokoro, barge-in, Text+voice) | ✅ Done (human mic/speaker check recommended) |
| **Stage 3.5** | Offline English ↔ Japanese translation (Argos Translate + shared TTS) | ✅ Done |
| **Stage 4** | Streaming pipeline (token deltas → SentenceBuffer → bounded Kokoro queue → ordered playback + timings) | ✅ Done |
| **Stage 5** | Local openWakeWord wake word + mic status + Push-to-Talk fallback | ✅ Done (human room-noise check recommended) |
| **Stage 6** | SQLite conversation history + personal memory + prompt injection | ✅ Done |
| **Stage 7** | Persistent validated `SettingsStore` + custom instructions + reply language + Kokoro voice list | ✅ Done (Settings persistence & multi-provider UI tests finishing in Stage 7.5) |
| **Stage 7.5** | **Part A:** AI Provider & API Connection Management redesign · **Part B:** Argos translation catalog expansion | ✅ **Done (Parts A+B, 293 tests; real GUI/network/restart smoke passed 2026-12-18)** |
| **Stage 8** | Optimization (speed/RAM/CPU profiling), error hardening, Activity metrics, full completion pass | ⏳ Pending |
| **Stage 9** | Future web readiness (PySide6-free service check, FastAPI API boundaries, shared SQLite docs) | ⏳ Pending |

---

## Active Work: Stage 7.5 Part A ? AI Provider & API Connection Management Redesign

### Completed (committed; verified)
- [x] Provider interface/capabilities (`app/ai/providers/base.py`): `ProviderModelNotFoundError`, `ProviderCapabilities`, `ModelInfo`, `ConnectionTestResult`, `capabilities()`, `list_models()`, `test_connection()`, `close()`.
- [x] HTTP/SSE utilities (`app/ai/providers/http_utils.py`): secret redaction, URL validation/normalization, SSE parser, HTTP/httpx error mapping.
- [x] Provider catalog (`app/ai/providers/catalog.py`): Online/Local `ProviderSpec` definitions.
- [x] Adapters: OpenAI-compatible `httpx` adapter (SSE streaming, `/models`, test/close), Ollama (`/api/tags`), Google Gemini native REST, Cohere v2, Cloudflare Workers AI.
- [x] Factory/runtime: `ConnectionConfig` + `create_provider_from_config` (`factory.py`), `ActiveConnectionManager` + `UnifiedAIService` (`service.py`) with hot-switch and optional single-hop backup fallback (disabled by default).
- [x] Secure storage: DPAPI protector (`app/storage/secrets.py`), SQLite schema v2 `ai_connections` + `AIConnectionStore` CRUD/active/fallback/test status + one-time legacy migration (`app/storage/database.py`, `app/storage/connections.py`).
- [x] Core/bootstrap/bridge wiring: `AIConnectionService` (`app/core/ai_connections.py`), bootstrap migration/wiring (`bootstrap.py`), assistant fallback notice + provider close (`assistant.py`), bridge async connection CRUD/test/discovery/activate/fallback + signals (`bridge.py`) with no forbidden engine strings; `httpx==0.29.0` pinned.
- [x] Settings AI UI redesign: Online/Local sections, saved connection cards, Add/Edit dialog with provider-specific fields + model refresh/manual entry + Test Connection + DPAPI-safe key handling, optional Backup Fallback controls, Privacy note update (`settings_page.py`, `connection_card.py`, `connection_dialog.py`).
- [x] Tests/docs: `tests/unit/test_ai_provider_adapters.py`, `tests/unit/test_ai_connections.py`, `tests/unit/test_ui_ai_connections.py`; compileall clean; full pytest **288 passed** (offscreen Qt).

### Remaining (Part A+B follow-up)
- [x] Real GUI smoke (Settings → AI add/edit/test/activate/delete/fallback; Translation catalog refresh/browse/install/remove/translate; page activation no longer lags) and a real-network provider/catalog smoke — user confirmed 2026-12-18.
- [x] Real restart smoke for AI connection + settings persistence — user confirmed 2026-12-18.
- [x] Stage 7.5 committed.

### Completed (Part B, committed; verified)
- [x] Lazy Argos package index + local cache (`app/translation/catalog.py`): `PackageCatalog` fetches the official index only on explicit refresh, caches it under `<data_dir>/translation/catalog/index.json`, discovers sizes best-effort via cached HTTP HEAD, and falls back to the cached list or pinned en↔ja entries when offline.
- [x] Broader offline direction support (`translator.py`, `translation_manager.py`): catalog-provided `ModelSpec`s install/remove/translate through the existing safe staged downloader while pinned en↔ja specs stay built in; `TranslationManager` exposes the cached catalog snapshot, refreshes on its worker, and validates against known/installed codes.
- [x] Catalog UI/wiring (`bridge.py`, `main_window.py`, `translation_page.py`, `bootstrap.py`): cached snapshot signal + refresh command, dynamic source/target language combos, and a "More models" catalog browser with filter, install/remove, progress/cancel.
- [x] Lag fix: catalog rows are built lazily on demand ("Browse models", refresh, debounced filter) in 25-row pages with "Show more"; page activation no longer rebuilds catalog widgets, and no-op status/language refreshes are skipped (~16–90 ms activation measured with a 100-package cached catalog vs. full rebuild before).
- [x] Tests: `tests/unit/test_translation_catalog.py`, `tests/unit/test_translation_manager_catalog.py`, `tests/unit/test_ui_translation.py` (+1 lazy catalog test); compileall clean; full pytest **293 passed**.

### Pending After Stage 7.5
- **Stage 8:** Performance profiling (TTFA, RAM, CPU), real Activity page metrics, error hardening, manual hardware test completion.
- **Stage 9:** Web-readiness verification and FastAPI contract docs.

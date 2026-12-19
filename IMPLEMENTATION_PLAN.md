# Implementation Plan — Personal AI

**Last Updated:** 2026-12-18  
**Current Test Baseline:** 298 passed (`.\venv\Scripts\python.exe -m pytest -q`, offscreen Qt)  
**Current Focus:** Stage 9 — web-readiness/FastAPI contract docs.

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
| **Stage 8** | Optimization (speed/RAM/CPU profiling), error hardening, Activity metrics, full completion pass | ✅ **Done (automated + profiling; human mic/speaker smoke documented as recommended)** |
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
- [x] Stage 8 complete.

### Completed (Part B, committed; verified)
- [x] Lazy Argos package index + local cache (`app/translation/catalog.py`): `PackageCatalog` fetches the official index only on explicit refresh, caches it under `<data_dir>/translation/catalog/index.json`, discovers sizes best-effort via cached HTTP HEAD, and falls back to the cached list or pinned en↔ja entries when offline.
- [x] Broader offline direction support (`translator.py`, `translation_manager.py`): catalog-provided `ModelSpec`s install/remove/translate through the existing safe staged downloader while pinned en↔ja specs stay built in; `TranslationManager` exposes the cached catalog snapshot, refreshes on its worker, and validates against known/installed codes.
- [x] Catalog UI/wiring (`bridge.py`, `main_window.py`, `translation_page.py`, `bootstrap.py`): cached snapshot signal + refresh command, dynamic source/target language combos, and a "More models" catalog browser with filter, install/remove, progress/cancel.
- [x] Lag fix: catalog rows are built lazily on demand ("Browse models", refresh, debounced filter) in 25-row pages with "Show more"; page activation no longer rebuilds catalog widgets, and no-op status/language refreshes are skipped (~16–90 ms activation measured with a 100-package cached catalog vs. full rebuild before).
- [x] Tests: `tests/unit/test_translation_catalog.py`, `tests/unit/test_translation_manager_catalog.py`, `tests/unit/test_ui_translation.py` (+1 lazy catalog test); compileall clean; full pytest **293 passed**.

### Completed: Stage 8 — optimization, instrumentation, stability (2026-12-18)
- [x] Real Activity metrics: `TimingEvent` now carries per-turn `cpu_percent`; `ActivityPage` shows first-audio/STT/first-token/text-complete/total/RAM/CPU from real events, `—` before the first turn, and no placeholder values.
- [x] Settings → Performance → "Show response timings" now hides/shows the Activity metric grid; service status rows come from a safe generic bridge snapshot (no credentials/endpoints).
- [x] Recent errors card records timestamped safe `ErrorOccurred` messages (bounded list) instead of static text.
- [x] CPU tuning: conservative OpenMP/MKL/BLAS env defaults before torch/Whisper import, `torch.set_num_threads(2)`/`set_num_interop_threads(1)` in bootstrap, explicit env override respected; existing Whisper `int8`/`beam_size=1` and bounded 160 ms page fade retained.
- [x] Robustness retained/verified: mic/device failures, API/provider failures, TTS/playback errors, cancellation and idempotent shutdown already covered by unit/integration tests; Activity error log makes these visible in-app.
- [x] Profiling helper `scripts/profile_activity.py` + measurements in `docs/TESTING.md` (UI update cost, RAM, CPU); full suite **298 passed**, compileall clean. Human hardware/network checks remain documented recommendations, not automation claims.

### Completed: Stage 9 — Web-readiness/FastAPI contract docs (2026-12-19)
- [x] Verified `app.core`/services import cleanly with PySide6 absent (all core modules PySide6‑free; verified by import test and 298 passing tests).
- [x] Defined FastAPI API boundaries and event/stream contract in `docs/FASTAPI_CONTRACT.md` (detailed endpoint mapping, event payloads, and service exposure).
- [x] Documented shared SQLite considerations for web + desktop (WAL mode, single‑file schema, thread‑safe connection pool, schema version table, backup strategy — documented in `docs/FASTAPI_CONTRACT.md` §3).
- [x] Confirmed web interface can be added without rewriting AI/voice core (core modules have no PySide6 imports; only `EngineBridge` is UI‑specific; FastAPI adapter can reuse core services — documented in `docs/FASTAPI_CONTRACT.md` §4).
- [x] Updated `IMPLEMENTATION_PLAN.md` to mark Stage 9 complete.
- [x] Updated `TASKS.md` to reflect Stage 9 completion.
- [x] Updated `AGENT_HANDOFF.md` and `AGENTS.md` to reflect Stage 9 status.
- [x] Updated `CHANGELOG.md` to include Stage 9 entry.

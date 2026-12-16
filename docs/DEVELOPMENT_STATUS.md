# Development Status

**Last updated:** 2026-12-17
**Current stage:** Stage 0 + Stage 1 + Stage 2 **complete** → next: **Stage 3 (Existing voice integration)**

## Summary

The project at `C:\Users\user\Desktop\AI assistent` now has a working,
polished **PySide6 desktop UI preview** (Stage 2) on top of the verified Stage 1
environment. Every page is navigable and interactive using **in-memory mock
data**: Chat (with a simulated typed-out demo reply), Voice mode (animated
waveform + all 10 state previews), Chat history (search/rename/delete/open),
Memory (add/edit/delete + enable toggle), Activity (sample timings/model
status), and Settings (General, AI, Voice, Performance, Privacy).

**No AI, speech, audio or database code is connected yet.** Real voice
integration starts in Stage 3; persistence (SQLite) in Stage 6; persistent
settings in Stage 7. Everything mock/demo is labelled in the UI ("UI preview ·
mock data", "Demo data", "Settings preview").

## What exists

| Area | State |
|---|---|
| Git repository (`main`) | Stage 1 commit `e956ce8`; Stage 2 commit added on top |
| `venv/` | Python 3.11.9, 124 packages installed, ~2.25 GB |
| `main.py` | Launches the desktop UI via `app.interface.main_window.run()` |
| `app/core/config.py` | `AppPaths`, `default_data_dir`, `get_paths`, `load_env` (Stage 1) |
| `app/interface/themes/` | `tokens.py` (dark + light `Palette`), `styles.py` (QSS builder), `manager.py` (`ThemeManager`) |
| `app/interface/icons.py` | Line SVG icons recolored per theme via `QSvgRenderer` (2x, cached) |
| `app/interface/mock_data.py` | `MockStore` + 5 conversations (Japanese/English/Nepali), 4 memories |
| `app/interface/components/` | `Sidebar`, `TopBar`, `BrandMark`, `NavItem`, `StatusPill`, `ToggleSwitch`, `Waveform`, `EmptyState`, `MessageBubble`, `ChatComposer`, `ConfirmDialog`, `TextInputDialog` |
| `app/interface/pages/` | `ChatPage`, `VoicePage`, `HistoryPage`, `MemoryPage`, `ActivityPage`, `SettingsPage` |
| `app/interface/main_window.py` | Window shell, navigation, shortcuts, theme sync, page fade, `run()` + `configure_application()` |
| `app/interface/style_utils.py` | `repolish`, `clear_layout`, `set_chip` helpers |
| `assets/icons/` | 27 line SVG icons (`currentColor` stroke; static `chevron-down.svg`, `check-white.svg`) |
| `assets/sounds/` | Still empty (`.gitkeep`) |
| `tests/unit/` | `test_config.py` (7) + `test_ui_smoke.py` (18) = **25 passing** |
| Other `app/*` packages | `app/ai`, `app/voice`, `app/storage`, `app/core` (except config) still docstring-only |
| Original prototypes | Untouched (read-only references) |
| `.env` | Still intentionally **not** created in the project; live Groq needs it from Stage 3 |

## Stage 2 — what works (UI preview)

- **Themes:** dark (default) + light. Switch from the top-bar icon or
  Settings → General → Appearance. Tokens follow `docs/DESIGN_SYSTEM.md`; QSS is
  built from `Palette` via `string.Template`.
- **Shell:** 244 px sidebar (brand, New conversation, Chat, Voice mode, Chat
  history, Memory, Activity, Settings, demo-data footer card), 72 px top bar
  (page title/subtitle, "UI preview · mock data" pill, theme button), stacked
  pages, default 1180×760 (clamped to screen), minimum 960×640.
- **Chat:** loads the first mock conversation; empty state for a new
  conversation; Enter sends / Shift+Enter newline; sending creates a new mock
  conversation (or appends to the current one) and plays a **simulated**
  char-by-char demo reply (Japanese, English, Nepali, Japanese). Stop keeps the
  partial text and offers Retry; Copy copies to the clipboard and briefly shows
  a check; Retry only appears on the latest assistant bubble. Mic button and
  "Voice mode" switch to the Voice page.
- **Voice mode:** state pill, lightweight waveform (44–52 rounded bars, ~30 fps
  timer **only** while visible and in an animated state), title/description,
  current language/voice captions, Mute microphone (Ctrl+M or button), Stop
  speaking (enabled only for Generating speech / Speaking → Interrupted → Idle
  after 1.6 s), Switch to chat, and a "Preview assistant states" grid covering
  all 10 states: Idle, Listening, Speech detected, Transcribing, Thinking,
  Generating speech, Speaking, Interrupted, Error, Offline.
- **Chat history:** search across titles + message text, message counts,
  relative timestamps ("Today, 05:01", "Yesterday, …", "Dec 13, …"), Open
  (loads the conversation in Chat), Rename and Delete (styled dialogs). Empty
  and "no results" states included.
- **Memory:** master toggle shared live with Settings → Privacy; when off, a
  warning banner appears and cards/actions dim and lock. Add / edit (multiline
  dialog) / delete (confirm dialog) operate on the mock store.
- **Activity:** 6 sample metric cards (1.65 s first spoken response, 0.86 s STT,
  0.31 s AI first token, 0.48 s Kokoro first audio, 2.42 s total, 612 MB RAM),
  model/service status rows (Silero VAD and Faster-Whisper base "Ready" from
  Stage 1 verification; Kokoro worker "Assigned to Stage 3"; Groq "Needs API key
  + Stage 3"), Recent errors ("All clear"). All clearly marked demo data.
- **Settings:** preview banner; sub-navigation with General / AI / Voice /
  Performance / Privacy. **Live:** Appearance theme combo, Personal memory
  toggle, "Delete all history" (confirm dialog → clears mock conversations and
  resets Chat/History empty states). **Placeholders until Stages 3/5/7/8:**
  startup behaviour, app language, notifications, AI provider/model/style/max
  tokens, audio devices, input/output language, voice, speed, VAD sensitivity,
  silence timeout, wake word + phrase (disabled), mute, Whisper model, CPU/RAM
  readings, timings toggle, debug logging, save conversations, auto-delete.
- **Shortcuts & focus:** Ctrl+N (new conversation), Ctrl+1…6 (pages), Ctrl+M
  (mute microphone in Voice mode), Enter/Shift+Enter in the composer. Visible
  accent focus borders on buttons, inputs, combos and the composer.

## Verification (Stage 2, 2026-12-17)

- `.\venv\Scripts\python.exe -m pytest -q` → **25 passed** (~16–19 s), all
  headless via `QT_QPA_PLATFORM=offscreen` (set inside the test module).
- `compileall` clean for `app`, `tests`, `main.py`.
- `main.py` launched headless (offscreen) and stayed alive (window/event loop
  running), then was stopped.
- **Real Windows-platform visual review:** an offscreen-only check renders
  missing-glyph boxes because the offscreen plugin has no system font database
  on this machine. Screenshots were therefore captured with the real `windows`
  platform plugin (window shown, grabbed, closed) for every page in dark and
  light themes, plus both dialogs, empty chat, and a streaming chat state.
  Japanese (日本語), Nepali (नेपाली) and Latin text all render correctly; layout
  issues found in the first pass (clipped wrapped labels, narrow bubbles,
  truncated combos, indented rows, low-contrast danger button) were fixed and
  re-checked.
- Measured in a fresh process: window construction ~0.3 s; full theme switch
  ~0.7 s (whole-app QSS re-polish + icon refresh, one-off). Idle UI runs no
  animation timers (verified by test); waveform timer stops when its page is
  hidden or the state is static.

## Known issues / limitations

- **Preview only:** all history/memory data and replies are in-memory mocks and
  reset on exit; nothing is saved yet (Stage 6/7).
- **Settings placeholders:** most settings controls do not change behaviour yet
  and say so in the preview banner/captions.
- **Theme switch cost:** ~0.7 s while the stylesheet is re-applied to the whole
  window. Acceptable for an occasional action; can be optimized later if needed.
- **Offscreen tests & fonts:** Qt's `offscreen` plugin has no system fonts here,
  so automated tests must not assert pixels; visual checks need the `windows`
  platform. Tests only assert state/geometry-independent behaviour.
- **Console encoding:** printing Japanese to a default cp1252 PowerShell console
  raises `UnicodeEncodeError`. Set `$env:PYTHONIOENCODING='utf-8'` for CLI checks.
- **pip GitHub redirect:** `en_core_web_sm` is already installed in `venv/`; see
  `DEPENDENCY_MIGRATION.md` if recreating the environment.
- **Torch CPU threads:** quick check showed 1 thread in a fresh process; revisit
  in Stage 4/8 tuning.
- **No echo cancellation claimed.** Barge-in must be tested on real speakers and
  headphones in Stage 3.
- `venv/` is ~2.25 GB; disk is tight-ish. Folder name contains a space — always
  quote paths.

## What is NOT started

Stage 3 voice integration (mic/VAD/STT/Groq/Kokoro/AudioManager/orchestrator),
Stage 4 streaming pipeline, Stage 5 wake word, Stage 6 SQLite memory/history,
Stage 7 persistent settings, Stage 8 optimization/stability hardening, Stage 9
web-readiness/API boundary docs.

# Handoff — Personal AI

**Date:** 2026-12-17
**Session covered:** Stage 2 — Desktop UI preview (built on completed Stage 0 + Stage 1)
**Repository:** `C:\Users\user\Desktop\AI assistent` (Git, branch `main`)

## TL;DR for the next agent

**Stage 0, 1 and 2 are complete.** The desktop app now launches (`main.py` →
`app.interface.main_window.run()`), with all pages, components, themes, icons,
dialogs and shortcuts working against an **in-memory mock store** and a
**simulated streaming demo reply**. Tests: 26 passing.

**Next task: Stage 3 — Existing voice integration** (see `docs/TASKS.md` and
`docs/ARCHITECTURE.md`). Stage 3 is the first stage that touches real audio,
Whisper, Groq and Kokoro. Start by reading `AGENTS.md`, this file,
`DEVELOPMENT_STATUS.md`, `TASKS.md`, `DECISIONS.md`, then `ARCHITECTURE.md`.
Do not start Stage 3 until the user has reviewed the Stage 2 UI preview.

## What was built in Stage 2

All UI code lives under `app/interface/` (no AI/audio/DB imports there):

- **`themes/`** — `tokens.py` (`Palette` frozen dataclass, `DARK`/`LIGHT`
  palettes, layout constants), `styles.py` (`build_stylesheet(palette)` using
  `string.Template`; variants picked via Qt dynamic properties: button
  `variant`, label `chip`, frame `card`/`inset`, pill `tone`), `manager.py`
  (`ThemeManager(QObject)` with `theme_changed = Signal(str)`, `apply(app)`,
  `set_mode(mode, app)`, `toggle()`).
- **`icons.py`** — line SVGs from `assets/icons/*.svg` use `stroke="currentColor"`;
  `render_icon` substitutes the palette color, renders at 2x with
  `QSvgRenderer`, caches pixmaps. `apply_button_icon(btn, name, role, theme)`
  stores `_icon_name`/`_icon_role`/`_icon_px` properties so
  `refresh_button_icons(root, theme)` can recolor everything on theme change.
  Static gray `chevron-down.svg` and white `check-white.svg` are referenced
  directly from QSS (`url("...")`, quoted because the path has a space).
- **`mock_data.py`** — dataclasses `MockMessage`, `MockConversation`,
  `MockMemory`; `MockStore(QObject)` (signals `conversations_changed`,
  `memories_changed`, `memory_enabled_changed`) with CRUD + sample data: 5
  conversations (Japanese self-introduction, English egg/rice dinner, Nepali
  daily sentences, study plan, つ/す pronunciation), 4 memories,
  `memory_enabled=True`. Stage 6 can replace it with a SQLite-backed store with
  a similar API.
- **`components/`** — `Sidebar` (244 px, `NavItem`s, footer demo card),
  `TopBar` (title/subtitle, preview `StatusPill`, theme button), `NavItem`
  (checkable QPushButton, variants `nav`/`subnav`, optional icon),
  `BrandMark` (painted gradient rounded square + sparkle, also `brand_icon` for
  the window icon), `StatusPill`, `ToggleSwitch` (painted, 46×26, short knob
  animation), `Waveform` (+ `VOICE_STATES`/`STATE_ORDER` metadata for all 10
  states), `EmptyState`, `MessageBubble` (avatar, timestamp, copy→check,
  retry on latest assistant message), `ChatComposer` (Enter send /
  Shift+Enter newline, mic & Voice mode buttons, Send/Stop swap, focus border),
  `ConfirmDialog`, `TextInputDialog`.
- **`pages/`** — `ChatPage`, `VoicePage`, `HistoryPage`, `MemoryPage`,
  `ActivityPage`, `SettingsPage` (feature list and what is live vs placeholder
  is documented in `DEVELOPMENT_STATUS.md` and in the page banners itself).
- **`main_window.py`** — `MainWindow(theme, store=None)`; pages keyed
  `chat`, `voice`, `history`, `memory`, `activity`, `settings`; wiring between
  sidebar/top bar/pages; Ctrl+N, Ctrl+1…6 shortcuts (Ctrl+M lives on
  `VoicePage`); 160 ms fade on page change (skipped when window hidden);
  `configure_application(app)` (Fusion style, font family fallback list) and
  `run()`.
- **`style_utils.py`** — `repolish`, `clear_layout`, `set_chip`.

## Verified in Stage 2

- `.\venv\Scripts\python.exe -m pytest -q` → **26 passed** (7 config + 19 UI
  smoke in `tests/unit/test_ui_smoke.py`), ~16–19 s. Details in `TESTING.md`.
- `compileall` clean; `main.py` launched headless and stayed alive.
- Real Windows-platform screenshots reviewed for every page in dark + light,
  both dialogs, empty/busy chat, Memory on/off. Japanese and Nepali render.
  Issues found (clipped wrapped labels, narrow chat bubbles, truncated combos,
  indented toggle rows, dialog danger styling, dangling theme lambdas) were
  fixed and re-verified.
- Not verified: user's own click-through/feel (resize, keyboard focus travel),
  high-DPI scaling beyond 100%, and everything audio/AI (Stages 3+).

## Important paths & commands

```powershell
cd "C:\Users\user\Desktop\AI assistent"

# Launch the desktop UI preview
.\venv\Scripts\python.exe main.py

# Tests (headless; the UI test module sets QT_QPA_PLATFORM=offscreen itself)
.\venv\Scripts\python.exe -m pytest

# Activate interactively
.\venv\Scripts\Activate.ps1

# Git
git status
git log --oneline -5
```

- Original prototypes (read-only, never modify):
  `C:\Users\user\Desktop\japanese-voice-ai`, `C:\Users\user\Desktop\kokoro-tts`
- User's Groq key exists only in `japanese-voice-ai\.env`; the new project still
  has **only `.env.example`**. Do not copy the key or print it. For live Groq in
  Stage 3, ask the user to create the project `.env` (or explicitly confirm
  copying).
- HF caches exist at `%USERPROFILE%\.cache\huggingface\hub`
  (`models--Systran--faster-whisper-base`, `models--hexgrad--Kokoro-82M`).

## Stage 2 gotchas (learned the hard way)

- **Never connect `theme_changed` with a lambda that captures a widget.** The
  lambda stays connected after the widget's C++ object is deleted (e.g., old
  chat bubbles after "New conversation") and raises `RuntimeError` on the next
  theme switch. Always use a bound method on the QObject widget — Qt then
  auto-disconnects. All current connections follow this rule; keep it that way.
- **Page-fade animation (`MainWindow._fade_in_stack`):** the
  `QVariantAnimation` deletes itself in `on_finished`; `_fade_anim` must be
  cleared there and a still-running fade released before starting a new one
  (otherwise the next page switch touched a deleted C++ object — caught during
  the first live click-through, fixed, regression test added). Because tests
  mostly call `show_page(..., animate=False)`, exercise animated switches in
  tests when touching this code.
- **Word-wrapped `QLabel` clipping:** adding a wrapped label to a layout with an
  alignment flag (or stretching it with only a `maximumWidth`) can allocate
  height for fewer lines than rendered. Current fix: give the label a sensible
  `setFixedWidth(...)` and place it in a stretch row without alignment flags
  (`EmptyState`, Voice description). Keep wrapped dialogs/rows without
  alignment flags.
- **Chat bubble widths** use a visual-length heuristic (`unicodedata.east_asian_width`
  counts wide chars as 2 columns) to set a minimum label width; short messages
  stay compact, long ones get 300 px or 440 px. Bubble max width is 580 px.
- **Offscreen platform has no system fonts on this machine** — screenshots
  render tofu boxes and cannot be used to judge text/layout. Automated tests are
  still fine offscreen (they assert state, not pixels). For visual review, run a
  temporary script with the default `windows` platform (`win.show()`,
  `QTimer`-driven `win.grab().save(...)`), then delete the script/screenshots.
- **Test teardown:** call `QCoreApplication.sendPostedEvents(None,
  QEvent.Type.DeferredDelete)` after `deleteLater()` or leaked windows pile up
  and make the next test's `theme.apply(app)` take several seconds.
- **Settings combos:** use `_combo(...)` which is content-sized between 220–340
  px; long CJK labels need that width. `QComboBox` arrow comes from static
  `chevron-down.svg` via QSS.
- **Theme switch cost** is ~0.7 s for a full QSS re-polish + icon refresh;
  measured, acceptable for now. If it becomes a problem, consider repolishing
  per-widget instead of resetting the app stylesheet.
- **`ConfirmDialog` constructor default is `destructive=True`** (same as
  `ask()`), giving `variant="danger"` (uses `on_danger` text/icon token: dark
  text on the light-red dark-theme button, white in light theme).
- Folder name contains a space — quote paths in PowerShell; `QSS url(...)` for
  static icons must be quoted.
- Console encoding: use `$env:PYTHONIOENCODING='utf-8'` when printing Japanese
  from PowerShell.

## Suggested first steps for Stage 3 (Existing voice integration)

1. Re-read `docs/ARCHITECTURE.md` and the prototype `Desktop\japanese-voice-ai\ai_test.py`
   + `Desktop\kokoro-tts\tts_worker.py` (read-only) for the tested constants and
   flow.
2. Build PySide6-free core pieces first, with tests that need no hardware:
   - `app/core/events.py` (plain-Python event/state types) and
     `app/core/assistant.py` (orchestrator state machine mirroring
     `VOICE_STATES` keys: idle, listening, speech_detected, transcribing,
     thinking, generating_speech, speaking, interrupted, error, offline).
   - `app/voice/` — `microphone.py` (16 kHz mono float32, 512-frame blocks,
     bounded queue), `vad.py` (Silero, threshold 0.5, 0.7 s silence, 8-chunk
     pre-roll, min speech 0.4 s, reset-safe), `stt.py` (Faster-Whisper `base`,
     CPU int8 singleton), `tts_worker.py` (port persistent subprocess; stdout
     reserved for JSON protocol, library prints → stderr; run with project
     `venv`), `audio_manager.py` (single owner of playback, stop/flush, device
     errors, barge-in detection during playback).
   - `app/ai/` — `provider.py` interface + `groq_provider.py`
     (`openai/gpt-oss-20b`, key from `GROQ_API_KEY` via `.env`, mapped errors,
     non-streaming first or streaming-ready interface).
3. Add a Qt adapter (e.g., `app/interface/bridge.py`) that translates core
   events/state changes into signals (queued across threads). Keep UI widgets
   dumb: they call commands and render state. Hook `VoicePage` to real state
   (disable/remove the state-preview grid or keep it behind a preview flag), and
   enable mic/voice buttons in Chat.
4. Keep `.env` out of git; ask the user to put their `GROQ_API_KEY` in the
   project `.env` for live Groq testing. Unit tests must use fakes (no key,
   no mic, no network).
5. Record manual hardware tests (speakers vs headphones barge-in, mic
   sensitivity, echo/noise observations) in `docs/TESTING.md`; update
   `TASKS.md` (Stage 3), `DEVELOPMENT_STATUS.md`, `DECISIONS.md` if anything
   changes, `CHANGELOG.md`, this file; commit and report.

## Open questions / notes for the user

- Review the Stage 2 UI preview before Stage 3: window feel, colors, page
  layouts, anything to adjust. Non-theme/memory Settings controls are visual
  placeholders by design until Stages 3/5/7/8.
- Start of Stage 3 needs the project `.env` with `GROQ_API_KEY` for live AI.
- Stage 5 wake-word engine is still provisional (D-006: openWakeWord vs
  Porcupine vs Vosk); decide after measurements.

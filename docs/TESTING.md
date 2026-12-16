# Testing Guide

## Running tests

```powershell
cd "C:\Users\user\Desktop\AI assistent"
.\venv\Scripts\python.exe -m pytest
```

Unit tests must run without a real API key, microphone, speaker or network.

## Strategy by layer

| Layer | How it is tested | Needs real hardware/network? |
|---|---|---|
| Config / paths / `.env` loading | Unit tests with `tmp_path` + `monkeypatch` (`tests/unit/test_config.py`) | No |
| Prompt building, sentence splitting, cancellation tokens | Pure unit tests (Stage 4) | No |
| AI provider | Unit tests with mocked Groq stream/errors (Stage 3–4) | No; separate live smoke test manual |
| Storage (history, memory) | Unit tests against temp SQLite DB (Stage 6) | No |
| VAD / STT | Unit tests with synthetic audio or saved WAV + mocked model; integration test on a real sample file (Stage 3) | Sample file only |
| TTS worker | Protocol unit tests with mock worker; integration generates short Japanese sentence (Stage 3–4) | Local model cache |
| Streaming + interruption | Deterministic tests with fake provider/worker timings; manual barge-in test on speakers & headphones (Stage 4) | Manual part yes |
| Wake word | False-activation clips + CPU measurement script (Stage 5) | Manual part yes |
| UI | Headless Qt smoke tests (`QT_QPA_PLATFORM=offscreen`) + real `windows`-platform screenshot review (Stage 2+) | No |

## Stage 1 verification record (2026-12-17)

Manual smoke checks executed in the new `venv/` (scripts were temporary and are
not part of the repo). All passed:

1. **Imports** — PySide6 6.12.1, torch 2.15.0+cpu, numpy 2.4.6, soundfile 0.14.0,
   sounddevice 0.5.6, faster_whisper 1.2.1, silero_vad 6.3, groq 1.7.0,
   kokoro 0.9.4, misaki 0.9.4, spacy 3.8.18, transformers 5.25.0, dotenv, pytest 9.2.0.
2. **PySide6** — `QApplication` + `QMainWindow` created with `QT_QPA_PLATFORM=offscreen`;
   platform name `offscreen`, Qt 6.12.1.
3. **Silero VAD** — `load_silero_vad()` in ~0.2–0.5 s; forward on 512 zeros gave
   P(speech)=0.0108.
4. **Faster-Whisper** — `WhisperModel("base", device="cpu", compute_type="int8")`
   loaded ~1.3–2.0 s; transcribed `C:\Users\user\Desktop\kokoro-tts\audio\japanese_full.wav`
   in ~1.9–2.0 s, detected `ja` (0.99), recognized
   「こんにちは今日は元気ですか 今日は何をしていますか一緒に日本語を勉強しましょう」.
   (Required `$env:PYTHONIOENCODING='utf-8'` only to print Japanese in console.)
5. **Kokoro TTS** — `KPipeline(lang_code="j")` loaded ~11 s; synthesized
   「こんにちは。今日はいい天気ですね。」 with `jf_alpha`, speed 1.0:
   1 chunk, 3.08 s of 24 kHz float32 audio in 2.78 s, peak 0.387.
6. **Audio devices** — `sounddevice.query_devices()`: 32 devices; defaults
   `[1, 5]` (input, output). Actual streaming/playback not exercised.
7. **Unit tests** — `pytest`: 7 passed in `tests/unit/test_config.py`.
8. **Git** — repo initialized, `.gitignore` excludes `.env`, `venv/`, runtime data.

Not verified (by design, Stage 3+): live Groq API calls, real microphone capture,
speaker playback, barge-in echo behaviour, real window rendering on the desktop.

## Stage 2 verification record (2026-12-17)

### Automated — `tests/unit/test_ui_smoke.py` (19 tests)

Run with `.\venv\Scripts\python.exe -m pytest -q` (the module sets
`QT_QPA_PLATFORM=offscreen` before importing PySide6; no pytest-qt needed).
**Result: 26 passed total** (7 config + 19 UI smoke, ~16–19 s).

Covered:

- Window shell, min/default sizing, sidebar navigation across all 6 pages,
  top-bar title/subtitle sync, shortcut registration (Ctrl+N, Ctrl+1…6).
- Dark → light → dark theme switching from top bar and Settings combo, QSS
  palette change, every page surviving a theme toggle, and a regression test
  that deleting chat bubbles leaves no live theme signal slots.
- Chat: initial mock conversation roles, Japanese/Nepali/English mock text,
  retry only on latest assistant bubble, new conversation empty state, send →
  simulated streaming reply → completion, clipboard copy, retry, stop keeps
  partial text, voice-mode button/page switch.
- Voice: all 10 state buttons/pills/titles/descriptions, Stop speaking enabled
  only for Generating speech/Speaking, interrupt → idle fallback, waveform timer
  runs only when visible + animated and stops when page hidden, mute button +
  Ctrl+M shortcut.
- History: search filtering, no-results empty state, rename and delete via
  patched dialogs, open conversation loads it in Chat.
- Memory: toggle off/on syncing between Memory and Settings, banner + locked
  actions, add/edit/delete via patched dialogs.
- Activity: 6 metric cards + 2 status cards present.
- Settings: section switching, Delete-all-history decline/accept clears the
  store and resets Chat/History empty states.
- Idle timer check (no typing/delay/waveform timers while idle) and a source
  check that `main_window.py` does not reference audio/AI/DB libraries.

Worth knowing: tests flush deferred deletes (`sendPostedEvents(None,
DeferredDelete)`) in teardown so old windows don't slow later tests.

### Visual review — real `windows` platform plugin

Qt's `offscreen` plugin has **no system font database** on this machine, so
every string renders as missing-glyph boxes there. Layout/visual checks were
done by showing the real window, grabbing screenshots (dark + light) to a
temporary folder (deleted afterwards), inspecting them, and re-checking after
fixes. Reviewed: Chat (mock conversation, empty, streaming busy, stopped/retry),
Voice mode (Idle, Listening, Speaking), History, Memory (on + off), Activity,
Settings (General, AI, Voice, Performance, Privacy), Confirm/Text dialogs, and
light-theme variants of Chat, Voice, History, Memory, Activity, Settings.

Issues found and fixed during review (all re-checked):

1. Wrapped `QLabel`s added with alignment flags clipped their last line →
   fixed-width labels inside stretch rows (Voice description, `EmptyState`).
2. Settings rows with narrow controls (toggles) were oddly indented because of
   a `maximumWidth` on the description → removed.
3. Chat bubbles wrapped into tall narrow columns → visual-length-based minimum
   widths (CJK counts as 2 columns).
4. Settings Voice combos truncated long device/language labels → shorter device
   labels + content-sized combos (max 340 px).
5. `ConfirmDialog` constructor default differed from `ask()` so the confirm
   button wasn't red → default `destructive=True`; added `on_danger` token for
   readable contrast on the red button in dark theme.
6. Deleted `MessageBubble`s kept lambda slots on `ThemeManager` and raised
   `RuntimeError` after a later theme switch → all theme connections now use
   bound methods of QObject widgets (auto-disconnected by Qt).
7. **Found during the first live click-through:** the second animated page
   switch raised `RuntimeError` (`QVariantAnimation already deleted`) because
   the page-fade animation deletes itself on finish while `MainWindow` kept the
   reference (`_fade_anim`), so `_fade_anim.stop()` touched a dead object. The
   error was invisible in the window (it merely skipped the fade) and only
   surfaced in the console log. Fixed: the reference is cleared when the fade
   finishes and any running fade is stopped/released before a new one starts;
   page-switch signal lambdas replaced with bound methods. Regression test
   `test_repeated_animated_page_switches` covers repeated and rapid switches.

Other checks: `compileall` clean; `main.py` launched headless and stayed alive
for 4 s (event loop running) before being stopped. Fresh-process timing: window
construction ≈ 0.3 s, theme switch ≈ 0.7 s.

## Manual test checklist (to fill in each later stage)

- [~] Stage 2: launch app, navigate all pages, switch theme, resize window, copy message, Japanese/Nepali text rendering — automated tests + real-platform screenshot review passed (2026-12-17); a short human click-through by the user is still recommended (e.g., window resize and focus/keyboard feel)
- [ ] Stage 3: real mic → transcript; text chat → voice reply; interrupt while speaking (speakers, then headphones)
- [ ] Stage 4: first-sentence audio starts before full reply; no overlapping audio; cancel at every stage; stale audio never plays
- [ ] Stage 5: wake word activates from idle; disabled → mic inactive; false activation count; CPU usage
- [ ] Stage 6: restart app → history restored; search/rename/delete; memories edit/delete; memory toggle off persists
- [ ] Stage 7: change settings → restart → values persist; invalid values rejected with feedback
- [ ] Stage 8: disconnect mic during listen; turn off network during reply; kill Kokoro worker; clean shutdown without orphan processes

## Notes

- Do not put real API keys in tests. Use `monkeypatch.setenv` with fake values.
- Timings above were captured on this laptop with existing model caches
  (`~/.cache/huggingface/hub/models--Systran--faster-whisper-base`,
  `models--hexgrad--Kokoro-82M`); first run without caches is slower.
- Record new measurements in `DEVELOPMENT_STATUS.md` and here.

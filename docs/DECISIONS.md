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
**Date:** 2026-12-17 · **Status:** Proposed (final choice in Stage 5 after measurements)

| Option | Pros | Cons |
|---|---|---|
| **openWakeWord** (ONNX, Apache-2.0) | Very light CPU, pure local, pip-installable, no account; multiple built-in phrases; custom phrases possible via training | Custom phrase needs training/data; built-in phrase set limited; Nepali/Japanese phrases not practical |
| **Porcupine** (Picovoice) | Accurate, easy custom phrases, low CPU | Free tier requires access key; custom phrase licensing limits; not fully open source |
| **Vosk small model + grammar** | Any configurable phrase incl. Japanese/Nepali, offline | Higher RAM/CPU than openWakeWord; grammar setup more complex |

Provisional plan: openWakeWord with a built-in English wake phrase selectable in
settings, local-only, disabled by default if CPU/false-activation is poor; fall
back to push-to-talk. Keep engine behind `wake_word.py` interface so a different
backend can replace it. Never upload mic audio for wake detection.

## D-007 — Runtime data lives under `%LOCALAPPDATA%\PersonalAI`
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

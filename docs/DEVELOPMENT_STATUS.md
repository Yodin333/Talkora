# Development Status

**Last updated:** 2026-12-17
**Current stage:** Stage 0 + Stage 1 **complete** → next: **Stage 2 (Desktop UI)**

## Summary

The project scaffold is in place at `C:\Users\user\Desktop\AI assistent`.
A clean Python 3.11.9 virtual environment (`venv/`) has a unified dependency set
migrated from both original prototypes, and every major component was verified
inside it. No application features beyond the config helper exist yet — that is
intentional: Document 2 says to finish Stage 0/1 and let the user review before
full implementation begins.

## What exists

| Area | State |
|---|---|
| Git repository (`main`) | Initialized, initial Stage 1 commit |
| `venv/` | Python 3.11.9, 124 packages installed, ~2.25 GB |
| `requirements.txt` / `-dev` / `.lock.txt` | Present and verified |
| `.env.example`, `.gitignore` | Present; `.env` intentionally **not** created/copied |
| `main.py` | Scaffold entry point (prints status; launches UI once Stage 2 adds `app.interface.main_window.run`) |
| `app/core/config.py` | Implemented: `AppPaths`, `default_data_dir`, `get_paths`, `load_env` |
| `tests/unit/test_config.py` | 7 unit tests, all passing |
| Other `app/*` packages | Package docstrings only (empty by design) |
| `assets/icons`, `assets/sounds` | Empty (`.gitkeep`) |
| `docs/` | All 8 shared docs + dependency migration report + env snapshots |
| Original prototypes | Untouched (read-only references) |

## Environment verification (Stage 1)

All checks run with `C:\Users\user\Desktop\AI assistent\venv\Scripts\python.exe`
on 2026-12-17.

| Component | Check | Result |
|---|---|---|
| PySide6 | Import + `QApplication` with offscreen platform | ✅ 6.12.1, Qt 6.12.1 |
| PyTorch | Import / build info | ✅ 2.15.0+cpu (no CUDA) |
| NumPy / SoundFile / SoundDevice | Import; device enumeration | ✅ 2.4.6 / 0.14.0 / 0.5.6; 32 audio devices, default in/out `[1, 5]` |
| Faster-Whisper | Load `base` CPU int8, transcribe existing `kokoro-tts\audio\japanese_full.wav` | ✅ loaded ~1.3–2.0 s; transcribed ~1.9–2.0 s; language `ja` (0.99); text recognized 「こんにちは今日は元気ですか 今日は何をしていますか一緒に日本語を勉強しましょう」 |
| Silero VAD | Load model; forward pass on 512-sample silence | ✅ loaded ~0.2–0.5 s; P(speech)=0.0108 |
| Kokoro TTS | `KPipeline(lang_code="j")`, voice `jf_alpha`, synthesize 「こんにちは。今日はいい天気ですね。」 | ✅ loaded ~11 s; 3.08 s audio generated in 2.78 s; 24 kHz float32; peak 0.387 |
| spaCy / misaki / transformers | Import | ✅ 3.8.18 / 0.9.4 / 5.25.0 |
| Groq SDK | Import | ✅ 1.7.0 — **live API call not tested** (no key in project; user's key was not read or copied) |
| pytest | Run unit tests | ✅ 9.2.0; 7 passed |
| Git | Version / identity | ✅ 2.52.0; `Yodin333 <yodintamang33@gmail.com>` configured globally |

Not exercised in Stage 1 (needs real hardware/network and belongs to Stage 3+):
live microphone capture, speaker playback, barge-in/echo behaviour, live Groq
responses, UI rendering on the real Windows platform plugin.

## Known issues / limitations

- **Console encoding:** printing Japanese to a default cp1252 PowerShell console
  raises `UnicodeEncodeError`. Set `$env:PYTHONIOENCODING='utf-8'` for CLI tests
  or configure logging with UTF-8. The desktop UI (Qt) is unaffected.
- **pip GitHub redirect:** installing `en_core_web_sm` directly via pip failed
  with a 0-byte download/hash mismatch; `curl.exe -L` downloaded the exact
  wheel (hash verified) and it was installed locally. It is already in `venv/`.
- **Torch CPU threads:** a quick fresh-process check reported
  `torch.get_num_threads() == 1` (the older venv reported 4). Revisit CPU
  threading during Stage 4/8 performance tuning; do not assume optimal speed yet.
- No echo cancellation has been evaluated or claimed; must be tested on real
  speakers/headphones in Stage 3.
- `venv/` is large (~2.25 GB) because PySide6 pulls `PySide6_Addons`,
  `PySide6_WebEngine` and `PySide6_Pdf`; disk had ~6 GB free before install.
- Folder name contains a space (`AI assistent`, user-chosen) — always quote paths.

## What is NOT started

Stage 2 desktop UI, Stage 3 voice integration, Stage 4 streaming pipeline,
Stage 5 wake word, Stage 6 SQLite memory/history, Stage 7 persistent settings,
Stage 8 performance/stability hardening, Stage 9 web-readiness/API boundary docs.

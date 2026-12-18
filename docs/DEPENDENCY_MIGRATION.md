# Dependency Migration Report (Stage 1)

Date: 2026-12-17
Goal: build one clean environment for Personal AI from the two existing
prototypes without modifying them.

## Sources (read-only)

| Environment | Python | Packages | Snapshot |
|---|---|---|---|
| `C:\Users\user\Desktop\japanese-voice-ai\venv` | 3.11.9 | 46 | `docs/dependency-snapshots/freeze-japanese-voice-ai.txt` |
| `C:\Users\user\Desktop\kokoro-tts\.venv` | 3.11.9 | 103 | `docs/dependency-snapshots/freeze-kokoro-tts.txt` |

Both were inspected with `pip freeze`. No packages were installed into, removed
from, or copied out of these environments (no `site-packages` copies).

## Unified versions

Shared identical versions included `torch==2.15.0` (CPU build), `numpy==2.4.6`,
`soundfile==0.14.0`, `tokenizers==0.23.3`, `transformers`/`spacy` only in Kokoro,
etc. Eight packages differed; the **newer** version was chosen (from the
`japanese-voice-ai` env):

| Package | japanese-voice-ai | kokoro-tts | Chosen |
|---|---|---|---|
| filelock | 4.6.1 | 4.3.2 | **4.6.1** |
| hf-xet | 1.8.2 | 1.8.0 | **1.8.2** |
| httpcore2 | 2.18.1 | 2.17.0 | **2.18.1** |
| httpx2 | 2.18.1 | 2.17.0 | **2.18.1** |
| huggingface_hub | 2.7.0 | 2.5.0 | **2.7.0** |
| idna | 3.22 | 3.20 | **3.22** |
| PyYAML | 6.0.5 | 6.0.4 | **6.0.5** |
| tqdm | 4.70.2 | 4.70.1 | **4.70.2** |

These are all small transitive utilities; the ML/audio stack versions were
identical across both envs. The merged result still imports Kokoro/misaki/spacy
and completes a real Japanese Kokoro synthesis, and Faster-Whisper/Silero work.

## New environment

- Location: `C:\Users\user\Desktop\AI assistent\venv`
- Created with `py -3.11 -m venv venv` (Python 3.11.9, pip 24.0).
- Installed: the 115-package merged set (from the two freezes) + `PySide6==6.12.1`
  (pulls `shiboken6`, `PySide6_Essentials`, `PySide6_Addons`, `PySide6_WebEngine`,
  `PySide6_Pdf`) + `pytest==9.2.0` (`pluggy`, `iniconfig`) + `setuptools`.
- **124 packages** total; `requirements.lock.txt` is the full tested lock.
- Most wheels were reused from the local pip HTTP cache (`%LOCALAPPDATA%\pip\cache`,
  715 MB); PySide6 and pytest were downloaded fresh (~140 MB PySide6 wheels).
- `en_core_web_sm==3.8.0` (spaCy English model, originally a GitHub URL install in
  the Kokoro env): pip's direct download failed with a 0-byte body / hash
  mismatch on the GitHub redirect. `curl.exe -L` fetched the 12.8 MB wheel
  (SHA-256 verified `1932429d…fb85`) and it was installed from the local file.
  The lock keeps the canonical GitHub URL. If you rebuild the env and pip fails
  the same way:

  ```powershell
  curl.exe -L -o en_core_web_sm-3.8.0-py3-none-any.whl "https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"
  .\venv\Scripts\python.exe -m pip install .\en_core_web_sm-3.8.0-py3-none-any.whl
  ```

  (Then install the rest; pip accepts the installed package as satisfying the
  lock's requirement.)

## Files

| File | Purpose |
|---|---|
| `requirements.txt` | Direct runtime deps, pinned to verified versions: faster-whisper 1.2.1, groq 1.7.0, kokoro 0.9.4, numpy 2.4.6, PySide6 6.12.1, python-dotenv 1.2.4, silero-vad 6.3, sounddevice 0.5.6, soundfile 0.14.0, torch 2.15.0 |
| `requirements-dev.txt` | `-r requirements.txt` + `pytest==9.2.0` |
| `requirements.lock.txt` | Full 124-package transitive lock (from `pip freeze` of the deployed env) |

## Verification results in the new venv

| Component | Result |
|---|---|
| All 14 key imports | ✅ pass |
| PySide6 QApplication (offscreen) | ✅ 6.12.1 |
| Silero VAD load + silence forward | ✅ ~0.2–0.5 s, P=0.0108 |
| Whisper base int8 load + Japanese WAV transcription | ✅ ~1.3–2.0 s load, ~1.9–2.0 s transcribe, `ja` 0.99 |
| Kokoro Japanese synthesis (`jf_alpha`) | ✅ ~11 s load, 3.08 s audio in 2.78 s |
| SoundDevice device enumeration | ✅ 32 devices |
| Groq SDK import | ✅ (live call not tested in Stage 1; live Groq text/voice verified later in Stage 3, 2026-12-17) |
| Project unit tests | ✅ 7 passed |

## Disk / cleanup notes

- `venv/` ≈ 2.25 GB; disk had ~6.1 GB free before install.
- No original files, environments, caches or secrets were altered or copied
  during Stage 1 (`.env` with `GROQ_API_KEY` remained only in
  `japanese-voice-ai` at that time).
- **Later note (2026-12-17, Stage 3):** with the user's explicit approval, only
  `GROQ_API_KEY` was copied into the git-ignored project `.env` for live
  testing (see `DECISIONS.md` D-023 and `HANDOFF.md`). The prototype folders
  remain untouched.
- **Later note (2026-12-17, Stage 3.5):** `argostranslate==1.11.0` and its
  transitive packages were added to the project venv for offline `en↔ja`
  translation; `requirements.txt` and `requirements.lock.txt` were updated.
- **Later note (2026-12-18, Stage 5):** `openwakeword==0.6.0` was installed
  into the project venv for local wake-word detection; pip also added
  `scipy==1.17.1`, `scikit-learn==1.9.1`, `narwhals==2.31.0`,
  `threadpoolctl==3.8.0` (~45 MB; `onnxruntime==1.32.0` was already in the
  lock). `requirements.txt` and `requirements.lock.txt` are updated. Trade-off
  and rationale are recorded in `DECISIONS.md` D-028; model ONNX files are not
  repository files — they download once into
  `%LOCALAPPDATA%\PersonalAI\wakeword\models` on first use.

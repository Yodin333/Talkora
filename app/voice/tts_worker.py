"""Persistent Kokoro TTS worker subprocess (ported from ``kokoro-tts/tts_worker.py``).

Run with the project virtual environment::

    .\\venv\\Scripts\\python.exe -m app.voice.tts_worker

Protocol — newline-delimited JSON, UTF-8:

stdin requests::

    {"id": "1", "text": "...", "voice": "jf_alpha", "speed": 1.0,
     "lang": "j", "out": "C:/.../audio_cache/tts_1.wav"}

stdout events (protocol only — every library print is redirected to stderr)::

    {"type": "ready", "sample_rate": 24000}
    {"type": "done", "id": "1", "out": "...", "sample_rate": 24000, "duration_s": 1.23}
    {"type": "error", "id": "1", "message": "..."}
    {"type": "fatal", "message": "..."}          # Kokoro failed to load

The Kokoro pipeline is loaded once and reused for every request. The parent
process (``app.voice.text_to_speech``) owns request ids and ignores late
replies for cancelled requests.
"""

from __future__ import annotations

import json
import os
import sys

SAMPLE_RATE = 24000
DEFAULT_LANG = "j"
DEFAULT_VOICE = "jf_alpha"
DEFAULT_SPEED = 1.0


def _encode(event: dict) -> bytes:
    return (json.dumps(event, ensure_ascii=True) + "\n").encode("ascii")


def main() -> int:
    # Reserve the original stdout for protocol events; everything else that
    # prints (Kokoro, misaki, warnings) goes to stderr.
    protocol = sys.stdout
    sys.stdout = sys.stderr

    def send(event: dict) -> None:
        try:
            protocol.buffer.write(_encode(event))
            protocol.buffer.flush()
        except Exception:
            pass

    print("Loading Kokoro...", file=sys.stderr, flush=True)
    try:
        import numpy as np
        import soundfile as sf
        from kokoro import KPipeline
    except Exception as exc:  # pragma: no cover - dependency problem
        print(f"Kokoro import failed: {exc}", file=sys.stderr, flush=True)
        send({"type": "fatal", "message": f"Kokoro could not be imported: {exc}"})
        return 1

    pipelines: dict[str, object] = {}

    def get_pipeline(lang: str):
        code = (lang or DEFAULT_LANG).strip().lower() or DEFAULT_LANG
        pipeline = pipelines.get(code)
        if pipeline is None:
            print(f"Loading Kokoro pipeline lang_code={code!r}...", file=sys.stderr, flush=True)
            pipeline = KPipeline(lang_code=code)
            pipelines[code] = pipeline
        return pipeline

    try:
        get_pipeline(DEFAULT_LANG)
    except Exception as exc:
        print(f"Kokoro failed to load: {exc}", file=sys.stderr, flush=True)
        send({"type": "fatal", "message": f"Kokoro failed to load: {exc}"})
        return 1

    print("Kokoro is ready!", file=sys.stderr, flush=True)
    send({"type": "ready", "sample_rate": SAMPLE_RATE})

    for raw in sys.stdin.buffer:
        raw = raw.strip()
        if not raw:
            continue
        try:
            request = json.loads(raw.decode("utf-8"))
            if not isinstance(request, dict):
                raise ValueError("request must be a JSON object")
        except Exception as exc:
            send({"type": "error", "id": None, "message": f"Invalid request: {exc}"})
            continue

        request_id = request.get("id")
        if request.get("type") == "ping":
            send({"type": "pong", "id": request_id})
            continue

        try:
            text = str(request.get("text", "")).strip()
            if not text:
                raise ValueError("No text to speak")
            out_path = request.get("out")
            if not out_path:
                raise ValueError("Missing output path")
            voice = str(request.get("voice") or DEFAULT_VOICE)
            speed = float(request.get("speed") or DEFAULT_SPEED)
            lang = str(request.get("lang") or DEFAULT_LANG)

            pipeline = get_pipeline(lang)
            segments: list[np.ndarray] = []
            generator = pipeline(
                text,
                voice=voice,
                speed=speed,
                split_pattern=r"\n+",
            )
            for _graphemes, _phonemes, audio in generator:
                if audio is None:
                    continue
                array = np.asarray(audio, dtype=np.float32).reshape(-1)
                if array.size:
                    segments.append(array)
            if not segments:
                raise RuntimeError("No audio generated")

            combined = np.concatenate(segments)
            temp_path = f"{out_path}.part"
            sf.write(temp_path, combined, SAMPLE_RATE, format="WAV")
            os.replace(temp_path, out_path)

            send(
                {
                    "type": "done",
                    "id": request_id,
                    "out": str(out_path),
                    "sample_rate": SAMPLE_RATE,
                    "duration_s": float(combined.size) / float(SAMPLE_RATE),
                }
            )
        except Exception as exc:
            print(f"TTS error: {exc}", file=sys.stderr, flush=True)
            send({"type": "error", "id": request_id, "message": str(exc)})

    print("Kokoro worker stopped.", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

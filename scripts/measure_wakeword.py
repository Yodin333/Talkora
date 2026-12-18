"""Manual Stage 5 wake-word measurement helper (local CPU + activations).

This is a local QA script, not part of the app runtime or pytest suite.

Examples (PowerShell, project root)::

    # Measure CPU on 60 s of microphone-shaped chunks using the user models dir
    .\\venv\\Scripts\\python.exe scripts\\measure_wakeword.py --seconds 60

    # Generate Kokoro TTS clips into a temp dir, then measure them
    .\\venv\\Scripts\\python.exe scripts\\measure_wakeword.py `
        --synthesize-dir "$env:TEMP\\oww_clips" `
        --clips-dir "$env:TEMP\\oww_clips" `
        --positive-clip "$env:TEMP\\oww_clips\\positive_hey_jarvis.wav"

    # Use models already downloaded to another directory
    .\\venv\\Scripts\\python.exe scripts\\measure_wakeword.py `
        --models-dir "$env:TEMP\\oww_models" --clips-dir "$env:TEMP\\oww_clips"

The script uses the same ``OpenWakeWordEngine`` and 512-sample microphone chunks
as the app. If the ONNX models are missing under ``--models-dir`` they are
downloaded once (the same lazy download the app uses). ``--synthesize-dir``
imports Kokoro and needs its local model cache; it is optional.
"""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from app.core.config import get_paths
from app.voice.wake_word import (
    DEFAULT_WAKE_PHRASE,
    OpenWakeWordEngine,
    get_wake_phrase,
)

CLIP_SAMPLE_RATE = 16000
MIC_CHUNK_SAMPLES = 512
CPU_FRAME_SAMPLES = 1280


# ------------------------------------------------------------------- CPU test
def measure_cpu(engine: OpenWakeWordEngine, seconds: float) -> dict[str, float]:
    """Feed deterministic low-amplitude chunks and measure process CPU/wall."""
    total_samples = max(1, int(round(seconds * CLIP_SAMPLE_RATE)))
    rng = np.random.default_rng(20261218)
    # A quiet noise floor exercises the full feature/model path without triggering.
    chunk = (rng.standard_normal(MIC_CHUNK_SAMPLES) * 0.01).astype(np.float32)
    engine.reset()
    wall0 = time.perf_counter()
    cpu0 = time.process_time()
    fed = 0
    detections = 0
    while fed < total_samples:
        if engine.process(chunk) is not None:
            detections += 1
        fed += chunk.size
    wall = time.perf_counter() - wall0
    cpu = time.process_time() - cpu0
    frames = fed / CPU_FRAME_SAMPLES
    audio_s = fed / CLIP_SAMPLE_RATE
    return {
        "audio_s": audio_s,
        "frames": frames,
        "detections": detections,
        "wall_s": wall,
        "cpu_s": cpu,
        "ms_per_frame_cpu": cpu * 1000.0 / frames,
        "ms_per_frame_wall": wall * 1000.0 / frames,
        "realtime_factor_wall": wall / audio_s,
        "cpu_percent_of_one_core": cpu / wall * 100.0 if wall > 0 else 0.0,
        "cpu_percent_of_realtime": cpu / audio_s * 100.0,
    }


# ------------------------------------------------------------ clip measurement
def load_clip(path: Path) -> np.ndarray:
    audio, sample_rate = sf.read(str(path), dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sample_rate != CLIP_SAMPLE_RATE:
        raise ValueError(
            f"{path.name}: expected {CLIP_SAMPLE_RATE} Hz mono WAV, got {sample_rate} Hz"
        )
    return np.asarray(audio, dtype=np.float32).reshape(-1)


def measure_clip(engine: OpenWakeWordEngine, audio: np.ndarray) -> dict[str, object]:
    engine.reset()
    detections: list[dict[str, object]] = []
    max_score = 0.0
    for offset in range(0, audio.size, MIC_CHUNK_SAMPLES):
        chunk = audio[offset : offset + MIC_CHUNK_SAMPLES]
        detection = engine.process(chunk)
        max_score = max(max_score, float(engine.last_score))
        if detection is not None:
            detections.append(
                {
                    "at_s": offset / CLIP_SAMPLE_RATE,
                    "phrase": detection.phrase,
                    "score": detection.score,
                }
            )
    return {
        "duration_s": audio.size / CLIP_SAMPLE_RATE,
        "detections": detections,
        "max_score": max_score,
    }


def measure_clips(
    engine: OpenWakeWordEngine, clips_dir: Path, positive_clip: Path | None
) -> tuple[dict[Path, dict[str, object]], list[Path]]:
    paths: list[Path] = sorted(clips_dir.glob("*.wav"))
    if positive_clip is not None and positive_clip.resolve() not in {
        path.resolve() for path in paths
    }:
        paths.append(positive_clip)
    results = {path: measure_clip(engine, load_clip(path)) for path in paths}
    positive_names = (
        {positive_clip.resolve()} if positive_clip is not None else set()
    )
    positives = [
        path
        for path in results
        if path.name.startswith("positive_") or path.resolve() in positive_names
    ]
    return results, positives


# -------------------------------------------------------- optional clip maker
def synthesize_kokoro_clips(directory: Path, phrase_key: str) -> None:
    """Create TTS positive/negative 16 kHz clips (optional, manual helper).

    TTS speech is *not* a substitute for a human microphone test: it only
    provides reproducible non-wake speech for false-activation measurements
    and a synthetic positive sanity check.
    """
    from kokoro import KPipeline
    from scipy.signal import resample_poly

    directory.mkdir(parents=True, exist_ok=True)
    phrase = get_wake_phrase(phrase_key)
    english = [
        ("positive_" + phrase.key, phrase.label + ".", "af_heart", "a"),
        ("positive_" + phrase.key + "_2", phrase.label + "!", "am_michael", "a"),
        ("negative_en_greeting", "Good morning. How are you today?", "af_heart", "a"),
        (
            "negative_en_story",
            "Please tell me a story about the ocean and the stars.",
            "am_michael",
            "a",
        ),
        ("negative_en_question", "What time is it right now?", "af_heart", "a"),
        ("negative_en_reminder", "Remember to buy milk and call your family.", "af_heart", "a"),
        ("negative_ja_greeting", "こんにちは。今日はいい天気ですね。", "jf_alpha", "j"),
        ("negative_ja_request", "明日の朝、天気を教えてください。", "jf_alpha", "j"),
    ]
    pipelines: dict[str, KPipeline] = {}
    for name, text, voice, lang in english:
        if lang not in pipelines:
            pipelines[lang] = KPipeline(lang_code=lang)
        parts = []
        for _gs, _ps, audio in pipelines[lang](text, voice=voice, speed=1.0):
            array = audio.detach().cpu().numpy() if hasattr(audio, "detach") else audio
            parts.append(np.asarray(array, dtype=np.float32).reshape(-1))
        waveform = np.concatenate(parts)
        waveform = resample_poly(waveform, CLIP_SAMPLE_RATE, 24000).astype(np.float32)
        destination = directory / f"{name}.wav"
        sf.write(destination, waveform, CLIP_SAMPLE_RATE, subtype="PCM_16")
        print(f"synthesized {destination} ({waveform.size / CLIP_SAMPLE_RATE:.2f} s)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--models-dir",
        type=Path,
        default=get_paths().wakeword_models_dir,
        help="Directory holding the openWakeWord ONNX files (default: user data dir).",
    )
    parser.add_argument("--phrase", default=DEFAULT_WAKE_PHRASE)
    parser.add_argument(
        "--seconds",
        type=float,
        default=60.0,
        help="Audio seconds to process for the CPU measurement (default: 60).",
    )
    parser.add_argument(
        "--clips-dir",
        type=Path,
        default=None,
        help="Directory of 16 kHz mono WAV clips for false-activation measurement.",
    )
    parser.add_argument(
        "--positive-clip",
        type=Path,
        default=None,
        help="Optional WAV expected to trigger the wake phrase (not counted as false).",
    )
    parser.add_argument(
        "--synthesize-dir",
        type=Path,
        default=None,
        help="Optional: generate Kokoro TTS positive/negative clips into this directory first.",
    )
    args = parser.parse_args(argv)

    if args.synthesize_dir is not None:
        synthesize_kokoro_clips(args.synthesize_dir, args.phrase)

    engine = OpenWakeWordEngine(args.models_dir, phrase=args.phrase)
    load_started = time.perf_counter()
    engine.ensure_ready()
    print(
        f"engine ready: phrase={engine.phrase_key} models_dir={args.models_dir} "
        f"load_s={time.perf_counter() - load_started:.3f}"
    )
    try:
        cpu = measure_cpu(engine, args.seconds)
        print("\nCPU (openWakeWord ONNX, single process):")
        print(f"  audio_s={cpu['audio_s']:.2f} frames={cpu['frames']:.0f}")
        print(
            f"  wall_s={cpu['wall_s']:.3f} cpu_s={cpu['cpu_s']:.3f} "
            f"ms/frame_wall={cpu['ms_per_frame_wall']:.3f} "
            f"ms/frame_cpu={cpu['ms_per_frame_cpu']:.3f}"
        )
        print(
            f"  realtime_factor_wall={cpu['realtime_factor_wall']:.4f} "
            f"cpu%_of_one_core={cpu['cpu_percent_of_one_core']:.1f} "
            f"cpu%_of_realtime={cpu['cpu_percent_of_realtime']:.2f} "
            f"quiet_noise_detections={cpu['detections']}"
        )

        if args.clips_dir is not None:
            results, positives = measure_clips(engine, args.clips_dir, args.positive_clip)
            positive_set = {path.resolve() for path in positives}
            false_total = 0
            clip_s = 0.0
            print("\nClips:")
            for path, result in results.items():
                is_positive = path.resolve() in positive_set
                detections = result["detections"]
                if not is_positive:
                    false_total += len(detections)  # type: ignore[arg-type]
                    clip_s += float(result["duration_s"])
                tag = "positive" if is_positive else "negative"
                print(
                    f"  [{tag}] {path.name}: duration_s={result['duration_s']:.2f} "
                    f"max_score={result['max_score']:.3f} detections={len(detections)}"
                )
            negative_count = len(results) - len(positives)
            print(
                f"  false_activations={false_total} over {clip_s:.2f} s of "
                f"negative clips ({negative_count} clips); "
                f"positive clips detected={sum(1 for p in positives if results[p]['detections'])}"
                f"/{len(positives)}"
            )
        else:
            print("\nNo --clips-dir given: no false-activation clip measurement run.")
    finally:
        engine.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

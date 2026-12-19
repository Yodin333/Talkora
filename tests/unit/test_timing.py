"""Stage 8 process instrumentation and CPU environment tests (no hardware)."""

from __future__ import annotations

import os

from app.core.config import CPU_THREAD_ENV_DEFAULTS, configure_cpu_environment
from app.core.timing import ProcessCpuSampler, sample_process_ram_mb


def test_cpu_sampler_returns_non_negative_or_none() -> None:
    sampler = ProcessCpuSampler()
    value = sampler.percent(0.05)
    assert value is None or value >= 0.0


def test_cpu_sampler_handles_unavailable_counters(monkeypatch) -> None:
    monkeypatch.setattr("app.core.timing._process_cpu_seconds", lambda: None)
    assert ProcessCpuSampler().percent(1.0) is None


def test_cpu_sampler_handles_non_positive_interval(monkeypatch) -> None:
    monkeypatch.setattr("app.core.timing._process_cpu_seconds", lambda: 1.0)
    assert ProcessCpuSampler().percent(0.0) is None


def test_ram_sample_is_positive_or_none() -> None:
    value = sample_process_ram_mb()
    assert value is None or value > 0.0


def test_configure_cpu_environment_respects_explicit_values(monkeypatch) -> None:
    for name, _default in CPU_THREAD_ENV_DEFAULTS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OMP_NUM_THREADS", "7")

    configure_cpu_environment()

    assert os.environ["OMP_NUM_THREADS"] == "7"
    assert os.environ["MKL_NUM_THREADS"] == "2"
    assert os.environ["PERSONAL_AI_TORCH_THREADS"] == "2"

"""Unit tests for app.core.config (paths and .env loading)."""

from __future__ import annotations

import os
from pathlib import Path

from app.core import config


def test_default_data_dir_uses_localappdata(monkeypatch, tmp_path):
    monkeypatch.delenv(config.DATA_DIR_ENV_VAR, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert config.default_data_dir() == tmp_path / config.APP_NAME


def test_default_data_dir_override_wins(monkeypatch, tmp_path):
    custom = tmp_path / "custom-data"
    monkeypatch.setenv(config.DATA_DIR_ENV_VAR, str(custom))
    assert config.default_data_dir() == custom.resolve()


def test_default_data_dir_fallback_without_localappdata(monkeypatch):
    monkeypatch.delenv(config.DATA_DIR_ENV_VAR, raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    expected = Path.home() / ".local" / "share" / config.APP_NAME
    assert config.default_data_dir() == expected


def test_get_paths_and_properties(tmp_path):
    paths = config.get_paths(root=tmp_path, data_dir=tmp_path / "data")
    assert paths.env_file == tmp_path / ".env"
    assert paths.database_path == tmp_path / "data" / "personal_ai.db"
    assert paths.logs_dir == tmp_path / "data" / "logs"
    assert paths.audio_cache_dir == tmp_path / "data" / "audio_cache"


def test_ensure_creates_runtime_directories(tmp_path):
    paths = config.get_paths(root=tmp_path, data_dir=tmp_path / "data")
    assert not paths.data_dir.exists()
    returned = paths.ensure()
    assert returned is paths
    assert paths.data_dir.is_dir()
    assert paths.logs_dir.is_dir()
    assert paths.audio_cache_dir.is_dir()
    # Calling ensure twice is safe.
    paths.ensure()


def test_load_env_missing_file_returns_false(tmp_path):
    assert config.load_env(tmp_path / "does-not-exist.env") is False


def test_load_env_reads_values_without_overriding(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("PERSONAL_AI_TEST_VALUE=from_file\n", encoding="utf-8")
    monkeypatch.delenv("PERSONAL_AI_TEST_VALUE", raising=False)

    assert config.load_env(env_file) is True
    assert os.environ["PERSONAL_AI_TEST_VALUE"] == "from_file"

    # An existing process environment variable must not be overwritten.
    monkeypatch.setenv("PERSONAL_AI_TEST_VALUE", "from_process")
    env_file.write_text("PERSONAL_AI_TEST_VALUE=changed_in_file\n", encoding="utf-8")
    assert config.load_env(env_file) is True
    assert os.environ["PERSONAL_AI_TEST_VALUE"] == "from_process"

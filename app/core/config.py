"""Application paths and environment loading for Personal AI.

This module belongs to the core layer and must stay independent of PySide6 so
a future FastAPI backend can reuse it.

Stage 1 scope: paths + `.env` loading only. Persistent user settings (theme,
voice, model, etc.) are implemented in Stage 7.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
APP_NAME = "PersonalAI"
DATA_DIR_ENV_VAR = "PERSONAL_AI_DATA_DIR"

# CPU-first tuning: limit BLAS/OpenMP worker pools before torch/Whisper import
# so model loading never saturates every logical core on the 8 GB target.
CPU_THREAD_ENV_DEFAULTS: tuple[tuple[str, str], ...] = (
    ("OMP_NUM_THREADS", "2"),
    ("MKL_NUM_THREADS", "2"),
    ("NUMEXPR_NUM_THREADS", "2"),
    ("OPENBLAS_NUM_THREADS", "2"),
    ("VECLIB_MAXIMUM_THREADS", "2"),
    ("PERSONAL_AI_TORCH_THREADS", "2"),
)


def configure_cpu_environment() -> None:
    """Set conservative CPU thread defaults without overriding explicit values."""
    for name, default in CPU_THREAD_ENV_DEFAULTS:
        if not os.environ.get(name, "").strip():
            os.environ[name] = default


def default_data_dir() -> Path:
    """Return the per-user data directory.

    ``PERSONAL_AI_DATA_DIR`` overrides the default. Otherwise ``%LOCALAPPDATA%``
    is used on Windows (falling back to ``~/.local/share`` elsewhere).
    """
    override = os.environ.get(DATA_DIR_ENV_VAR, "").strip()
    if override:
        return Path(override).expanduser().resolve()

    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        return Path(local_app_data) / APP_NAME
    return Path.home() / ".local" / "share" / APP_NAME


@dataclass(frozen=True)
class AppPaths:
    """Filesystem locations used by the application."""

    root: Path
    data_dir: Path

    @property
    def env_file(self) -> Path:
        """Path of the project `.env` file (may not exist)."""
        return self.root / ".env"

    @property
    def database_path(self) -> Path:
        """SQLite database holding conversation history and personal memory."""
        return self.data_dir / "personal_ai.db"

    @property
    def logs_dir(self) -> Path:
        """Directory for rotating application log files."""
        return self.data_dir / "logs"

    @property
    def audio_cache_dir(self) -> Path:
        """Directory for temporary/generated audio files."""
        return self.data_dir / "audio_cache"

    @property
    def translation_dir(self) -> Path:
        """Directory holding offline translation engine data and models."""
        return self.data_dir / "translation"

    @property
    def wakeword_dir(self) -> Path:
        """Directory holding the local wake-word engine's model files."""
        return self.data_dir / "wakeword"

    @property
    def wakeword_models_dir(self) -> Path:
        return self.wakeword_dir / "models"

    def ensure(self) -> "AppPaths":
        """Create the runtime data directories if they do not exist yet."""
        for directory in (self.data_dir, self.logs_dir, self.audio_cache_dir):
            directory.mkdir(parents=True, exist_ok=True)
        return self


def get_paths(root: Path | None = None, data_dir: Path | None = None) -> AppPaths:
    """Build the application paths, using project/user defaults when omitted."""
    resolved_root = Path(root) if root is not None else PROJECT_ROOT
    resolved_data = Path(data_dir) if data_dir is not None else default_data_dir()
    return AppPaths(root=resolved_root, data_dir=resolved_data)


def load_env(env_file: Path | None = None) -> bool:
    """Load ``.env`` into the process environment without overriding real env vars.

    Returns ``True`` when the file existed and was loaded, ``False`` otherwise.
    Values are never logged or printed.
    """
    path = Path(env_file) if env_file is not None else PROJECT_ROOT / ".env"
    if not path.is_file():
        return False
    load_dotenv(dotenv_path=path, override=False)
    return True

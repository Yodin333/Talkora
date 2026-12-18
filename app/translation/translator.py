"""Lazy, offline-safe wrapper around Argos Translate.

English ↔ Japanese remains the pinned offline fallback. Additional directions
can be installed from catalog-provided package specs; translation still runs
fully offline once a package is installed.

Design notes
------------
* Importing this module never imports ``argostranslate``. Model status and
  model management work on the filesystem; Argos is imported only on the first
  actual translation (or when Argos caches need to be cleared after install).
* All Argos data lives under ``<data_dir>/translation`` (``argos-data``,
  ``argos-config``, ``argos-cache``, plus a short-lived ``staging`` folder).
  Environment variables are set before the first Argos import and the
  ``argostranslate.settings`` globals are patched if Argos was already
  imported earlier in the process.
* The embedded stanza sentencizer is patched to pass
  ``DownloadMethod.NONE`` so translation can never try to fetch resources from
  the network.
* Model status is read directly from ``metadata.json`` and package files.
  Status checks never touch the network and never call Argos
  ``get_available_packages()``.
* Installation streams the official package to a ``.part`` file with progress
  and cooperative cancellation, validates/extracts it safely in a staging
  folder, then moves the complete package into place. The archive is deleted
  after installation (no duplicate ~120 MB copy).
"""

from __future__ import annotations

import gc
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Protocol

from .errors import (
    ModelNotInstalledError,
    ModelOperationCancelled,
    ModelOperationError,
    TranslationFailedError,
    UnsupportedLanguageError,
)
from .language_detector import SUPPORTED_CODES, pair_key, pair_label

logger = logging.getLogger(__name__)

MODEL_INSTALLED = "installed"
MODEL_MISSING = "missing"
MODEL_BROKEN = "broken"

STAGE_CONNECTING = "connecting"
STAGE_DOWNLOADING = "downloading"
STAGE_VERIFYING = "verifying"
STAGE_INSTALLING = "installing"
STAGE_DONE = "done"

_DOWNLOAD_CHUNK = 64 * 1024
_MAX_EXTRACTED_BYTES = 1_500_000_000
_HTTP_TIMEOUT_S = 30.0
_LANG_CODE_RE = re.compile(r"^[A-Za-z]{2,10}(?:[-_][A-Za-z0-9]{1,10})*$")


@dataclass(frozen=True)
class ModelSpec:
    """Pinned official Argos package for one supported direction."""

    from_code: str
    to_code: str
    version: str
    url: str
    download_bytes: int

    @property
    def key(self) -> str:
        return pair_key(self.from_code, self.to_code)

    @property
    def dir_name(self) -> str:
        return f"translate-{self.from_code}_{self.to_code}"

    @property
    def filename(self) -> str:
        return f"translate-{self.from_code}_{self.to_code}-{self.version.replace('.', '_')}.argosmodel"


MODEL_SPECS: tuple[ModelSpec, ...] = (
    ModelSpec(
        from_code="en",
        to_code="ja",
        version="1.1",
        url="https://argos-net.com/v1/translate-en_ja-1_1.argosmodel",
        download_bytes=120_470_284,
    ),
    ModelSpec(
        from_code="ja",
        to_code="en",
        version="1.1",
        url="https://argos-net.com/v1/translate-ja_en-1_1.argosmodel",
        download_bytes=117_155_716,
    ),
)

_SPECS_BY_PAIR: dict[tuple[str, str], ModelSpec] = {
    (spec.from_code, spec.to_code): spec for spec in MODEL_SPECS
}


def get_model_spec(from_code: str, to_code: str) -> ModelSpec | None:
    return _SPECS_BY_PAIR.get((from_code, to_code))


@dataclass(frozen=True)
class ModelStatus:
    from_code: str
    to_code: str
    status: str = MODEL_MISSING  # installed | missing | broken
    version: str = ""
    path: str = ""

    @property
    def installed(self) -> bool:
        return self.status == MODEL_INSTALLED

    @property
    def broken(self) -> bool:
        return self.status == MODEL_BROKEN


@dataclass(frozen=True)
class InstallProgress:
    from_code: str
    to_code: str
    stage: str
    bytes_downloaded: int = 0
    total_bytes: int = 0


class TranslatorBackend(Protocol):
    """Interface used by :class:`TranslationManager` (fakeable in tests)."""

    def statuses(self) -> tuple[ModelStatus, ...]: ...

    def status(self, from_code: str, to_code: str) -> ModelStatus: ...

    def install_model(
        self,
        from_code: str,
        to_code: str,
        *,
        progress: Callable[[InstallProgress], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ModelStatus: ...

    def remove_model(self, from_code: str, to_code: str) -> ModelStatus: ...

    def translate(self, text: str, from_code: str, to_code: str) -> str: ...


def _dir_has_files(path: Path) -> bool:
    if not path.is_dir():
        return False
    try:
        for _root, _dirs, files in os.walk(path):
            if files:
                return True
    except OSError:
        return False
    return False


def _inspect_package_dir(
    package_dir: Path, *, expected_pair: tuple[str, str] | None = None
) -> tuple[str, str, str] | None:
    """Return ``(from_code, to_code, package_version)`` if metadata matches."""
    metadata_path = package_dir / "metadata.json"
    if not metadata_path.is_file():
        return None
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(metadata, dict):
        return None
    from_code = str(metadata.get("from_code") or "").strip().lower()
    to_code = str(metadata.get("to_code") or "").strip().lower()
    if not _LANG_CODE_RE.match(from_code) or not _LANG_CODE_RE.match(to_code):
        return None
    if from_code == to_code:
        return None
    if expected_pair is not None and (from_code, to_code) != expected_pair:
        return None
    pkg_type = metadata.get("type") or "translate"
    if pkg_type != "translate":
        return None
    return from_code, to_code, str(metadata.get("package_version") or "")


def _package_is_complete(package_dir: Path) -> bool:
    """Check the files Argos needs for an offline OpenNMT package."""
    has_tokenizer = (package_dir / "sentencepiece.model").is_file() or (
        package_dir / "bpe.model"
    ).is_file()
    if not has_tokenizer:
        return False
    if not _dir_has_files(package_dir / "model"):
        return False
    # Offline safety: the package must embed its sentencizer data. Otherwise
    # Argos falls back to MiniSBD/Spacy and may attempt a download.
    has_sbd = (
        _dir_has_files(package_dir / "stanza")
        or _dir_has_files(package_dir / "minisbd")
        or _dir_has_files(package_dir / "spacy")
    )
    return has_sbd


_EN_ABBREVIATIONS: tuple[str, ...] = (
    "Mr.",
    "Mrs.",
    "Ms.",
    "Dr.",
    "Prof.",
    "Sr.",
    "Jr.",
    "St.",
    "vs.",
    "etc.",
    "e.g.",
    "i.e.",
    "U.S.",
    "U.K.",
    "No.",
)
_CLOSING_PUNCT = "\"'”’)]}」』）】〉》〕"


def _split_sentences_offline(text: str, lang_code: str = "en") -> list[str]:
    """Deterministic offline sentence splitter for English and Japanese."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return []
    if str(lang_code or "").lower().startswith("ja"):
        parts = re.findall(
            r"[^\n。！？]+(?:[。！？]+[" + re.escape(_CLOSING_PUNCT) + r"]*)?",
            cleaned,
        )
        result = [part.strip() for part in parts if part.strip()]
        return result or [cleaned]

    sentences: list[str] = []
    buffer = ""
    for token in re.split(r"(\s+)", cleaned):
        buffer += token
        if not token.isspace():
            continue
        candidate = buffer.rstrip()
        if not candidate:
            continue
        core = candidate.rstrip(_CLOSING_PUNCT)
        if not core or core[-1] not in ".!?":
            continue
        if core.endswith(_EN_ABBREVIATIONS) or re.search(r"\b[A-Z]\.$", core):
            continue
        sentences.append(candidate)
        buffer = ""
    if buffer.strip():
        sentences.append(buffer.strip())
    return sentences or [cleaned]


def _ensure_offline_stanza(stanza_module: Any, sbd_module: Any) -> None:
    """Force the embedded stanza pipeline to never download resources.

    Argos v1.1 packages bundle older Stanza checkpoints that can fail under
    newer Stanza releases when ``DownloadMethod.NONE`` prevents fetching updated
    resources; when that happens, fall back cleanly to offline punctuation SBD.
    """
    cls = sbd_module.StanzaSentencizer
    current = cls.lazy_pipeline
    if getattr(current, "_personal_ai_offline", False):
        return

    def lazy_pipeline(self):
        if self.stanza_pipeline is None:
            kwargs: dict[str, Any] = {
                "lang": self.stanza_lang_code,
                "dir": str(self.pkg.package_path / "stanza"),
                "processors": "tokenize",
                "use_gpu": sbd_module.settings.device == "cuda",
                "logging_level": "WARNING",
            }
            download_method = getattr(stanza_module, "DownloadMethod", None)
            if download_method is not None:
                kwargs["download_method"] = download_method.NONE
            self.stanza_pipeline = stanza_module.Pipeline(**kwargs)
        return self.stanza_pipeline

    lazy_pipeline._personal_ai_offline = True  # type: ignore[attr-defined]
    cls.lazy_pipeline = lazy_pipeline

    orig_split = getattr(cls, "split_sentences", None)
    if callable(orig_split) and not getattr(orig_split, "_personal_ai_offline", False):

        def split_sentences(self, text: str) -> list[str]:
            lang_code = getattr(self, "stanza_lang_code", "en")
            if getattr(self, "_personal_ai_sbd_fallback", False):
                return _split_sentences_offline(text, lang_code)
            try:
                return orig_split(self, text)
            except (KeyError, ValueError, FileNotFoundError, OSError, RuntimeError) as exc:
                logger.debug(
                    "Stanza offline SBD unavailable (%s); using offline punctuation splitter",
                    type(exc).__name__,
                )
                self._personal_ai_sbd_fallback = True
                return _split_sentences_offline(text, lang_code)

        split_sentences._personal_ai_offline = True  # type: ignore[attr-defined]
        cls.split_sentences = split_sentences


def _safe_member_parts(name: str) -> tuple[str, ...]:
    normalized = name.replace("\\", "/")
    if normalized.startswith("/"):
        raise ModelOperationError("The downloaded model archive contains an unsafe path.")
    path = PurePosixPath(normalized)
    parts = tuple(part for part in path.parts if part not in ("", "."))
    if not parts or path.is_absolute():
        raise ModelOperationError("The downloaded model archive contains an unsafe path.")
    if any(part == ".." for part in parts) or ":" in parts[0]:
        raise ModelOperationError("The downloaded model archive contains an unsafe path.")
    return parts


class ArgosTranslator:
    """Offline translator backed by Argos Translate with pinned en↔ja fallback."""

    def __init__(
        self,
        translation_dir: str | Path,
        *,
        specs: tuple[ModelSpec, ...] | None = None,
        opener: Callable[..., Any] | None = None,
        known_codes: Iterable[str] | None = None,
    ) -> None:
        self._root = Path(translation_dir)
        self._data_home = self._root / "argos-data"
        self._config_home = self._root / "argos-config"
        self._cache_home = self._root / "argos-cache"
        self._argos_data_dir = self._data_home / "argos-translate"
        self._argos_config_dir = self._config_home / "argos-translate"
        self._argos_cache_dir = self._cache_home / "argos-translate"
        self._packages_dir = self._argos_data_dir / "packages"
        self._downloads_dir = self._argos_cache_dir / "downloads"
        self._staging_root = self._root / "staging"

        self._specs = tuple(specs) if specs is not None else MODEL_SPECS
        self._specs_by_pair = {
            (spec.from_code, spec.to_code): spec for spec in self._specs
        }
        self._opener = opener or urllib.request.urlopen
        self._known_codes: set[str] = {
            str(code).strip().lower()
            for code in (known_codes if known_codes is not None else SUPPORTED_CODES)
            if str(code).strip()
        }
        self._lock = threading.RLock()
        self._argos_ready = False
        self._argos_translate: Any = None
        self._ensure_dirs()

    # ----------------------------------------------------------------- paths
    def _ensure_dirs(self) -> None:
        for directory in (
            self._data_home,
            self._config_home,
            self._cache_home,
            self._argos_data_dir,
            self._argos_config_dir,
            self._argos_cache_dir,
            self._packages_dir,
            self._downloads_dir,
            self._staging_root,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    @property
    def translation_dir(self) -> Path:
        return self._root

    @property
    def packages_dir(self) -> Path:
        return self._packages_dir

    @property
    def downloads_dir(self) -> Path:
        return self._downloads_dir

    def known_codes(self) -> tuple[str, ...]:
        """Known language codes: pinned + installed + catalog-provided codes."""
        codes = set(self._known_codes)
        for spec in self._specs:
            codes.update((spec.from_code, spec.to_code))
        for from_code, to_code in self._all_installed_pairs():
            codes.update((from_code, to_code))
        return tuple(sorted(codes))

    def set_known_codes(self, codes: Iterable[str]) -> None:
        """Add catalog language codes so manual selection can use them."""
        with self._lock:
            self._known_codes.update(
                str(code).strip().lower() for code in codes if str(code).strip()
            )

    def _validate_pair(self, from_code: str, to_code: str) -> None:
        from_code = str(from_code or "").strip().lower()
        to_code = str(to_code or "").strip().lower()
        known = set(self.known_codes())
        if from_code == to_code or from_code not in known or to_code not in known:
            raise UnsupportedLanguageError(
                "That language direction is not available. Refresh the model "
                "catalog or choose an installed language."
            )

    def _spec_for(
        self,
        from_code: str,
        to_code: str,
        spec: ModelSpec | None = None,
    ) -> ModelSpec:
        pair = (from_code, to_code)
        if spec is not None:
            if (spec.from_code, spec.to_code) != pair:
                raise ModelOperationError(
                    "The selected package does not match the requested language direction."
                )
            self._known_codes.update(pair)
            return spec
        pinned = self._specs_by_pair.get(pair)
        if pinned is not None:
            return pinned
        raise UnsupportedLanguageError(
            "Choose a package from the model catalog before installing this direction."
        )

    # ---------------------------------------------------------------- status
    def _all_installed_pairs(self) -> set[tuple[str, str]]:
        if not self._packages_dir.is_dir():
            return set()
        result: set[tuple[str, str]] = set()
        try:
            entries = sorted(self._packages_dir.iterdir(), key=lambda p: p.name)
        except OSError:
            return result
        for entry in entries:
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            info = _inspect_package_dir(entry)
            if info is not None:
                result.add((info[0], info[1]))
        return result

    def installed_pairs(self) -> tuple[tuple[str, str], ...]:
        """Language directions with package metadata present on disk."""
        return tuple(sorted(self._all_installed_pairs()))

    def _matching_dirs(self, from_code: str, to_code: str) -> list[Path]:
        if not self._packages_dir.is_dir():
            return []
        result: list[Path] = []
        try:
            entries = sorted(self._packages_dir.iterdir(), key=lambda p: p.name)
        except OSError:
            return []
        for entry in entries:
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            info = _inspect_package_dir(entry, expected_pair=(from_code, to_code))
            if info is not None:
                result.append(entry)
        return result

    def status(self, from_code: str, to_code: str) -> ModelStatus:
        from_code = str(from_code or "").strip().lower()
        to_code = str(to_code or "").strip().lower()
        dirs = self._matching_dirs(from_code, to_code)
        broken_dir = ""
        for directory in dirs:
            info = _inspect_package_dir(directory, expected_pair=(from_code, to_code))
            version = info[2] if info is not None else ""
            if _package_is_complete(directory):
                return ModelStatus(
                    from_code,
                    to_code,
                    MODEL_INSTALLED,
                    version=version,
                    path=str(directory),
                )
            if not broken_dir:
                broken_dir = str(directory)
        if broken_dir:
            return ModelStatus(
                from_code, to_code, MODEL_BROKEN, path=broken_dir
            )
        return ModelStatus(from_code, to_code, MODEL_MISSING)

    def statuses(self) -> tuple[ModelStatus, ...]:
        """Pinned fallback pairs first, then any installed catalog directions."""
        result: list[ModelStatus] = [
            self.status(spec.from_code, spec.to_code) for spec in self._specs
        ]
        pinned = {(spec.from_code, spec.to_code) for spec in self._specs}
        for from_code, to_code in sorted(self._all_installed_pairs()):
            if (from_code, to_code) not in pinned:
                result.append(self.status(from_code, to_code))
        return tuple(result)

    # -------------------------------------------------------- Argos lazy init
    def _configure_environment(self) -> None:
        # Argos settings read these at import time.
        os.environ["XDG_DATA_HOME"] = str(self._data_home)
        os.environ["XDG_CONFIG_HOME"] = str(self._config_home)
        os.environ["XDG_CACHE_HOME"] = str(self._cache_home)
        os.environ["ARGOS_PACKAGES_DIR"] = str(self._packages_dir)
        os.environ["ARGOS_DEVICE_TYPE"] = "cpu"

    def _patch_settings(self, settings: Any) -> None:
        settings.data_dir = self._argos_data_dir
        settings.config_dir = self._argos_config_dir
        settings.cache_dir = self._argos_cache_dir
        settings.downloads_dir = self._downloads_dir
        settings.package_data_dir = self._packages_dir
        settings.package_dirs = [self._packages_dir]
        settings.local_package_index = self._argos_data_dir / "index.json"
        settings.device = "cpu"
        provider_enum = getattr(settings, "ModelProvider", None)
        if provider_enum is not None and hasattr(provider_enum, "OPENNMT"):
            settings.model_provider = provider_enum.OPENNMT
        chunk_enum = getattr(settings, "ChunkType", None)
        if chunk_enum is not None and hasattr(chunk_enum, "ARGOSTRANSLATE"):
            settings.chunk_type = chunk_enum.ARGOSTRANSLATE

    def _ensure_argos(self) -> None:
        with self._lock:
            if self._argos_ready:
                return
            self._ensure_dirs()
            self._configure_environment()
            try:
                from argostranslate import sbd as argos_sbd
                from argostranslate import settings as argos_settings
                from argostranslate import translate as argos_translate
                import stanza
            except Exception as exc:  # pragma: no cover - dependency problem
                raise TranslationFailedError(
                    "The offline translation engine is not available. "
                    "Install the project dependencies and try again."
                ) from exc

            self._patch_settings(argos_settings)
            _ensure_offline_stanza(stanza, argos_sbd)
            minisbd_models = getattr(argos_sbd, "minisbd_models", None)
            if minisbd_models is not None:
                try:
                    minisbd_models.cache_dir = str(argos_settings.data_dir / "minisbd")
                except Exception:
                    pass
            self._argos_translate = argos_translate
            self._argos_ready = True
            self._clear_argos_caches(collect=False)

    def _clear_argos_caches(self, *, collect: bool = True) -> None:
        """Drop Argos' cached installed-package/translation objects."""
        translate_module = sys.modules.get("argostranslate.translate")
        if translate_module is None:
            return
        try:
            get_installed = translate_module.get_installed_languages
            cache_clear = getattr(get_installed, "cache_clear", None)
            if callable(cache_clear):
                cache_clear()
        except Exception:
            pass
        try:
            installed_translates = getattr(translate_module, "installed_translates", None)
            if installed_translates is not None:
                installed_translates.clear()
        except Exception:
            pass
        if collect:
            gc.collect()

    # ------------------------------------------------------------ translation
    def translate(self, text: str, from_code: str, to_code: str) -> str:
        from_code = str(from_code or "").strip().lower()
        to_code = str(to_code or "").strip().lower()
        self._validate_pair(from_code, to_code)
        with self._lock:
            status = self.status(from_code, to_code)
            if status.status != MODEL_INSTALLED:
                raise ModelNotInstalledError(
                    from_code, to_code, broken=(status.status == MODEL_BROKEN)
                )
            self._ensure_argos()
            try:
                translated = self._argos_translate.translate(text, from_code, to_code)
            except Exception as exc:
                logger.exception("Offline translation failed (%s→%s)", from_code, to_code)
                raise TranslationFailedError(
                    "Offline translation failed. Try again, or reinstall the "
                    f"{pair_label(from_code, to_code)} model if the problem continues."
                ) from exc
        cleaned = str(translated or "").strip()
        if not cleaned:
            raise TranslationFailedError(
                "The offline translator returned an empty result. Try rephrasing the text."
            )
        return cleaned

    # --------------------------------------------------------------- install
    def install_model(
        self,
        from_code: str,
        to_code: str,
        *,
        spec: ModelSpec | None = None,
        progress: Callable[[InstallProgress], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ModelStatus:
        from_code = str(from_code or "").strip().lower()
        to_code = str(to_code or "").strip().lower()
        selected = self._spec_for(from_code, to_code, spec)
        report = progress or (lambda _p: None)

        def check_cancel() -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise ModelOperationCancelled("Model installation was cancelled.")

        current = self.status(from_code, to_code)
        if current.status == MODEL_INSTALLED:
            report(
                InstallProgress(
                    from_code, to_code, STAGE_DONE, selected.download_bytes, selected.download_bytes
                )
            )
            return current

        check_cancel()
        self._ensure_dirs()
        part_path = self._downloads_dir / f"{selected.filename}.part"
        zip_path = self._downloads_dir / selected.filename
        staging_dir: Path | None = None
        installed_ok = False
        report(
            InstallProgress(
                from_code, to_code, STAGE_CONNECTING, 0, selected.download_bytes
            )
        )
        try:
            total = self._download_archive(
                selected, part_path, report, cancel_event, check_cancel
            )
            check_cancel()
            report(
                InstallProgress(
                    from_code, to_code, STAGE_VERIFYING, total, total
                )
            )
            staging_dir, package_source = self._stage_archive(
                part_path, selected, cancel_event, check_cancel
            )
            check_cancel()

            with self._lock:
                check_cancel()
                # Replace any broken/older directory for the same direction.
                for old_dir in self._matching_dirs(from_code, to_code):
                    self._remove_dir_locked(old_dir)
                final_dir = self._packages_dir / selected.dir_name
                if final_dir.exists():
                    self._remove_dir_locked(final_dir)
                shutil.move(str(package_source), str(final_dir))
                self._clear_argos_caches(collect=True)
                installed_ok = True
                self._unlink_quietly(part_path)
                self._unlink_quietly(zip_path)
                if staging_dir is not None:
                    shutil.rmtree(staging_dir, ignore_errors=True)
                    staging_dir = None
                status = self.status(from_code, to_code)
            report(
                InstallProgress(
                    from_code, to_code, STAGE_DONE, total, total
                )
            )
            return status
        except ModelOperationCancelled:
            raise
        except ModelOperationError:
            raise
        except Exception as exc:
            raise ModelOperationError(
                "The offline model could not be installed. Please check free disk "
                "space and try again."
            ) from exc
        finally:
            if not installed_ok:
                self._unlink_quietly(part_path)
                self._unlink_quietly(zip_path)
            if staging_dir is not None:
                shutil.rmtree(staging_dir, ignore_errors=True)

    def _download_archive(
        self,
        spec: ModelSpec,
        part_path: Path,
        report: Callable[[InstallProgress], None],
        cancel_event: threading.Event | None,
        check_cancel: Callable[[], None],
    ) -> int:
        self._unlink_quietly(part_path)
        request = urllib.request.Request(
            spec.url, headers={"User-Agent": "ArgosTranslate"}
        )
        downloaded = 0
        total = spec.download_bytes
        last_reported = -1
        last_time = 0.0

        def progress_update(done: int, size: int, *, force: bool = False) -> None:
            nonlocal last_reported, last_time
            now = time.monotonic()
            step = max(1, size // 100) if size > 0 else 512 * 1024
            if (
                force
                or last_reported < 0
                or done - last_reported >= step
                or (now - last_time) >= 0.2
            ):
                report(
                    InstallProgress(
                        spec.from_code,
                        spec.to_code,
                        STAGE_DOWNLOADING,
                        done,
                        size,
                    )
                )
                last_reported = done
                last_time = now

        try:
            with self._opener(request, timeout=_HTTP_TIMEOUT_S) as response:
                headers = getattr(response, "headers", None)
                header_total = 0
                if headers is not None:
                    try:
                        header_total = int(headers.get("Content-Length") or 0)
                    except Exception:
                        header_total = 0
                if header_total > 0:
                    total = header_total
                progress_update(0, total, force=True)
                with open(part_path, "wb") as handle:
                    while True:
                        check_cancel()
                        chunk = response.read(_DOWNLOAD_CHUNK)
                        if not chunk:
                            break
                        handle.write(chunk)
                        downloaded += len(chunk)
                        progress_update(downloaded, total)
                        if cancel_event is not None and cancel_event.is_set():
                            check_cancel()
            check_cancel()
        except ModelOperationCancelled:
            self._unlink_quietly(part_path)
            raise
        except Exception as exc:
            self._unlink_quietly(part_path)
            logger.warning("Model download failed: %s", exc)
            raise ModelOperationError(
                "Could not download the offline translation model. Check your "
                "internet connection and try again."
            ) from exc

        if downloaded <= 0:
            self._unlink_quietly(part_path)
            raise ModelOperationError(
                "The offline translation model download was empty. Check your "
                "internet connection and try again."
            )
        if total > 0 and downloaded < total:
            # Some servers omit a trustworthy Content-Length; only treat a
            # short read as fatal when it matches the pinned spec size.
            if total == spec.download_bytes:
                self._unlink_quietly(part_path)
                raise ModelOperationError(
                    "The offline translation model download was incomplete. "
                    "Check your internet connection and try again."
                )
        return downloaded

    def _stage_archive(
        self,
        archive_path: Path,
        spec: ModelSpec,
        cancel_event: threading.Event | None,
        check_cancel: Callable[[], None],
    ) -> tuple[Path, Path]:
        self._staging_root.mkdir(parents=True, exist_ok=True)
        staging_dir = Path(
            tempfile.mkdtemp(prefix=f"{spec.key}-", dir=str(self._staging_root))
        )
        try:
            if not zipfile.is_zipfile(archive_path):
                raise ModelOperationError(
                    "The downloaded file is not a valid offline translation model archive."
                )
            try:
                with zipfile.ZipFile(archive_path, "r") as archive:
                    infos = archive.infolist()
                    declared_size = sum(max(0, info.file_size) for info in infos)
                    if declared_size > _MAX_EXTRACTED_BYTES:
                        raise ModelOperationError(
                            "The downloaded model archive is larger than expected."
                        )
                    root_resolved = staging_dir.resolve()
                    for info in infos:
                        check_cancel()
                        if info.is_dir():
                            continue
                        # Refuse symlink entries.
                        mode = (info.external_attr >> 16) & 0o170000
                        if mode == 0o120000:
                            raise ModelOperationError(
                                "The downloaded model archive contains an unsafe entry."
                            )
                        parts = _safe_member_parts(info.filename)
                        target = (staging_dir / Path(*parts)).resolve()
                        if target != root_resolved and root_resolved not in target.parents:
                            raise ModelOperationError(
                                "The downloaded model archive contains an unsafe path."
                            )
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with archive.open(info, "r") as source, open(target, "wb") as dest:
                            while True:
                                check_cancel()
                                chunk = source.read(1024 * 1024)
                                if not chunk:
                                    break
                                dest.write(chunk)
            except ModelOperationError:
                raise
            except ModelOperationCancelled:
                raise
            except Exception as exc:
                raise ModelOperationError(
                    "The downloaded offline model archive is damaged. Try downloading it again."
                ) from exc

            check_cancel()
            # The official archives contain one top-level package folder.
            entries = list(staging_dir.iterdir())
            if len(entries) == 1 and entries[0].is_dir():
                package_source = entries[0]
            elif (staging_dir / "metadata.json").is_file():
                package_source = staging_dir
            else:
                raise ModelOperationError(
                    "The downloaded offline model archive has an unexpected layout."
                )

            info = _inspect_package_dir(package_source, expected_pair=(spec.from_code, spec.to_code))
            if info is None:
                raise ModelOperationError(
                    "The downloaded file is not the expected offline translation model."
                )
            if not _package_is_complete(package_source):
                raise ModelOperationError(
                    "The downloaded offline model archive is incomplete."
                )
            return staging_dir, package_source
        except Exception:
            shutil.rmtree(staging_dir, ignore_errors=True)
            raise

    # ---------------------------------------------------------------- remove
    def remove_model(self, from_code: str, to_code: str) -> ModelStatus:
        from_code = str(from_code or "").strip().lower()
        to_code = str(to_code or "").strip().lower()
        self._validate_pair(from_code, to_code)
        spec = self._specs_by_pair.get((from_code, to_code))
        with self._lock:
            dirs = self._matching_dirs(from_code, to_code)
            # Also remove a directory with the canonical name that lost its
            # metadata during a failed install/remove.
            canonical = self._packages_dir / (
                spec.dir_name if spec is not None else f"translate-{from_code}_{to_code}"
            )
            if canonical.is_dir() and canonical not in dirs:
                dirs.append(canonical)
            for directory in dirs:
                self._remove_dir_locked(directory)
            prefix = f"translate-{from_code}_{to_code}-"
            try:
                for artifact in self._downloads_dir.glob(f"{prefix}*.argosmodel*"):
                    self._unlink_quietly(artifact)
            except OSError:
                pass
            self._clear_argos_caches(collect=True)
            return self.status(from_code, to_code)

    def _remove_dir_locked(self, directory: Path) -> None:
        self._clear_argos_caches(collect=True)
        last_error: Exception | None = None
        for attempt in range(6):
            if not directory.exists():
                return
            try:
                shutil.rmtree(directory)
                return
            except OSError as exc:
                last_error = exc
                self._clear_argos_caches(collect=True)
                time.sleep(0.15 * (attempt + 1))
        raise ModelOperationError(
            "Could not remove the offline model because its files are in use. "
            "Wait for any translation or speech to finish, then try again."
        ) from last_error

    @staticmethod
    def _unlink_quietly(path: Path) -> None:
        try:
            Path(path).unlink(missing_ok=True)
        except Exception:
            pass


__all__ = [
    "ArgosTranslator",
    "InstallProgress",
    "MODEL_BROKEN",
    "MODEL_INSTALLED",
    "MODEL_MISSING",
    "MODEL_SPECS",
    "ModelSpec",
    "ModelStatus",
    "STAGE_CONNECTING",
    "STAGE_DONE",
    "STAGE_DOWNLOADING",
    "STAGE_INSTALLING",
    "STAGE_VERIFYING",
    "TranslatorBackend",
    "get_model_spec",
]

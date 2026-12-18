"""Lazy Argos package-index catalog with an offline-safe local cache.

The index is fetched only when the user opens/refreshes the catalog. Nothing in
this module imports ``argostranslate`` or starts a background thread at import
time. The cached index is a small JSON file under ``<data_dir>/translation`` and
is used when the network is unavailable; the pinned en↔ja model metadata stays
available even when no cache exists.

Argos' index has no size field, so package sizes are discovered with bounded,
individually cached HTTP HEAD requests. Size discovery is best-effort: a failed
HEAD leaves the size unknown instead of failing the whole catalog.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from .errors import ModelOperationCancelled, TranslationError
from .language_detector import pair_key, pair_label
from .translator import MODEL_SPECS, ModelSpec

logger = logging.getLogger(__name__)

DEFAULT_INDEX_URL = (
    "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"
)
_HTTP_TIMEOUT_S = 12.0
_CACHE_VERSION = 1
_MAX_SIZE_REQUESTS = 120
_CODE_RE = re.compile(r"^[A-Za-z]{2,10}(?:[-_][A-Za-z0-9]{1,10})*$")


class CatalogError(TranslationError):
    """Raised when the package index cannot be fetched or understood."""


@dataclass(frozen=True)
class CatalogPackage:
    """One downloadable translation direction from the Argos package index."""

    from_code: str
    to_code: str
    from_name: str
    to_name: str
    version: str
    url: str
    download_bytes: int = 0
    argos_version: str = ""
    code: str = ""
    pinned: bool = False

    @property
    def key(self) -> str:
        return pair_key(self.from_code, self.to_code)

    @property
    def direction_label(self) -> str:
        return pair_label(self.from_code, self.to_code)

    @property
    def names_label(self) -> str:
        return f"{self.from_name} → {self.to_name}"

    @property
    def dir_name(self) -> str:
        return f"translate-{self.from_code}_{self.to_code}"

    @property
    def filename(self) -> str:
        version = self.version.replace(".", "_")
        return f"translate-{self.from_code}_{self.to_code}-{version}.argosmodel"

    def to_spec(self) -> ModelSpec:
        """Convert a catalog entry to the spec used by the staged installer."""
        if not self.url.startswith(("https://", "http://")):
            raise CatalogError("This package has no usable download link.")
        return ModelSpec(
            from_code=self.from_code,
            to_code=self.to_code,
            version=self.version,
            url=self.url,
            download_bytes=max(0, int(self.download_bytes or 0)),
        )


@dataclass(frozen=True)
class CatalogSnapshot:
    """Result of a catalog load, including its offline/cache state."""

    packages: tuple[CatalogPackage, ...] = ()
    cached: bool = False
    fetched_at: str = ""
    message: str = ""
    offline: bool = False

    def find(self, from_code: str, to_code: str) -> CatalogPackage | None:
        for package in self.packages:
            if package.from_code == from_code and package.to_code == to_code:
                return package
        return None

    def languages(self) -> tuple[tuple[str, str], ...]:
        result: dict[str, str] = {}
        for package in self.packages:
            for code, name in (
                (package.from_code, package.from_name),
                (package.to_code, package.to_name),
            ):
                if code and code not in result:
                    result[code] = name or code
        return tuple(sorted(result.items(), key=lambda item: (item[1].casefold(), item[0])))

    def pairs(self) -> tuple[tuple[str, str], ...]:
        result: list[tuple[str, str]] = []
        for package in self.packages:
            pair = (package.from_code, package.to_code)
            if pair not in result:
                result.append(pair)
        return tuple(result)


def _pinned_packages() -> tuple[CatalogPackage, ...]:
    names = {"en": ("English", "English"), "ja": ("Japanese", "日本語")}
    result: list[CatalogPackage] = []
    for spec in MODEL_SPECS:
        from_name, to_name = names.get(spec.from_code, (spec.from_code, spec.from_code))
        _to_name_fallback, to_name = names.get(
            spec.to_code, (spec.to_code, spec.to_code)
        )
        result.append(
            CatalogPackage(
                from_code=spec.from_code,
                to_code=spec.to_code,
                from_name=from_name,
                to_name=to_name,
                version=spec.version,
                url=spec.url,
                download_bytes=spec.download_bytes,
                argos_version="1.8",
                code=f"translate-{spec.from_code}_{spec.to_code}",
                pinned=True,
            )
        )
    return tuple(result)


def _version_key(version: str) -> tuple[int, ...]:
    parts: list[int] = []
    for piece in re.findall(r"\d+", str(version or "")):
        parts.append(int(piece))
    return tuple(parts) or (0,)


class PackageCatalog:
    """Fetches, parses and caches the official Argos package index."""

    def __init__(
        self,
        translation_dir: str | Path,
        *,
        index_url: str = DEFAULT_INDEX_URL,
        opener: Callable[..., Any] | None = None,
        head_opener: Callable[..., Any] | None = None,
    ) -> None:
        self._root = Path(translation_dir)
        self._catalog_dir = self._root / "catalog"
        self._cache_file = self._catalog_dir / "index.json"
        self._sizes_file = self._catalog_dir / "sizes.json"
        self._index_url = index_url
        self._opener = opener or urllib.request.urlopen
        self._head_opener = head_opener or self._opener
        self._lock = threading.RLock()
        self._catalog_dir.mkdir(parents=True, exist_ok=True)

    @property
    def cache_file(self) -> Path:
        return self._cache_file

    @property
    def index_url(self) -> str:
        return self._index_url

    def pinned_packages(self) -> tuple[CatalogPackage, ...]:
        """Built-in en↔ja entries, usable with no index and no network."""
        return _pinned_packages()

    def cached_snapshot(self) -> CatalogSnapshot:
        """Read the cache without network access (safe on the GUI thread)."""
        with self._lock:
            cached = self._read_cache()
        if cached is None:
            return self._offline_snapshot()
        return CatalogSnapshot(
            packages=self._merge_pinned(cached[0]),
            cached=True,
            fetched_at=cached[1],
            message="Showing the saved package list. Refresh to check for updates.",
        )

    def load(
        self,
        *,
        refresh: bool = False,
        cancel_event: threading.Event | None = None,
        fetch_sizes: bool = True,
        max_size_workers: int = 6,
    ) -> CatalogSnapshot:
        """Load the catalog; only ``refresh=True`` may touch the network.

        A failed refresh falls back to the cached index, or to the pinned en↔ja
        entries when no cache exists. Cancellation is cooperative.
        """
        with self._lock:
            cached = self._read_cache()
            if not refresh and cached is not None:
                return CatalogSnapshot(
                    packages=self._merge_pinned(cached[0]),
                    cached=True,
                    fetched_at=cached[1],
                    message="Showing the saved package list. Refresh to check for updates.",
                )
            try:
                raw = self._fetch_index(cancel_event)
                packages = self._parse_index(raw)
            except ModelOperationCancelled:
                raise
            except Exception as exc:
                logger.warning("Argos catalog refresh failed: %s", type(exc).__name__)
                if cached is not None:
                    return CatalogSnapshot(
                        packages=self._merge_pinned(cached[0]),
                        cached=True,
                        fetched_at=cached[1],
                        message="Could not refresh the catalog. Showing the saved list.",
                        offline=True,
                    )
                return self._offline_snapshot()
            if not packages:
                if cached is not None:
                    return CatalogSnapshot(
                        packages=self._merge_pinned(cached[0]),
                        cached=True,
                        fetched_at=cached[1],
                        message="The catalog returned no packages. Showing the saved list.",
                        offline=True,
                    )
                return self._offline_snapshot()
            if cancel_event is not None and cancel_event.is_set():
                raise ModelOperationCancelled("Catalog refresh was cancelled.")
            fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self._write_cache(packages, fetched_at)
            if fetch_sizes:
                packages = self._fill_sizes(packages, cancel_event, max_size_workers)
            return CatalogSnapshot(
                packages=self._merge_pinned(packages),
                cached=False,
                fetched_at=fetched_at,
                message=f"{len(packages)} translation packages available.",
            )

    def find(self, from_code: str, to_code: str) -> CatalogPackage | None:
        return self.cached_snapshot().find(from_code, to_code)

    def snapshot(self) -> CatalogSnapshot:
        return self.cached_snapshot()

    # ----------------------------------------------------------- index/cache
    def _fetch_index(self, cancel_event: threading.Event | None) -> bytes:
        if cancel_event is not None and cancel_event.is_set():
            raise ModelOperationCancelled("Catalog refresh was cancelled.")
        request = urllib.request.Request(
            self._index_url, headers={"User-Agent": "ArgosTranslate"}
        )
        with self._opener(request, timeout=_HTTP_TIMEOUT_S) as response:
            chunks: list[bytes] = []
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise ModelOperationCancelled("Catalog refresh was cancelled.")
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                chunks.append(chunk)
        raw = b"".join(chunks)
        if not raw:
            raise CatalogError("The package index response was empty.")
        return raw

    def _parse_index(self, raw: bytes) -> tuple[CatalogPackage, ...]:
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception as exc:
            raise CatalogError("The package index could not be read.") from exc
        if not isinstance(payload, list):
            raise CatalogError("The package index has an unexpected format.")

        best: dict[tuple[str, str], CatalogPackage] = {}
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            if str(entry.get("type") or "translate") != "translate":
                continue
            from_code = self._clean_code(entry.get("from_code"))
            to_code = self._clean_code(entry.get("to_code"))
            if not from_code or not to_code or from_code == to_code:
                continue
            url, size = self._link_info(entry.get("links"))
            if not url:
                continue
            package = CatalogPackage(
                from_code=from_code,
                to_code=to_code,
                from_name=str(entry.get("from_name") or from_code),
                to_name=str(entry.get("to_name") or to_code),
                version=str(entry.get("package_version") or ""),
                url=url,
                download_bytes=size,
                argos_version=str(entry.get("argos_version") or ""),
                code=str(entry.get("code") or f"translate-{from_code}_{to_code}"),
            )
            key = (from_code, to_code)
            current = best.get(key)
            if current is None or _version_key(package.version) > _version_key(
                current.version
            ):
                best[key] = package
        return tuple(best.values())

    @staticmethod
    def _clean_code(value: Any) -> str:
        code = str(value or "").strip().lower()
        return code if _CODE_RE.match(code) else ""

    @staticmethod
    def _link_info(links: Any) -> tuple[str, int]:
        if isinstance(links, str):
            links = [links]
        if not isinstance(links, (list, tuple)):
            return "", 0
        fallback = ""
        for link in links:
            url = ""
            size = 0
            if isinstance(link, str):
                url = link
            elif isinstance(link, dict):
                url = str(link.get("url") or "")
                raw_size = link.get("file_size") or link.get("size") or 0
                try:
                    size = max(0, int(raw_size))
                except (TypeError, ValueError):
                    size = 0
            if not url:
                continue
            if url.startswith("https://"):
                return url, size
            if url.startswith("http://") and not fallback:
                fallback = url
        return fallback, 0

    def _write_cache(self, packages: Iterable[CatalogPackage], fetched_at: str) -> None:
        payload = {
            "version": _CACHE_VERSION,
            "fetched_at": fetched_at,
            "packages": [asdict(package) for package in packages],
        }
        temp = self._cache_file.with_suffix(".json.tmp")
        try:
            temp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, self._cache_file)
        finally:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass

    def _read_cache(self) -> tuple[tuple[CatalogPackage, ...], str] | None:
        if not self._cache_file.is_file():
            return None
        try:
            payload = json.loads(self._cache_file.read_text(encoding="utf-8"))
            if int(payload.get("version", 0)) != _CACHE_VERSION:
                return None
            entries = payload.get("packages")
            if not isinstance(entries, list):
                return None
            sizes = self._read_sizes()
            packages: list[CatalogPackage] = []
            for item in entries:
                if not isinstance(item, dict):
                    continue
                from_code = self._clean_code(item.get("from_code"))
                to_code = self._clean_code(item.get("to_code"))
                url = str(item.get("url") or "")
                if not from_code or not to_code or not url:
                    continue
                try:
                    size = max(0, int(item.get("download_bytes") or 0))
                except (TypeError, ValueError):
                    size = 0
                if size <= 0:
                    size = sizes.get(url, 0)
                packages.append(
                    CatalogPackage(
                        from_code=from_code,
                        to_code=to_code,
                        from_name=str(item.get("from_name") or from_code),
                        to_name=str(item.get("to_name") or to_code),
                        version=str(item.get("package_version") or item.get("version") or ""),
                        url=url,
                        download_bytes=size,
                        argos_version=str(item.get("argos_version") or ""),
                        code=str(item.get("code") or ""),
                        pinned=bool(item.get("pinned")),
                    )
                )
            if not packages:
                return None
            return tuple(packages), str(payload.get("fetched_at") or "")
        except Exception:
            logger.debug("Could not read Argos catalog cache", exc_info=True)
            return None

    def _read_sizes(self) -> dict[str, int]:
        if not self._sizes_file.is_file():
            return {}
        try:
            payload = json.loads(self._sizes_file.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                return {}
            return {
                str(url): max(0, int(size))
                for url, size in payload.items()
                if isinstance(url, str)
            }
        except Exception:
            return {}

    def _write_sizes(self, sizes: dict[str, int]) -> None:
        temp = self._sizes_file.with_suffix(".json.tmp")
        try:
            temp.write_text(json.dumps(sizes, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, self._sizes_file)
        except OSError:
            logger.debug("Could not save Argos package sizes", exc_info=True)
        finally:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass

    # ------------------------------------------------------------ sizes
    def _fill_sizes(
        self,
        packages: tuple[CatalogPackage, ...],
        cancel_event: threading.Event | None,
        max_workers: int,
    ) -> tuple[CatalogPackage, ...]:
        sizes = self._read_sizes()
        pending = [
            package
            for package in packages
            if package.download_bytes <= 0
            and package.url.startswith(("https://", "http://"))
        ][:_MAX_SIZE_REQUESTS]
        if not pending:
            return packages
        workers = max(1, min(16, int(max_workers or 1)))

        def probe(package: CatalogPackage) -> tuple[str, int]:
            if cancel_event is not None and cancel_event.is_set():
                return package.url, 0
            request = urllib.request.Request(
                package.url,
                method="HEAD",
                headers={"User-Agent": "ArgosTranslate"},
            )
            with self._head_opener(request, timeout=_HTTP_TIMEOUT_S) as response:
                headers = getattr(response, "headers", None)
                raw_size = headers.get("Content-Length") if headers is not None else 0
                return package.url, max(0, int(raw_size or 0))

        with ThreadPoolExecutor(
            max_workers=workers, thread_name_prefix="argos-size"
        ) as executor:
            futures = {executor.submit(probe, package): package for package in pending}
            for future in as_completed(futures):
                if cancel_event is not None and cancel_event.is_set():
                    break
                try:
                    url, size = future.result()
                except Exception:
                    continue
                if size > 0:
                    sizes[url] = size
        self._write_sizes(sizes)
        return tuple(
            replace(package, download_bytes=sizes.get(package.url, package.download_bytes))
            for package in packages
        )

    # ------------------------------------------------------------ helpers
    def _merge_pinned(self, packages: Iterable[CatalogPackage]) -> tuple[CatalogPackage, ...]:
        pinned = self.pinned_packages()
        pinned_keys = {(item.from_code, item.to_code) for item in pinned}
        extras = [item for item in packages if (item.from_code, item.to_code) not in pinned_keys]
        extras.sort(key=lambda item: (item.from_name.casefold(), item.to_name.casefold()))
        return pinned + tuple(extras)

    def _offline_snapshot(self) -> CatalogSnapshot:
        return CatalogSnapshot(
            packages=self.pinned_packages(),
            cached=True,
            message=(
                "Could not reach the model catalog. Showing built-in English ↔ "
                "Japanese models; refresh when online to browse more languages."
            ),
            offline=True,
        )


__all__ = [
    "DEFAULT_INDEX_URL",
    "CatalogError",
    "CatalogPackage",
    "CatalogSnapshot",
    "PackageCatalog",
]

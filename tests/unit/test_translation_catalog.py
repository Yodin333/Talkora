from __future__ import annotations

import io
import json
import threading
from pathlib import Path

import pytest

from app.translation.catalog import PackageCatalog
from app.translation.translator import (
    MODEL_INSTALLED,
    MODEL_MISSING,
    ArgosTranslator,
    InstallProgress,
    ModelSpec,
)


class _Resp:
    def __init__(self, payload: bytes, headers: dict[str, str] | None = None):
        self._bio = io.BytesIO(payload)
        self.headers = headers or {}

    def read(self, n=-1):
        return self._bio.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _index_payload() -> bytes:
    return json.dumps([
        {
            "package_version": "1.9",
            "argos_version": "1.9.0",
            "from_code": "sq",
            "from_name": "Albanian",
            "to_code": "en",
            "to_name": "English",
            "links": ["https://example.test/sq_en.argosmodel"],
            "code": "translate-sq_en",
            "type": "translate",
        },
        {
            "package_version": "1.0",
            "argos_version": "1.0",
            "from_code": "en",
            "from_name": "English",
            "to_code": "ja",
            "to_name": "Japanese",
            "links": ["https://example.test/en_ja.argosmodel"],
            "code": "translate-en_ja",
            "type": "translate",
        },
    ]).encode("utf-8")


def test_catalog_refresh_caches_and_falls_back_offline(tmp_path: Path):
    payload = _index_payload()
    calls = {"index": 0, "head": 0}

    def opener(req, timeout=0):
        calls["index"] += 1
        return _Resp(payload)

    def head_opener(req, timeout=0):
        calls["head"] += 1
        url = req.full_url
        size = b"12345" if url.endswith("sq_en.argosmodel") else b"999"
        return _Resp(b"", {"Content-Length": size.decode()})

    catalog = PackageCatalog(
        tmp_path / "translation",
        index_url="https://example.test/index.json",
        opener=opener,
        head_opener=head_opener,
    )

    snap = catalog.load(refresh=True)
    assert not snap.offline
    assert calls["index"] == 1
    assert (tmp_path / "translation" / "catalog" / "index.json").is_file()
    sq_en = snap.find("sq", "en")
    assert sq_en is not None
    assert sq_en.download_bytes == 12345
    # pinned en_ja stays present
    assert snap.find("en", "ja") is not None

    # Offline refresh falls back to cache.
    def fail_opener(req, timeout=0):
        raise OSError("offline")

    catalog._opener = fail_opener
    snap2 = catalog.load(refresh=True)
    assert snap2.cached is True
    assert snap2.offline is True
    assert snap2.find("sq", "en") is not None
    assert snap2.find("en", "ja") is not None


def test_catalog_offline_without_cache_returns_pinned_fallback(tmp_path: Path):
    def fail_opener(req, timeout=0):
        raise OSError("offline")

    catalog = PackageCatalog(
        tmp_path / "translation",
        index_url="https://example.test/index.json",
        opener=fail_opener,
        head_opener=fail_opener,
    )
    snap = catalog.load(refresh=True)
    assert snap.offline is True
    assert snap.cached is True
    assert {(p.from_code, p.to_code) for p in snap.packages} >= {("en", "ja"), ("ja", "en")}


def test_translator_installs_catalog_spec_and_translates(tmp_path: Path):
    # Build a minimal valid Argos package archive.
    buf = io.BytesIO()
    import zipfile

    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("translate-sq_en/metadata.json", json.dumps({
            "package_version": "1.0", "argos_version": "1.9", "from_code": "sq",
            "from_name": "Albanian", "to_code": "en", "to_name": "English", "type": "translate",
        }))
        z.writestr("translate-sq_en/model/model.bin", b"m")
        z.writestr("translate-sq_en/sentencepiece.model", b"s")
        z.writestr("translate-sq_en/stanza/processor.json", b"{}")
    payload = buf.getvalue()

    def opener(req, timeout=0):
        return _Resp(payload, {"Content-Length": str(len(payload))})

    tr = ArgosTranslator(tmp_path / "translation", opener=opener)
    spec = ModelSpec(
        from_code="sq", to_code="en", version="1.0",
        url="https://example.test/sq_en.argosmodel", download_bytes=len(payload),
    )
    progress = []
    status = tr.install_model("sq", "en", spec=spec, progress=progress.append)
    assert status.status == MODEL_INSTALLED
    assert ("sq", "en") in tr.installed_pairs()
    assert any("en" == c for c in tr.known_codes())

    # fake argos translate backend
    tr._argos_ready = True
    tr._argos_translate = type("T", (), {"translate": staticmethod(lambda text, f, t: f"{f}-{t}:{text}")})()
    assert tr.translate("pershendetje", "sq", "en") == "sq-en:pershendetje"

    removed = tr.remove_model("sq", "en")
    assert removed.status == MODEL_MISSING

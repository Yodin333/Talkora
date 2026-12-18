from __future__ import annotations

import io
import json
import time
from pathlib import Path

from app.translation.catalog import PackageCatalog
from app.translation.translation_manager import CatalogChanged, ModelOperationFinished, TranslationManager
from app.translation.translator import ArgosTranslator, ModelSpec


class _Resp:
    def __init__(self, payload: bytes, headers=None):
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
        {"package_version":"1.0","argos_version":"1.9","from_code":"sq","from_name":"Albanian","to_code":"en","to_name":"English","links":["https://example.test/sq_en.argosmodel"],"code":"translate-sq_en","type":"translate"}
    ]).encode("utf-8")


def _argosmodel() -> bytes:
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("translate-sq_en/metadata.json", json.dumps({
            "package_version":"1.0","argos_version":"1.9","from_code":"sq","from_name":"Albanian","to_code":"en","to_name":"English","type":"translate"}))
        z.writestr("translate-sq_en/model/model.bin", b"m")
        z.writestr("translate-sq_en/sentencepiece.model", b"s")
        z.writestr("translate-sq_en/stanza/processor.json", b"{}")
    return buf.getvalue()


class FakeAudio:
    def is_playing(self):
        return False
    def stop_playback(self):
        return None
    def play_file(self, path):
        return None


class FakeTTS:
    def synthesize(self, *a, **k):
        raise AssertionError("not used")


def test_manager_refresh_catalog_and_install_catalog_package(tmp_path: Path):
    idx = _index_payload()
    pkg = _argosmodel()

    def opener(req, timeout=0):
        url = req.full_url
        if url.endswith("index.json"):
            return _Resp(idx)
        return _Resp(pkg, {"Content-Length": str(len(pkg))})

    def head(req, timeout=0):
        return _Resp(b"", {"Content-Length": str(len(pkg))})

    catalog = PackageCatalog(tmp_path / "translation", index_url="https://example.test/index.json", opener=opener, head_opener=head)
    translator = ArgosTranslator(tmp_path / "translation", opener=opener)
    manager = TranslationManager(translator=translator, audio=FakeAudio(), tts=FakeTTS(), catalog=catalog)
    events = []
    manager.add_listener(events.append)
    try:
        manager.refresh_catalog()
        deadline = time.time() + 5
        while time.time() < deadline and not any(isinstance(e, CatalogChanged) for e in events):
            time.sleep(0.02)
        assert any(isinstance(e, CatalogChanged) for e in events)
        snap = manager.catalog_snapshot()
        assert snap is not None
        assert snap.find("sq", "en") is not None

        manager.install_model("sq", "en", snap.find("sq", "en"))
        deadline = time.time() + 10
        while time.time() < deadline and not any(isinstance(e, ModelOperationFinished) and e.action == "install" for e in events):
            time.sleep(0.02)
        finished = [e for e in events if isinstance(e, ModelOperationFinished) and e.action == "install"][-1]
        assert finished.ok is True
        statuses = { (s.from_code, s.to_code): s.status for s in manager.model_statuses() }
        assert statuses.get(("sq", "en")) == "installed"
    finally:
        manager.shutdown()

"""Unit tests for the Argos translator wrapper and offline model management.

Argos Translate itself is never imported or called here: downloads use an
injectable fake opener and archives are real (small) ZIP files built in memory.
"""

from __future__ import annotations

import io
import json
import sys
import threading
import zipfile
from pathlib import Path

import pytest

from app.translation.errors import (
    ModelNotInstalledError,
    ModelOperationCancelled,
    ModelOperationError,
    TranslationFailedError,
    UnsupportedLanguageError,
)
from app.translation.language_detector import SUPPORTED_PAIRS
from app.translation.translator import (
    MODEL_BROKEN,
    MODEL_INSTALLED,
    MODEL_MISSING,
    MODEL_SPECS,
    STAGE_CONNECTING,
    STAGE_DONE,
    STAGE_DOWNLOADING,
    STAGE_VERIFYING,
    ArgosTranslator,
    InstallProgress,
    ModelSpec,
    ModelStatus,
    _ensure_offline_stanza,
    get_model_spec,
)


# ------------------------------------------------------------------- helpers
def package_entries(
    folder: str = "translate-en_ja",
    *,
    from_code: str = "en",
    to_code: str = "ja",
    version: str = "1.1",
    include_tokenizer: bool = True,
    include_model: bool = True,
    include_stanza: bool = True,
    extra: dict[str, bytes] | None = None,
) -> dict[str, bytes]:
    entries: dict[str, bytes] = {
        f"{folder}/metadata.json": json.dumps(
            {
                "from_code": from_code,
                "to_code": to_code,
                "package_version": version,
                "type": "translate",
            }
        ).encode("utf-8")
    }
    if include_tokenizer:
        entries[f"{folder}/sentencepiece.model"] = b"spm-data"
    if include_model:
        entries[f"{folder}/model/model.bin"] = b"model-data"
    if include_stanza:
        entries[f"{folder}/stanza/tokenize.pt"] = b"stanza-data"
    if extra:
        entries.update(extra)
    return entries


def make_zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def make_spec(
    payload: bytes,
    *,
    from_code: str = "en",
    to_code: str = "ja",
    version: str = "1.0",
    filename: str | None = None,
) -> ModelSpec:
    return ModelSpec(
        from_code=from_code,
        to_code=to_code,
        version=version,
        url=f"https://example.invalid/{filename or f'{from_code}_{to_code}.argosmodel'}",
        download_bytes=len(payload),
    )


class FakeResponse:
    def __init__(self, data: bytes, headers: dict[str, str] | None = None) -> None:
        self._data = data
        self._pos = 0
        self._headers = (
            headers if headers is not None else {"Content-Length": str(len(data))}
        )
        self.headers = self._headers
        self.reads = 0

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *exc) -> bool:
        return False

    def read(self, size: int = -1) -> bytes:
        self.reads += 1
        if self._pos >= len(self._data):
            return b""
        if size is None or size < 0:
            size = len(self._data) - self._pos
        chunk = self._data[self._pos : self._pos + size]
        self._pos += len(chunk)
        return chunk


class FakeOpener:
    def __init__(
        self,
        payload: bytes = b"",
        *,
        error: Exception | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.payload = payload
        self.error = error
        self.headers = headers
        self.requests: list[tuple] = []
        self.responses: list[FakeResponse] = []

    def __call__(self, request, timeout: float = 30.0):
        self.requests.append((request, timeout))
        if self.error is not None:
            raise self.error
        response = FakeResponse(self.payload, headers=self.headers)
        self.responses.append(response)
        return response


def write_complete_package(
    packages_dir: Path,
    *,
    folder: str = "translate-en_ja",
    from_code: str = "en",
    to_code: str = "ja",
    version: str = "1.1",
) -> Path:
    target = packages_dir / folder
    target.mkdir(parents=True, exist_ok=True)
    for relative, data in package_entries(
        folder="", from_code=from_code, to_code=to_code, version=version
    ).items():
        relative = relative.lstrip("/")
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return target


def write_broken_package(
    packages_dir: Path,
    *,
    folder: str = "translate-en_ja",
    from_code: str = "en",
    to_code: str = "ja",
) -> Path:
    target = packages_dir / folder
    target.mkdir(parents=True, exist_ok=True)
    (target / "metadata.json").write_text(
        json.dumps(
            {
                "from_code": from_code,
                "to_code": to_code,
                "package_version": "1.1",
                "type": "translate",
            }
        ),
        encoding="utf-8",
    )
    (target / "sentencepiece.model").write_bytes(b"spm")
    (target / "junk.txt").write_bytes(b"junk")
    return target


# ------------------------------------------------------------------- basics
def test_default_model_specs_are_pinned():
    assert [spec.key for spec in MODEL_SPECS] == ["en_ja", "ja_en"]
    en_ja = get_model_spec("en", "ja")
    assert en_ja is not None
    assert en_ja.version == "1.1"
    assert en_ja.url == "https://argos-net.com/v1/translate-en_ja-1_1.argosmodel"
    assert en_ja.download_bytes == 120_470_284
    ja_en = get_model_spec("ja", "en")
    assert ja_en is not None
    assert ja_en.url == "https://argos-net.com/v1/translate-ja_en-1_1.argosmodel"
    assert ja_en.download_bytes == 117_155_716
    assert get_model_spec("en", "en") is None


def test_status_never_imports_argos(tmp_path):
    had_argos = "argostranslate" in sys.modules
    translator = ArgosTranslator(tmp_path / "translation")
    statuses = translator.statuses()
    assert [s.from_code + s.to_code for s in statuses] == ["enja", "jaen"]
    assert all(s.status == MODEL_MISSING for s in statuses)
    assert translator.status("en", "ja") == ModelStatus("en", "ja", MODEL_MISSING)
    assert translator.status("ja", "en").status == MODEL_MISSING
    assert translator.status("en", "en").status == MODEL_MISSING
    if not had_argos:
        assert "argostranslate" not in sys.modules


def test_translator_creates_data_dirs_inside_translation_dir(tmp_path):
    root = tmp_path / "translation"
    translator = ArgosTranslator(root)
    assert translator.translation_dir == root
    assert translator.packages_dir == root / "argos-data" / "argos-translate" / "packages"
    assert translator.downloads_dir == root / "argos-cache" / "argos-translate" / "downloads"
    assert (root / "argos-config" / "argos-translate").is_dir()
    assert (root / "staging").is_dir()


# ------------------------------------------------------------------ install
def test_install_downloads_verifies_and_installs(tmp_path):
    payload = make_zip(package_entries(version="1.1"))
    spec = make_spec(payload, version="1.1")
    opener = FakeOpener(payload)
    translator = ArgosTranslator(tmp_path / "translation", specs=(spec,), opener=opener)
    # Seed a broken directory to prove reinstall replaces it cleanly.
    broken = write_broken_package(translator.packages_dir)
    assert translator.status("en", "ja").status == MODEL_BROKEN

    progress: list[InstallProgress] = []
    status = translator.install_model("en", "ja", progress=progress.append)

    assert status.status == MODEL_INSTALLED
    assert status.version == "1.1"
    assert Path(status.path) == translator.packages_dir / "translate-en_ja"
    assert not broken.exists() or not (broken / "junk.txt").exists()
    assert (broken / "sentencepiece.model").is_file()
    stages = [item.stage for item in progress]
    assert stages[0] == STAGE_CONNECTING
    assert STAGE_DOWNLOADING in stages
    assert STAGE_VERIFYING in stages
    assert stages[-1] == STAGE_DONE
    assert all(item.from_code == "en" and item.to_code == "ja" for item in progress)
    downloading = [item for item in progress if item.stage == STAGE_DOWNLOADING]
    assert downloading[-1].bytes_downloaded == len(payload)
    assert downloading[-1].total_bytes == len(payload)
    # No archive copies or staging folders are left behind.
    assert list(translator.downloads_dir.iterdir()) == []
    assert list((translator.translation_dir / "staging").iterdir()) == []
    assert len(opener.requests) == 1
    request, timeout = opener.requests[0]
    assert request.full_url == spec.url
    assert timeout == 30.0
    assert any("ArgosTranslate" in str(value) for value in request.headers.values())


def test_install_of_already_installed_model_is_a_noop(tmp_path):
    payload = make_zip(package_entries())
    spec = make_spec(payload)
    opener = FakeOpener(payload)
    translator = ArgosTranslator(tmp_path / "translation", specs=(spec,), opener=opener)
    translator.install_model("en", "ja")
    assert len(opener.requests) == 1

    def fail_opener(*args, **kwargs):
        raise AssertionError("should not download again")

    translator._opener = fail_opener
    progress: list[InstallProgress] = []
    status = translator.install_model("en", "ja", progress=progress.append)
    assert status.status == MODEL_INSTALLED
    assert [(item.stage, item.bytes_downloaded) for item in progress] == [
        (STAGE_DONE, len(payload))
    ]


def test_install_rejects_unsupported_pair(tmp_path):
    translator = ArgosTranslator(tmp_path / "translation")
    with pytest.raises(UnsupportedLanguageError):
        translator.install_model("en", "en")
    with pytest.raises(UnsupportedLanguageError):
        translator.install_model("en", "fr")


def test_install_cancel_mid_download_cleans_partial_files(tmp_path):
    payload = make_zip(package_entries())
    spec = make_spec(payload)
    opener = FakeOpener(payload)
    translator = ArgosTranslator(tmp_path / "translation", specs=(spec,), opener=opener)
    cancel_event = threading.Event()

    def on_progress(item: InstallProgress) -> None:
        if item.stage == STAGE_DOWNLOADING and item.bytes_downloaded == 0:
            cancel_event.set()

    with pytest.raises(ModelOperationCancelled):
        translator.install_model(
            "en", "ja", progress=on_progress, cancel_event=cancel_event
        )
    assert translator.status("en", "ja").status == MODEL_MISSING
    assert list(translator.downloads_dir.iterdir()) == []
    assert list((translator.translation_dir / "staging").iterdir()) == []


def test_install_cancel_during_extraction_cleans_staging(tmp_path):
    payload = make_zip(package_entries())
    spec = make_spec(payload)
    opener = FakeOpener(payload)
    translator = ArgosTranslator(tmp_path / "translation", specs=(spec,), opener=opener)
    cancel_event = threading.Event()

    def on_progress(item: InstallProgress) -> None:
        if item.stage == STAGE_VERIFYING:
            cancel_event.set()

    with pytest.raises(ModelOperationCancelled):
        translator.install_model(
            "en", "ja", progress=on_progress, cancel_event=cancel_event
        )
    assert translator.status("en", "ja").status == MODEL_MISSING
    assert list(translator.downloads_dir.iterdir()) == []
    assert list((translator.translation_dir / "staging").iterdir()) == []


def test_install_network_error_is_wrapped_and_clean(tmp_path):
    payload = make_zip(package_entries())
    spec = make_spec(payload)
    opener = FakeOpener(error=OSError("network unreachable"))
    translator = ArgosTranslator(tmp_path / "translation", specs=(spec,), opener=opener)
    with pytest.raises(ModelOperationError) as excinfo:
        translator.install_model("en", "ja")
    assert "internet connection" in str(excinfo.value)
    assert translator.status("en", "ja").status == MODEL_MISSING
    assert list(translator.downloads_dir.iterdir()) == []
    assert list((translator.translation_dir / "staging").iterdir()) == []


def test_install_incomplete_download_is_rejected(tmp_path):
    payload = make_zip(package_entries())
    truncated = payload[: len(payload) // 2]
    spec = make_spec(payload)  # expected pinned size == full payload
    opener = FakeOpener(truncated, headers={"Content-Length": str(len(payload))})
    translator = ArgosTranslator(tmp_path / "translation", specs=(spec,), opener=opener)
    with pytest.raises(ModelOperationError) as excinfo:
        translator.install_model("en", "ja")
    assert "incomplete" in str(excinfo.value)
    assert translator.status("en", "ja").status == MODEL_MISSING
    assert list(translator.downloads_dir.iterdir()) == []


def test_install_rejects_non_zip_payload(tmp_path):
    payload = b"this is not a zip archive"
    spec = make_spec(payload)
    opener = FakeOpener(payload)
    translator = ArgosTranslator(tmp_path / "translation", specs=(spec,), opener=opener)
    with pytest.raises(ModelOperationError) as excinfo:
        translator.install_model("en", "ja")
    assert "valid offline translation model archive" in str(excinfo.value)
    assert translator.status("en", "ja").status == MODEL_MISSING
    assert list(translator.downloads_dir.iterdir()) == []
    assert list((translator.translation_dir / "staging").iterdir()) == []


def test_install_rejects_unsafe_paths_in_archive(tmp_path):
    payload = make_zip(
        package_entries(extra={"../evil.txt": b"escape", "translate-en_ja/../../evil2.txt": b"escape"})
    )
    spec = make_spec(payload)
    opener = FakeOpener(payload)
    translator = ArgosTranslator(tmp_path / "translation", specs=(spec,), opener=opener)
    with pytest.raises(ModelOperationError) as excinfo:
        translator.install_model("en", "ja")
    assert "unsafe" in str(excinfo.value)
    assert not (tmp_path / "evil.txt").exists()
    assert not (tmp_path / "evil2.txt").exists()
    assert translator.status("en", "ja").status == MODEL_MISSING
    assert list((translator.translation_dir / "staging").iterdir()) == []


def test_install_rejects_wrong_pair_archive(tmp_path):
    payload = make_zip(
        package_entries(
            folder="translate-ja_en", from_code="ja", to_code="en"
        )
    )
    spec = make_spec(payload)
    opener = FakeOpener(payload)
    translator = ArgosTranslator(tmp_path / "translation", specs=(spec,), opener=opener)
    with pytest.raises(ModelOperationError):
        translator.install_model("en", "ja")
    assert translator.status("en", "ja").status == MODEL_MISSING
    assert list((translator.translation_dir / "staging").iterdir()) == []
    assert list(translator.packages_dir.iterdir()) == []


def test_install_rejects_incomplete_archive(tmp_path):
    payload = make_zip(package_entries(include_stanza=False))
    spec = make_spec(payload)
    opener = FakeOpener(payload)
    translator = ArgosTranslator(tmp_path / "translation", specs=(spec,), opener=opener)
    with pytest.raises(ModelOperationError) as excinfo:
        translator.install_model("en", "ja")
    assert "incomplete" in str(excinfo.value)
    assert translator.status("en", "ja").status == MODEL_MISSING
    assert list(translator.downloads_dir.iterdir()) == []
    assert list((translator.translation_dir / "staging").iterdir()) == []


def test_install_rejects_symlink_entry(tmp_path):
    entries = package_entries()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
        link = zipfile.ZipInfo("translate-en_ja/model/link")
        link.external_attr = 0o120777 << 16
        archive.writestr(link, b"target")
    payload = buffer.getvalue()
    spec = make_spec(payload)
    opener = FakeOpener(payload)
    translator = ArgosTranslator(tmp_path / "translation", specs=(spec,), opener=opener)
    with pytest.raises(ModelOperationError) as excinfo:
        translator.install_model("en", "ja")
    assert "unsafe" in str(excinfo.value)
    assert translator.status("en", "ja").status == MODEL_MISSING


# ------------------------------------------------------- status / remove
def test_broken_model_detected_and_removed_with_custom_spec(tmp_path):
    spec = make_spec(b"x", version="9.9")
    translator = ArgosTranslator(tmp_path / "translation", specs=(spec,))
    broken = write_broken_package(translator.packages_dir)
    status = translator.status("en", "ja")
    assert status.status == MODEL_BROKEN
    assert status.broken is True
    assert status.installed is False

    # Custom-spec artifacts (named from the spec version) are cleaned up too.
    part = translator.downloads_dir / f"{spec.filename}.part"
    archive = translator.downloads_dir / spec.filename
    part.write_bytes(b"partial")
    archive.write_bytes(b"archive")

    removed = translator.remove_model("en", "ja")
    assert removed.status == MODEL_MISSING
    assert not broken.exists()
    assert not part.exists()
    assert not archive.exists()


def test_remove_model_missing_is_safe_and_unsupported_rejected(tmp_path):
    translator = ArgosTranslator(tmp_path / "translation")
    assert translator.remove_model("en", "ja").status == MODEL_MISSING
    with pytest.raises(UnsupportedLanguageError):
        translator.remove_model("en", "en")


def test_remove_canonical_dir_even_without_metadata(tmp_path):
    translator = ArgosTranslator(tmp_path / "translation")
    stale = translator.packages_dir / "translate-en_ja"
    stale.mkdir(parents=True)
    (stale / "leftover.bin").write_bytes(b"x")
    assert translator.status("en", "ja").status == MODEL_MISSING
    translator.remove_model("en", "ja")
    assert not stale.exists()


# ---------------------------------------------------------------- translate
def test_translate_rejects_invalid_pairs_and_missing_model(tmp_path):
    had_argos = "argostranslate" in sys.modules
    translator = ArgosTranslator(tmp_path / "translation")
    for from_code, to_code in [("en", "en"), ("ja", "ja"), ("en", "fr"), ("xx", "ja")]:
        with pytest.raises(UnsupportedLanguageError):
            translator.translate("Hello", from_code, to_code)
    with pytest.raises(ModelNotInstalledError) as excinfo:
        translator.translate("Hello", "en", "ja")
    assert excinfo.value.broken is False
    assert "not installed" in str(excinfo.value)
    assert "Offline models" in str(excinfo.value)
    if not had_argos:
        assert "argostranslate" not in sys.modules


def test_translate_broken_model_reports_broken(tmp_path):
    translator = ArgosTranslator(tmp_path / "translation")
    write_broken_package(translator.packages_dir)
    with pytest.raises(ModelNotInstalledError) as excinfo:
        translator.translate("Hello", "en", "ja")
    assert excinfo.value.broken is True
    assert "incomplete" in str(excinfo.value)


class _FakeArgosTranslate:
    def __init__(self, result="", error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[str, str, str]] = []

    def translate(self, text: str, from_code: str, to_code: str) -> str:
        self.calls.append((text, from_code, to_code))
        if self.error is not None:
            raise self.error
        return self.result


def test_translate_with_injected_engine_and_error_mapping(tmp_path):
    translator = ArgosTranslator(tmp_path / "translation")
    write_complete_package(translator.packages_dir)
    assert translator.status("en", "ja").status == MODEL_INSTALLED
    fake = _FakeArgosTranslate(result="  こんにちは  ")
    translator._argos_ready = True
    translator._argos_translate = fake

    assert translator.translate("Hello", "en", "ja") == "こんにちは"
    assert fake.calls == [("Hello", "en", "ja")]

    fake.result = "   "
    with pytest.raises(TranslationFailedError) as excinfo:
        translator.translate("Hello", "en", "ja")
    assert "empty result" in str(excinfo.value)

    fake.error = RuntimeError("model exploded")
    with pytest.raises(TranslationFailedError) as excinfo:
        translator.translate("Hello", "en", "ja")
    assert "reinstall" in str(excinfo.value).lower()


def test_offline_stanza_patch_forces_download_method_none(tmp_path):
    created_kwargs: list[dict] = []

    class FakeDownloadMethod:
        NONE = "none-sentinel"

    class FakePipeline:
        def __init__(self, **kwargs) -> None:
            created_kwargs.append(kwargs)

    fake_stanza = type(
        "FakeStanza",
        (),
        {"DownloadMethod": FakeDownloadMethod, "Pipeline": FakePipeline},
    )

    class FakeStanzaSentencizer:
        def lazy_pipeline(self):
            return "would-download"

    fake_sbd = type(
        "FakeSbd",
        (),
        {
            "StanzaSentencizer": FakeStanzaSentencizer,
            "settings": type("Settings", (), {"device": "cpu"}),
        },
    )

    _ensure_offline_stanza(fake_stanza, fake_sbd)
    instance = FakeStanzaSentencizer()
    instance.stanza_pipeline = None
    instance.stanza_lang_code = "ja"
    instance.pkg = type("Pkg", (), {"package_path": tmp_path / "pkg"})()
    first = instance.lazy_pipeline()
    assert isinstance(first, FakePipeline)
    assert created_kwargs[0]["download_method"] == "none-sentinel"
    assert created_kwargs[0]["processors"] == "tokenize"
    assert created_kwargs[0]["dir"] == str(tmp_path / "pkg" / "stanza")
    assert created_kwargs[0]["lang"] == "ja"
    assert created_kwargs[0]["use_gpu"] is False
    assert instance.lazy_pipeline() is first
    assert len(created_kwargs) == 1
    # Applying the patch twice is a no-op.
    _ensure_offline_stanza(fake_stanza, fake_sbd)


def test_offline_stanza_fallback_splits_english_and_japanese_without_network(tmp_path):
    from app.translation.translator import _split_sentences_offline

    assert _split_sentences_offline("Hello Dr. Smith. How are you? Great!", "en") == [
        "Hello Dr. Smith.",
        "How are you?",
        "Great!",
    ]
    assert _split_sentences_offline("今日はいい天気ですね。元気ですか？", "ja") == [
        "今日はいい天気ですね。",
        "元気ですか？",
    ]

    class FakeDownloadMethod:
        NONE = "none"

    class BrokenPipeline:
        def __init__(self, **_kwargs) -> None:
            raise KeyError("packages")

    fake_stanza = type(
        "FakeStanza",
        (),
        {"DownloadMethod": FakeDownloadMethod, "Pipeline": BrokenPipeline},
    )

    class FakeStanzaSentencizer:
        def lazy_pipeline(self):
            return self.stanza_pipeline

        def split_sentences(self, text: str) -> list[str]:
            return self.lazy_pipeline()(text)

    fake_sbd = type(
        "FakeSbd",
        (),
        {
            "StanzaSentencizer": FakeStanzaSentencizer,
            "settings": type("Settings", (), {"device": "cpu"}),
        },
    )

    _ensure_offline_stanza(fake_stanza, fake_sbd)
    instance = FakeStanzaSentencizer()
    instance.stanza_pipeline = None
    instance.stanza_lang_code = "en"
    instance.pkg = type("Pkg", (), {"package_path": tmp_path / "pkg"})()
    assert instance.split_sentences("First sentence. Second sentence!") == [
        "First sentence.",
        "Second sentence!",
    ]
    assert instance._personal_ai_sbd_fallback is True


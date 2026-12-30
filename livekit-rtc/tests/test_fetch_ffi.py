from __future__ import annotations

import hashlib
import http.client
import importlib.util
import io
import json
import stat
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path
from types import TracebackType

import pytest

FETCH_PATH = Path(__file__).resolve().parents[1] / "fetch_ffi.py"
SPEC = importlib.util.spec_from_file_location("fetch_ffi", FETCH_PATH)
assert SPEC and SPEC.loader
fetch_ffi = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fetch_ffi)


def _make_zip(path: Path, entries: dict[str, bytes], symlink_name: str | None = None) -> str:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
        if symlink_name is not None:
            zi = zipfile.ZipInfo(symlink_name)
            zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(zi, b"/etc/passwd")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_valid_digest_extracts_and_clears_stale_ffi(tmp_path: Path) -> None:
    archive = tmp_path / "ffi-linux-x86_64.zip"
    digest = _make_zip(archive, {"liblivekit_ffi.so": b"good-binary"})
    out = tmp_path / "out"
    out.mkdir()
    (out / "liblivekit_ffi.dylib").write_bytes(b"stale")
    fetch_ffi.verify_and_extract(archive, digest, out)
    assert (out / "liblivekit_ffi.so").read_bytes() == b"good-binary"
    assert not (out / "liblivekit_ffi.dylib").exists()


def test_single_byte_tamper_aborts_before_extraction(tmp_path: Path) -> None:
    archive = tmp_path / "ffi-linux-x86_64.zip"
    good_digest = _make_zip(archive, {"liblivekit_ffi.so": b"good"})
    _make_zip(archive, {"liblivekit_ffi.so": b"evil"})
    out = tmp_path / "out"
    with pytest.raises(SystemExit, match="SHA-256 mismatch"):
        fetch_ffi.verify_and_extract(archive, good_digest, out)
    assert not out.exists()


def test_zip_slip_and_symlink_blocked_even_with_valid_digest(tmp_path: Path) -> None:
    z1 = tmp_path / "slip.zip"
    d1 = _make_zip(z1, {"../escape.so": b"x"})
    with pytest.raises(SystemExit, match="traversal"):
        fetch_ffi.verify_and_extract(z1, d1, tmp_path / "o1")

    z2 = tmp_path / "sym.zip"
    d2 = _make_zip(z2, {}, symlink_name="link.so")
    with pytest.raises(SystemExit, match="symlink"):
        fetch_ffi.verify_and_extract(z2, d2, tmp_path / "o2")


def test_manifest_validation_strict_and_local_overrides(tmp_path: Path) -> None:
    manifest = tmp_path / "ffi_digests.json"
    good_hex = "a" * 64
    manifest.write_text(
        json.dumps({"version": "0.20.0", "assets": {"ffi-linux-x86_64.zip": good_hex}})
    )

    assert (
        fetch_ffi.resolve_expected_digest(
            manifest_path=manifest,
            version="0.20.0",
            asset_name="ffi-linux-x86_64.zip",
            strict=True,
            env={},
        )
        == good_hex
    )

    with pytest.raises(SystemExit, match="version"):
        fetch_ffi.resolve_expected_digest(
            manifest_path=manifest,
            version="0.21.0",
            asset_name="ffi-linux-x86_64.zip",
            strict=True,
            env={},
        )

    for falsy in ("0", "false", "FALSE", "no", "off"):
        assert (
            fetch_ffi.resolve_expected_digest(
                manifest_path=manifest,
                version="0.20.0",
                asset_name="ffi-linux-x86_64.zip",
                strict=True,
                env={"LIVEKIT_FFI_SKIP_VERIFY": falsy},
            )
            == good_hex
        )

    with pytest.raises(SystemExit, match="Invalid LIVEKIT_FFI_SKIP_VERIFY"):
        fetch_ffi.resolve_expected_digest(
            manifest_path=manifest,
            version="0.20.0",
            asset_name="ffi-linux-x86_64.zip",
            strict=True,
            env={"LIVEKIT_FFI_SKIP_VERIFY": "maybe"},
        )

    with pytest.raises(SystemExit, match="forbidden"):
        fetch_ffi.resolve_expected_digest(
            manifest_path=manifest,
            version="0.20.0",
            asset_name="ffi-linux-x86_64.zip",
            strict=True,
            env={"LIVEKIT_FFI_SKIP_VERIFY": "1"},
        )

    assert (
        fetch_ffi.resolve_expected_digest(
            manifest_path=manifest,
            version="0.20.0",
            asset_name="ffi-linux-x86_64.zip",
            strict=False,
            env={"LIVEKIT_FFI_SKIP_VERIFY": "1"},
        )
        is None
    )

    custom = "b" * 64
    assert (
        fetch_ffi.resolve_expected_digest(
            manifest_path=manifest,
            version="0.20.0",
            asset_name="ffi-linux-x86_64.zip",
            strict=False,
            env={"LIVEKIT_FFI_SKIP_VERIFY": "0", "LIVEKIT_FFI_SHA256": custom},
        )
        == custom
    )

    with pytest.raises(SystemExit, match="64 lowercase hex"):
        fetch_ffi.resolve_expected_digest(
            manifest_path=manifest,
            version="0.20.0",
            asset_name="ffi-linux-x86_64.zip",
            strict=False,
            env={"LIVEKIT_FFI_SHA256": "sha256:" + custom},
        )


def test_redirect_handler_blocks_http_and_strips_auth_cross_host() -> None:
    h = fetch_ffi._SafeHttpsRedirectHandler()
    req = urllib.request.Request("https://github.com/livekit/rust-sdks/releases/download/v/a.zip")
    req.add_header("Authorization", "Bearer secret")
    with pytest.raises(ValueError, match="non-HTTPS"):
        h.redirect_request(req, None, 302, "Found", {}, "http://evil.example/a.zip")
    new_req = h.redirect_request(
        req,
        None,
        302,
        "Found",
        {},
        "https://objects.githubusercontent.com/a.zip",
    )
    assert new_req is not None
    assert "Authorization" not in new_req.headers


def test_macos_archflags_and_committed_manifest_schema() -> None:
    x64 = fetch_ffi.target_arch("macos", {"CIBUILDWHEEL": "1", "ARCHFLAGS": "-arch x86_64"})
    arm64 = fetch_ffi.target_arch("macos", {"CIBUILDWHEEL": "1", "ARCHFLAGS": "-arch arm64"})
    assert x64 == "x86_64"
    assert arm64 == "arm64"
    committed = json.loads((FETCH_PATH.parent / "ffi_digests.json").read_text(encoding="utf-8"))
    assert isinstance(committed["version"], str)
    assert fetch_ffi.SEMVER_RE.fullmatch(committed["version"])
    if fetch_ffi.DEFAULT_CARGO.is_file():
        assert committed["version"] == fetch_ffi.read_cargo_version(fetch_ffi.DEFAULT_CARGO)
    assert set(committed["assets"]) == set(fetch_ffi.MANIFEST_ASSETS)
    for v in committed["assets"].values():
        assert fetch_ffi.HEX64_RE.fullmatch(v)


def _zip_bytes(entries: dict[str, bytes], symlink_name: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
        if symlink_name is not None:
            zi = zipfile.ZipInfo(symlink_name)
            zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(zi, b"/etc/passwd")
    return buf.getvalue()


class _FakeResponse:
    def __init__(self, url: str, body: bytes, content_length: int | None = None) -> None:
        self._url = url
        self._buf = io.BytesIO(body)
        self.headers = http.client.HTTPMessage()
        length = len(body) if content_length is None else content_length
        self.headers["Content-Length"] = str(length)

    def geturl(self) -> str:
        return self._url

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._buf.close()


class _FakeOpener:
    def __init__(
        self,
        responses: dict[str, bytes],
        content_lengths: dict[str, int] | None = None,
        errors: dict[str, Exception] | None = None,
    ) -> None:
        self._responses = responses
        self._content_lengths = content_lengths or {}
        self._errors = errors or {}
        self.requested_urls: list[str] = []

    def open(self, req: urllib.request.Request, timeout: int = 120) -> _FakeResponse:
        url = req.full_url
        self.requested_urls.append(url)
        if url in self._errors:
            raise self._errors[url]
        if url not in self._responses:
            raise urllib.error.HTTPError(url, 404, "Not Found", http.client.HTTPMessage(), None)
        return _FakeResponse(url, self._responses[url], self._content_lengths.get(url))


def _release_payloads(version: str) -> tuple[dict[str, bytes], dict[str, str]]:
    responses: dict[str, bytes] = {}
    expected: dict[str, str] = {}
    for asset_name in fetch_ffi.MANIFEST_ASSETS:
        lib_name = fetch_ffi._expected_ffi_lib(asset_name)
        payload = _zip_bytes({lib_name: f"{version}:{asset_name}".encode()})
        url = fetch_ffi.release_asset_url(version, asset_name)
        responses[url] = payload
        expected[asset_name] = hashlib.sha256(payload).hexdigest()
    return responses, expected


def test_update_manifest_collects_all_assets_and_round_trips(tmp_path: Path) -> None:
    version = "0.21.0"
    responses, expected = _release_payloads(version)
    opener = _FakeOpener(responses)
    manifest = tmp_path / "ffi_digests.json"

    digests = fetch_ffi.update_manifest(
        manifest_path=manifest,
        version=version,
        opener=opener,
    )

    assert digests == expected
    assert set(opener.requested_urls) == set(responses)
    raw = manifest.read_bytes()
    expected_raw = (
        json.dumps({"assets": expected, "version": version}, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    assert raw == expected_raw

    for asset_name, expected_digest in expected.items():
        assert (
            fetch_ffi.resolve_expected_digest(
                manifest_path=manifest,
                version=version,
                asset_name=asset_name,
                strict=True,
                env={},
            )
            == expected_digest
        )

    with pytest.raises(SystemExit, match="version"):
        fetch_ffi.resolve_expected_digest(
            manifest_path=manifest,
            version="0.20.0",
            asset_name="ffi-linux-x86_64.zip",
            strict=True,
            env={},
        )


def test_update_manifest_fails_closed_without_modifying_existing_manifest(tmp_path: Path) -> None:
    manifest = tmp_path / "ffi_digests.json"
    original = json.dumps({"assets": {}, "version": "0.20.0"}, indent=2, sort_keys=True) + "\n"
    manifest.write_bytes(original.encode("utf-8"))

    # Missing asset (HTTP 404)
    responses, _ = _release_payloads("0.21.0")
    missing_url = fetch_ffi.release_asset_url("0.21.0", "ffi-windows-arm64.zip")
    del responses[missing_url]
    with pytest.raises(SystemExit, match="ffi-windows-arm64.zip"):
        fetch_ffi.update_manifest(
            manifest_path=manifest,
            version="0.21.0",
            opener=_FakeOpener(responses),
        )
    assert manifest.read_bytes() == original.encode("utf-8")

    # Non-zip payload
    bad_zip_responses, _ = _release_payloads("0.21.0")
    bad_zip_responses[missing_url] = b"not a zip archive"
    with pytest.raises(SystemExit, match="Invalid zip archive"):
        fetch_ffi.update_manifest(
            manifest_path=manifest,
            version="0.21.0",
            opener=_FakeOpener(bad_zip_responses),
        )
    assert manifest.read_bytes() == original.encode("utf-8")

    # Empty zip archive (no entries)
    empty_zip_responses, _ = _release_payloads("0.21.0")
    empty_zip_responses[missing_url] = _zip_bytes({})
    with pytest.raises(SystemExit, match="no entries"):
        fetch_ffi.update_manifest(
            manifest_path=manifest,
            version="0.21.0",
            opener=_FakeOpener(empty_zip_responses),
        )
    assert manifest.read_bytes() == original.encode("utf-8")

    # Truncated transfer (Content-Length mismatch)
    trunc_responses, _ = _release_payloads("0.21.0")
    with pytest.raises(SystemExit, match="Truncated download"):
        fetch_ffi.update_manifest(
            manifest_path=manifest,
            version="0.21.0",
            opener=_FakeOpener(
                trunc_responses,
                content_lengths={missing_url: len(trunc_responses[missing_url]) + 10},
            ),
        )
    assert manifest.read_bytes() == original.encode("utf-8")

    # Invalid semver
    with pytest.raises(SystemExit, match="Invalid version"):
        fetch_ffi.update_manifest(
            manifest_path=manifest,
            version="not-semver",
            opener=_FakeOpener({}),
        )
    assert manifest.read_bytes() == original.encode("utf-8")

    # Archive member safety: traversal, symlink, missing expected FFI library
    traversal_responses, _ = _release_payloads("0.21.0")
    traversal_responses[missing_url] = _zip_bytes(
        {"livekit_ffi.dll": b"ok", "../escape.dll": b"evil"}
    )
    with pytest.raises(SystemExit, match="traversal"):
        fetch_ffi.update_manifest(
            manifest_path=manifest,
            version="0.21.0",
            opener=_FakeOpener(traversal_responses),
        )
    assert manifest.read_bytes() == original.encode("utf-8")

    symlink_responses, _ = _release_payloads("0.21.0")
    symlink_responses[missing_url] = _zip_bytes({}, symlink_name="livekit_ffi.dll")
    with pytest.raises(SystemExit, match="symlink"):
        fetch_ffi.update_manifest(
            manifest_path=manifest,
            version="0.21.0",
            opener=_FakeOpener(symlink_responses),
        )
    assert manifest.read_bytes() == original.encode("utf-8")

    missing_lib_responses, _ = _release_payloads("0.21.0")
    missing_lib_responses[missing_url] = _zip_bytes({"liblivekit_ffi.so": b"wrong-os"})
    with pytest.raises(SystemExit, match="missing expected library"):
        fetch_ffi.update_manifest(
            manifest_path=manifest,
            version="0.21.0",
            opener=_FakeOpener(missing_lib_responses),
        )
    assert manifest.read_bytes() == original.encode("utf-8")

    # Network / IO / zip runtime errors fail closed with clean SystemExit
    for err in (
        TimeoutError("read timed out"),
        OSError("connection reset"),
        http.client.IncompleteRead(b"partial"),
        zlib.error("corrupt deflate stream"),
        RuntimeError("encrypted archive"),
    ):
        err_responses, _ = _release_payloads("0.21.0")
        with pytest.raises(SystemExit, match="ffi-windows-arm64.zip"):
            fetch_ffi.update_manifest(
                manifest_path=manifest,
                version="0.21.0",
                opener=_FakeOpener(err_responses, errors={missing_url: err}),
            )
        assert manifest.read_bytes() == original.encode("utf-8")


def test_main_update_manifest_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    version = "0.21.0"
    responses, expected = _release_payloads(version)
    opener = _FakeOpener(responses)

    def _build_opener(*_args: object, **_kwargs: object) -> _FakeOpener:
        return opener

    monkeypatch.setattr(urllib.request, "build_opener", _build_opener)

    manifest = tmp_path / "ffi_digests.json"
    rc = fetch_ffi.main(["--update-manifest", "--version", version, "--manifest", str(manifest)])
    assert rc == 0
    written = json.loads(manifest.read_text(encoding="utf-8"))
    assert written == {"assets": expected, "version": version}

    with pytest.raises(SystemExit) as exc_info:
        fetch_ffi.main(["--update-manifest", "--output", str(tmp_path / "out")])
    assert exc_info.value.code == 2

    with pytest.raises(SystemExit) as exc_info:
        fetch_ffi.main(["--update-manifest", "--strict"])
    assert exc_info.value.code == 2

    with pytest.raises(SystemExit) as exc_info:
        fetch_ffi.main([])
    assert exc_info.value.code == 2

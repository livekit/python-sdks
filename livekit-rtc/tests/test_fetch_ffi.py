from __future__ import annotations

import base64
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
from urllib.parse import quote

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
        final_urls: dict[str, str] | None = None,
    ) -> None:
        self._responses = responses
        self._content_lengths = content_lengths or {}
        self._errors = errors or {}
        self._final_urls = final_urls or {}
        self.requested_urls: list[str] = []

    def open(self, req: urllib.request.Request, timeout: int = 120) -> _FakeResponse:
        url = req.full_url
        self.requested_urls.append(url)
        if url in self._errors:
            raise self._errors[url]
        if url not in self._responses:
            raise urllib.error.HTTPError(url, 404, "Not Found", http.client.HTTPMessage(), None)
        final_url = self._final_urls.get(url, url)
        return _FakeResponse(final_url, self._responses[url], self._content_lengths.get(url))


DEFAULT_TEST_COMMIT = "3e9c6ef26537d11623a56729ffb56f42cccfe2a0"
ANNOTATED_TAG_SHA_1 = "1111111111111111111111111111111111111111"
ANNOTATED_TAG_SHA_2 = "2222222222222222222222222222222222222222"


def _cargo_contents_payload(version: str, package_name: str = "livekit-ffi") -> bytes:
    cargo_toml = f'[package]\nname = "{package_name}"\nversion = "{version}"\n'.encode()
    encoded = base64.b64encode(cargo_toml).decode("ascii")
    return json.dumps({"type": "file", "encoding": "base64", "content": encoded}).encode("utf-8")


def _release_payloads(
    version: str,
    *,
    commit_sha: str = DEFAULT_TEST_COMMIT,
    cargo_version: str | None = None,
    package_name: str = "livekit-ffi",
    release_tag_name: str | None = None,
    draft: bool = False,
    prerelease: bool = False,
    annotated_depth: int = 0,
    annotated_tag_name: str | None = None,
) -> tuple[dict[str, bytes], dict[str, str]]:
    responses: dict[str, bytes] = {}
    expected: dict[str, str] = {}
    tag = fetch_ffi.release_tag(version)
    effective_release_tag = tag if release_tag_name is None else release_tag_name
    release_assets: list[dict[str, str]] = []

    for asset_name in fetch_ffi.MANIFEST_ASSETS:
        lib_name = fetch_ffi._expected_ffi_lib(asset_name)
        payload = _zip_bytes({lib_name: f"{version}:{asset_name}".encode()})
        url = fetch_ffi.release_asset_url(version, asset_name)
        responses[url] = payload
        expected[asset_name] = hashlib.sha256(payload).hexdigest()
        # Real GitHub release metadata uses unescaped tag slashes in browser_download_url.
        release_assets.append(
            {
                "name": asset_name,
                "browser_download_url": f"{fetch_ffi.REPO_DOWNLOAD_URL}/{effective_release_tag}/{asset_name}",
            }
        )

    release_api_url = f"{fetch_ffi.REPO_API_URL}/releases/tags/{quote(tag, safe='')}"
    responses[release_api_url] = json.dumps(
        {
            "tag_name": effective_release_tag,
            "draft": draft,
            "prerelease": prerelease,
            "assets": release_assets,
        }
    ).encode("utf-8")

    ref_api_url = f"{fetch_ffi.REPO_API_URL}/git/ref/tags/{quote(tag, safe='/')}"
    ann_tag = tag if annotated_tag_name is None else annotated_tag_name
    if annotated_depth == 0:
        ref_obj = {"type": "commit", "sha": commit_sha}
    elif annotated_depth == 1:
        ref_obj = {"type": "tag", "sha": ANNOTATED_TAG_SHA_1}
        responses[f"{fetch_ffi.REPO_API_URL}/git/tags/{ANNOTATED_TAG_SHA_1}"] = json.dumps(
            {
                "tag": ann_tag,
                "object": {"type": "commit", "sha": commit_sha},
            }
        ).encode("utf-8")
    else:
        ref_obj = {"type": "tag", "sha": ANNOTATED_TAG_SHA_1}
        responses[f"{fetch_ffi.REPO_API_URL}/git/tags/{ANNOTATED_TAG_SHA_1}"] = json.dumps(
            {
                "tag": ann_tag,
                "object": {"type": "tag", "sha": ANNOTATED_TAG_SHA_2},
            }
        ).encode("utf-8")
        responses[f"{fetch_ffi.REPO_API_URL}/git/tags/{ANNOTATED_TAG_SHA_2}"] = json.dumps(
            {
                "tag": ann_tag,
                "object": {"type": "commit", "sha": commit_sha},
            }
        ).encode("utf-8")

    responses[ref_api_url] = json.dumps({"ref": f"refs/tags/{tag}", "object": ref_obj}).encode(
        "utf-8"
    )
    responses[f"{fetch_ffi.REPO_API_URL}/contents/livekit-ffi/Cargo.toml?ref={commit_sha}"] = (
        _cargo_contents_payload(version if cargo_version is None else cargo_version, package_name)
    )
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

    # Missing asset (HTTP 404 during archive download after metadata passes)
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
        fetch_ffi.main(
            ["--output", str(tmp_path / "out"), "--expected-commit", DEFAULT_TEST_COMMIT]
        )
    assert exc_info.value.code == 2

    with pytest.raises(SystemExit) as exc_info:
        fetch_ffi.main([])
    assert exc_info.value.code == 2


def test_annotated_tags_peel_and_validate_expected_commit(tmp_path: Path) -> None:
    version = "0.21.0"
    for depth in (1, 2):
        responses, expected = _release_payloads(version, annotated_depth=depth)
        manifest = tmp_path / f"ffi_digests_d{depth}.json"
        digests = fetch_ffi.update_manifest(
            manifest_path=manifest,
            version=version,
            expected_commit=DEFAULT_TEST_COMMIT,
            opener=_FakeOpener(responses),
        )
        assert digests == expected


def test_release_tag_target_rejects_moved_or_mismatched_tags(tmp_path: Path) -> None:
    manifest = tmp_path / "ffi_digests.json"
    original = b'{"assets": {}, "version": "0.20.0"}\n'
    manifest.write_bytes(original)

    # 1. Release metadata tag_name mismatch (e.g. renamed tag redirect)
    r_bad_rel_tag, _ = _release_payloads("0.21.0", release_tag_name="livekit-ffi/v0.20.0")
    with pytest.raises(SystemExit, match="Release tag mismatch"):
        fetch_ffi.update_manifest(
            manifest_path=manifest, version="0.21.0", opener=_FakeOpener(r_bad_rel_tag)
        )
    assert manifest.read_bytes() == original

    # 2. Draft or unexpected prerelease
    r_draft, _ = _release_payloads("0.21.0", draft=True)
    with pytest.raises(SystemExit, match="draft"):
        fetch_ffi.update_manifest(
            manifest_path=manifest, version="0.21.0", opener=_FakeOpener(r_draft)
        )
    r_pre, _ = _release_payloads("0.21.0", prerelease=True)
    with pytest.raises(SystemExit, match="prerelease"):
        fetch_ffi.update_manifest(
            manifest_path=manifest, version="0.21.0", opener=_FakeOpener(r_pre)
        )
    assert manifest.read_bytes() == original

    # 3. Annotated tag object points to a different tag name
    r_bad_ann, _ = _release_payloads(
        "0.21.0", annotated_depth=1, annotated_tag_name="livekit-ffi/v0.20.0"
    )
    with pytest.raises(SystemExit, match="Annotated tag name"):
        fetch_ffi.update_manifest(
            manifest_path=manifest, version="0.21.0", opener=_FakeOpener(r_bad_ann)
        )
    assert manifest.read_bytes() == original

    # 4. Annotated tag cycle / excessive dereference depth fails closed
    r_cycle, _ = _release_payloads("0.21.0", annotated_depth=1)
    r_cycle[f"{fetch_ffi.REPO_API_URL}/git/tags/{ANNOTATED_TAG_SHA_1}"] = json.dumps(
        {
            "tag": "livekit-ffi/v0.21.0",
            "object": {"type": "tag", "sha": ANNOTATED_TAG_SHA_1},
        }
    ).encode("utf-8")
    with pytest.raises(SystemExit, match="dereference depth"):
        fetch_ffi.update_manifest(
            manifest_path=manifest, version="0.21.0", opener=_FakeOpener(r_cycle)
        )
    assert manifest.read_bytes() == original

    # 5. Moved tag / TOCTOU mismatch against --expected-commit
    r_moved, _ = _release_payloads("0.21.0")
    other_commit = "f" * 40
    with pytest.raises(SystemExit, match="target commit"):
        fetch_ffi.update_manifest(
            manifest_path=manifest,
            version="0.21.0",
            expected_commit=other_commit,
            opener=_FakeOpener(r_moved),
        )
    assert manifest.read_bytes() == original

    # 6. Resolved commit Cargo.toml has wrong version or wrong crate name
    r_wrong_ver, _ = _release_payloads("0.21.0", cargo_version="0.20.0")
    with pytest.raises(SystemExit, match="livekit-ffi version"):
        fetch_ffi.update_manifest(
            manifest_path=manifest, version="0.21.0", opener=_FakeOpener(r_wrong_ver)
        )
    r_wrong_pkg, _ = _release_payloads("0.21.0", package_name="webrtc-sys")
    with pytest.raises(SystemExit, match="Package name"):
        fetch_ffi.update_manifest(
            manifest_path=manifest, version="0.21.0", opener=_FakeOpener(r_wrong_pkg)
        )
    assert manifest.read_bytes() == original

    # 7. Archive download redirect resolving to a different release tag on github.com
    r_redir, _ = _release_payloads("0.21.0")
    asset_url = fetch_ffi.release_asset_url("0.21.0", "ffi-linux-x86_64.zip")
    wrong_tag_url = "https://github.com/livekit/rust-sdks/releases/download/livekit-ffi/v0.20.0/ffi-linux-x86_64.zip"
    with pytest.raises(SystemExit, match="unexpected tag"):
        fetch_ffi.update_manifest(
            manifest_path=manifest,
            version="0.21.0",
            opener=_FakeOpener(r_redir, final_urls={asset_url: wrong_tag_url}),
        )
    assert manifest.read_bytes() == original

    # Also verify _SafeHttpsRedirectHandler blocks cross-tag github.com redirect before dialing
    handler = fetch_ffi._SafeHttpsRedirectHandler("livekit-ffi/v0.21.0")
    req = urllib.request.Request(asset_url)
    with pytest.raises(ValueError, match="unexpected tag"):
        handler.redirect_request(req, None, 302, "Found", http.client.HTTPMessage(), wrong_tag_url)
    cdn_req = handler.redirect_request(
        req,
        None,
        302,
        "Found",
        http.client.HTTPMessage(),
        "https://objects.githubusercontent.com/github-production-release-asset/ffi.zip",
    )
    assert cdn_req is not None

from __future__ import annotations

import hashlib
import importlib.util
import json
import stat
import urllib.request
import zipfile
from pathlib import Path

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
            env={"LIVEKIT_FFI_SHA256": custom},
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
    assert committed["version"] == "0.20.0"
    assert len(committed["assets"]) == 6
    for v in committed["assets"].values():
        assert fetch_ffi.HEX64_RE.fullmatch(v)

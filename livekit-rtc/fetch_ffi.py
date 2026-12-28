"""Fail-closed SHA-256 verified downloader for livekit-ffi release archives."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import platform
import re
import shutil
import stat
import sys
import tempfile
import urllib.request
import zipfile
from http.client import HTTPMessage
from pathlib import Path
from typing import IO
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parent
DEFAULT_MANIFEST = ROOT / "ffi_digests.json"
DEFAULT_CARGO = ROOT / "rust-sdks" / "livekit-ffi" / "Cargo.toml"
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+([+-][0-9A-Za-z.-]+)?$")
TRUTHY = frozenset(("1", "true", "yes", "on"))
REPO_DOWNLOAD_URL = "https://github.com/livekit/rust-sdks/releases/download"


def _is_truthy(val: str | None) -> bool:
    return (val or "").strip().lower() in TRUTHY


def target_os() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform.startswith("darwin"):
        return "macos"
    if sys.platform.startswith("linux"):
        return "linux"
    raise SystemExit(f"Unsupported platform: {sys.platform}")


def target_arch(os_name: str, env: dict[str, str] | None = None) -> str:
    env_map = os.environ if env is None else env
    if os_name == "macos" and env_map.get("CIBUILDWHEEL"):
        archflags = env_map.get("ARCHFLAGS", "")
        if "arm64" in archflags:
            return "arm64"
        if "x86_64" in archflags:
            return "x86_64"
    arch = platform.machine().lower()
    mapping = {
        "amd64": "x86_64",
        "x86_64": "x86_64",
        "arm64": "arm64",
        "aarch64": "arm64",
        "armv7": "armv7",
        "armv7l": "armv7",
    }
    if arch not in mapping:
        raise SystemExit(f"Unsupported architecture: {arch}")
    return mapping[arch]


def read_cargo_version(cargo_toml: Path) -> str:
    m = re.search(r'^version\s*=\s*"([^"]+)"', cargo_toml.read_text(encoding="utf-8"), re.M)
    if not m or not SEMVER_RE.fullmatch(m.group(1)):
        raise SystemExit(f"Could not parse valid livekit-ffi version from {cargo_toml}")
    return m.group(1)


def resolve_expected_digest(
    *,
    manifest_path: Path,
    version: str,
    asset_name: str,
    strict: bool,
    env: dict[str, str] | None = None,
) -> str | None:
    env_map = os.environ if env is None else env
    skip_raw = env_map.get("LIVEKIT_FFI_SKIP_VERIFY", "")
    sha_override = env_map.get("LIVEKIT_FFI_SHA256", "")

    if strict and (skip_raw != "" or sha_override != ""):
        raise SystemExit(
            "LIVEKIT_FFI_SKIP_VERIFY and LIVEKIT_FFI_SHA256 are forbidden in strict/CI mode."
        )
    if skip_raw != "" and sha_override != "":
        raise SystemExit("Cannot set both LIVEKIT_FFI_SKIP_VERIFY and LIVEKIT_FFI_SHA256.")

    if skip_raw != "":
        if not _is_truthy(skip_raw):
            raise SystemExit(f"Invalid LIVEKIT_FFI_SKIP_VERIFY value: {skip_raw!r}")
        print(
            f"WARNING: Skipping SHA-256 verification for {asset_name} (local dev only).",
            file=sys.stderr,
        )
        return None

    if sha_override != "":
        if not HEX64_RE.fullmatch(sha_override):
            raise SystemExit("LIVEKIT_FFI_SHA256 must be exactly 64 lowercase hex characters.")
        return sha_override

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if data.get("version") != version:
        raise SystemExit(f"Manifest version {data.get('version')!r} != expected {version!r}")
    digest = data.get("assets", {}).get(asset_name)
    if not isinstance(digest, str) or not HEX64_RE.fullmatch(digest):
        raise SystemExit(f"Missing or invalid SHA-256 digest for {asset_name!r} in {manifest_path}")
    return digest


class _SafeHttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block HTTPS->HTTP downgrades BEFORE dialing and strip Authorization on cross-host redirects."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        if urlsplit(newurl).scheme != "https":
            raise ValueError(f"Refusing non-HTTPS redirect: {newurl}")
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None and urlsplit(newurl).hostname != urlsplit(req.full_url).hostname:
            for key in list(new_req.headers):
                if key.lower() == "authorization":
                    del new_req.headers[key]
            for key in list(new_req.unredirected_hdrs):
                if key.lower() == "authorization":
                    del new_req.unredirected_hdrs[key]
        return new_req


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_and_extract(archive: Path, expected_sha256: str | None, output_dir: Path) -> None:
    if expected_sha256 is not None:
        actual = sha256_file(archive)
        if not hmac.compare_digest(actual, expected_sha256):
            raise SystemExit(
                f"SHA-256 mismatch for {archive.name}: expected {expected_sha256}, got {actual}"
            )

    with tempfile.TemporaryDirectory() as stage:
        stage_root = Path(stage).resolve()
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                name = info.filename
                if name.startswith(("/", "\\")) or "\\" in name or ":" in name.split("/")[0]:
                    raise SystemExit(f"Refusing unsafe path in archive: {name}")
                if ".." in Path(name).parts:
                    raise SystemExit(f"Refusing traversal path in archive: {name}")
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise SystemExit(f"Refusing symlink entry in archive: {name}")
                resolved = (stage_root / name).resolve()
                if resolved != stage_root and not resolved.is_relative_to(stage_root):
                    raise SystemExit(f"Refusing escaping archive member: {name}")
            zf.extractall(stage_root)

        output_dir.mkdir(parents=True, exist_ok=True)
        for pattern in ("liblivekit_ffi.*", "livekit_ffi.*"):
            for stale in output_dir.glob(pattern):
                if stale.is_symlink() or stale.is_file():
                    stale.unlink()
        for item in stage_root.iterdir():
            dest = output_dir / item.name
            if dest.is_symlink() or dest.is_file():
                dest.unlink()
            elif dest.is_dir():
                shutil.rmtree(dest)
            shutil.move(str(item), str(dest))


def download_verified(
    *,
    url: str,
    expected_sha256: str | None,
    output_dir: Path,
    timeout: int = 120,
    opener: urllib.request.OpenerDirector | None = None,
) -> None:
    if urlsplit(url).scheme != "https":
        raise SystemExit(f"Refusing non-HTTPS URL: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "livekit-python-sdks-fetch-ffi/1.0"})
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token and urlsplit(url).hostname == "github.com":
        req.add_unredirected_header("Authorization", f"Bearer {token}")

    http_opener = opener or urllib.request.build_opener(_SafeHttpsRedirectHandler)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "ffi.zip"
        with http_opener.open(req, timeout=timeout) as resp:
            if urlsplit(resp.geturl()).scheme != "https":
                raise SystemExit(f"Refusing non-HTTPS final URL: {resp.geturl()}")
            expected_len = resp.headers.get("Content-Length")
            total = 0
            with archive.open("wb") as fh:
                for chunk in iter(lambda: resp.read(65536), b""):
                    fh.write(chunk)
                    total += len(chunk)
            if total == 0:
                raise SystemExit("Downloaded FFI archive is empty.")
            if expected_len is not None and total != int(expected_len):
                raise SystemExit(f"Truncated download: expected {expected_len} bytes, got {total}")
        verify_and_extract(archive, expected_sha256, output_dir)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Download and SHA-256 verify livekit-ffi release archive."
    )
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--platform", dest="plat", default=None, choices=("linux", "macos", "windows"))
    ap.add_argument("--arch", default=None)
    ap.add_argument("--version", default=None)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args(argv)

    strict = args.strict or any(
        _is_truthy(os.environ.get(k)) for k in ("CI", "GITHUB_ACTIONS", "LIVEKIT_FFI_STRICT")
    )
    plat = args.plat or target_os()
    arch = args.arch or target_arch(plat)
    version = args.version or read_cargo_version(DEFAULT_CARGO)
    if not SEMVER_RE.fullmatch(version):
        raise SystemExit(f"Invalid version: {version!r}")

    asset_name = f"ffi-{plat}-{arch}.zip"
    expected_sha256 = resolve_expected_digest(
        manifest_path=args.manifest,
        version=version,
        asset_name=asset_name,
        strict=strict,
    )
    url = f"{REPO_DOWNLOAD_URL}/{quote(f'livekit-ffi/v{version}', safe='')}/{asset_name}"
    download_verified(url=url, expected_sha256=expected_sha256, output_dir=args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Fail-closed SHA-256 verified downloader for livekit-ffi release archives."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import http.client
import json
import os
import platform
import re
import shutil
import stat
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path
from typing import IO
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parent
DEFAULT_MANIFEST = ROOT / "ffi_digests.json"
DEFAULT_CARGO = ROOT / "rust-sdks" / "livekit-ffi" / "Cargo.toml"
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+([+-][0-9A-Za-z.-]+)?$")
TRUTHY = frozenset(("1", "true", "yes", "on"))
FALSY = frozenset(("", "0", "false", "no", "off"))
REPO_DOWNLOAD_URL = "https://github.com/livekit/rust-sdks/releases/download"
MANIFEST_ASSETS: tuple[str, ...] = (
    "ffi-linux-arm64.zip",
    "ffi-linux-x86_64.zip",
    "ffi-macos-arm64.zip",
    "ffi-macos-x86_64.zip",
    "ffi-windows-arm64.zip",
    "ffi-windows-x86_64.zip",
)
EXPECTED_FFI_LIBS: dict[str, str] = {
    "linux": "liblivekit_ffi.so",
    "macos": "liblivekit_ffi.dylib",
    "windows": "livekit_ffi.dll",
}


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
    skip_norm = skip_raw.strip().lower()
    sha_override = env_map.get("LIVEKIT_FFI_SHA256", "")

    if skip_norm not in TRUTHY and skip_norm not in FALSY:
        raise SystemExit(f"Invalid LIVEKIT_FFI_SKIP_VERIFY value: {skip_raw!r}")
    skip_enabled = _is_truthy(skip_raw)

    if strict and (skip_enabled or sha_override != ""):
        raise SystemExit(
            "LIVEKIT_FFI_SKIP_VERIFY and LIVEKIT_FFI_SHA256 are forbidden in strict/CI mode."
        )
    if skip_enabled and sha_override != "":
        raise SystemExit("Cannot set both LIVEKIT_FFI_SKIP_VERIFY and LIVEKIT_FFI_SHA256.")

    if skip_enabled:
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
        headers: http.client.HTTPMessage,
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


def _expected_ffi_lib(asset_name: str) -> str:
    m = re.fullmatch(r"ffi-(linux|macos|windows)-[A-Za-z0-9_]+\.zip", asset_name)
    if not m:
        raise SystemExit(f"Unsupported FFI asset name: {asset_name!r}")
    return EXPECTED_FFI_LIBS[m.group(1)]


def _validate_zip_members(
    zf: zipfile.ZipFile,
    stage_root: Path | None = None,
) -> list[zipfile.ZipInfo]:
    infos = zf.infolist()
    for info in infos:
        name = info.filename
        if not name or name.startswith(("/", "\\")) or "\\" in name or ":" in name.split("/")[0]:
            raise SystemExit(f"Refusing unsafe path in archive: {name}")
        if ".." in Path(name).parts:
            raise SystemExit(f"Refusing traversal path in archive: {name}")
        if stat.S_ISLNK(info.external_attr >> 16):
            raise SystemExit(f"Refusing symlink entry in archive: {name}")
        if stage_root is not None:
            resolved = (stage_root / name).resolve()
            if resolved != stage_root and not resolved.is_relative_to(stage_root):
                raise SystemExit(f"Refusing escaping archive member: {name}")
    return infos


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
            _validate_zip_members(zf, stage_root)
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


def release_asset_url(version: str, asset_name: str) -> str:
    return f"{REPO_DOWNLOAD_URL}/{quote(f'livekit-ffi/v{version}', safe='')}/{asset_name}"


def _download_to_file(
    url: str,
    dest: Path,
    *,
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
    with http_opener.open(req, timeout=timeout) as resp:
        if urlsplit(resp.geturl()).scheme != "https":
            raise SystemExit(f"Refusing non-HTTPS final URL: {resp.geturl()}")
        expected_len = resp.headers.get("Content-Length")
        total = 0
        with dest.open("wb") as fh:
            for chunk in iter(lambda: resp.read(65536), b""):
                fh.write(chunk)
                total += len(chunk)
        if total == 0:
            raise SystemExit("Downloaded FFI archive is empty.")
        if expected_len is not None and total != int(expected_len):
            raise SystemExit(f"Truncated download: expected {expected_len} bytes, got {total}")


def download_verified(
    *,
    url: str,
    expected_sha256: str | None,
    output_dir: Path,
    timeout: int = 120,
    opener: urllib.request.OpenerDirector | None = None,
) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "ffi.zip"
        _download_to_file(url, archive, timeout=timeout, opener=opener)
        verify_and_extract(archive, expected_sha256, output_dir)


def _validate_archive(archive: Path, asset_name: str) -> None:
    expected_lib = _expected_ffi_lib(asset_name)
    try:
        with zipfile.ZipFile(archive) as zf:
            infos = _validate_zip_members(zf, archive.parent.resolve())
            if not infos:
                raise SystemExit(f"Release archive {asset_name} has no entries.")
            has_ffi_lib = any(
                not info.is_dir()
                and info.file_size > 0
                and Path(info.filename).parts == (expected_lib,)
                for info in infos
            )
            if not has_ffi_lib:
                raise SystemExit(
                    f"Release archive {asset_name} is missing expected library {expected_lib!r}."
                )
            bad_member = zf.testzip()
            if bad_member is not None:
                raise SystemExit(f"Corrupt member {bad_member!r} in {asset_name}.")
    except (zipfile.BadZipFile, zlib.error, RuntimeError, OSError) as exc:
        raise SystemExit(f"Invalid zip archive for {asset_name}: {exc}") from exc


def collect_release_digests(
    *,
    version: str,
    assets: tuple[str, ...] = MANIFEST_ASSETS,
    timeout: int = 120,
    opener: urllib.request.OpenerDirector | None = None,
) -> dict[str, str]:
    if not SEMVER_RE.fullmatch(version):
        raise SystemExit(f"Invalid version: {version!r}")
    if not assets:
        raise SystemExit("No release assets specified.")
    digests: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        for asset_name in sorted(set(assets)):
            url = release_asset_url(version, asset_name)
            archive = tmp_root / asset_name
            try:
                _download_to_file(url, archive, timeout=timeout, opener=opener)
                _validate_archive(archive, asset_name)
            except urllib.error.HTTPError as exc:
                exc.close()
                raise SystemExit(
                    f"Failed to download {asset_name} for livekit-ffi v{version}: {exc}"
                ) from exc
            except TimeoutError as exc:
                raise SystemExit(
                    f"Timed out downloading {asset_name} for livekit-ffi v{version}: {exc}"
                ) from exc
            except (http.client.HTTPException, OSError, zlib.error, RuntimeError) as exc:
                raise SystemExit(
                    f"Failed to download {asset_name} for livekit-ffi v{version}: {exc}"
                ) from exc
            digest = sha256_file(archive)
            if not HEX64_RE.fullmatch(digest):
                raise SystemExit(f"Invalid SHA-256 digest computed for {asset_name}: {digest!r}")
            digests[asset_name] = digest
            archive.unlink()
    return digests


def update_manifest(
    *,
    manifest_path: Path,
    version: str,
    assets: tuple[str, ...] = MANIFEST_ASSETS,
    timeout: int = 120,
    opener: urllib.request.OpenerDirector | None = None,
) -> dict[str, str]:
    digests = collect_release_digests(
        version=version,
        assets=assets,
        timeout=timeout,
        opener=opener,
    )
    payload = json.dumps({"assets": digests, "version": version}, indent=2, sort_keys=True) + "\n"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_name = tempfile.mkstemp(
        prefix=f".{manifest_path.name}.",
        suffix=".tmp",
        dir=str(manifest_path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
        tmp_path.chmod(0o644)
        os.replace(tmp_path, manifest_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return digests


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Download and SHA-256 verify livekit-ffi release archive."
    )
    ap.add_argument("--output", default=None, type=Path)
    ap.add_argument("--platform", dest="plat", default=None, choices=("linux", "macos", "windows"))
    ap.add_argument("--arch", default=None)
    ap.add_argument("--version", default=None)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument(
        "--update-manifest",
        action="store_true",
        help="Fetch all release archives for the target version and rewrite the digest manifest.",
    )
    args = ap.parse_args(argv)

    if args.update_manifest:
        if args.output is not None or args.plat is not None or args.arch is not None or args.strict:
            ap.error(
                "--update-manifest cannot be combined with --output, --platform, --arch, or --strict"
            )
    elif args.output is None:
        ap.error("--output is required unless --update-manifest is set")

    version = args.version or read_cargo_version(DEFAULT_CARGO)
    if not SEMVER_RE.fullmatch(version):
        raise SystemExit(f"Invalid version: {version!r}")

    if args.update_manifest:
        update_manifest(manifest_path=args.manifest, version=version)
        return 0

    output_dir: Path | None = args.output
    if output_dir is None:
        ap.error("--output is required unless --update-manifest is set")

    strict = args.strict or any(
        _is_truthy(os.environ.get(k)) for k in ("CI", "GITHUB_ACTIONS", "LIVEKIT_FFI_STRICT")
    )
    plat = args.plat or target_os()
    arch = args.arch or target_arch(plat)

    asset_name = f"ffi-{plat}-{arch}.zip"
    expected_sha256 = resolve_expected_digest(
        manifest_path=args.manifest,
        version=version,
        asset_name=asset_name,
        strict=strict,
    )
    url = release_asset_url(version, asset_name)
    download_verified(url=url, expected_sha256=expected_sha256, output_dir=output_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())

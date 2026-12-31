"""Fail-closed SHA-256 verified downloader for livekit-ffi release archives."""

from __future__ import annotations

import argparse
import base64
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
from urllib.parse import quote, unquote, urlsplit

ROOT = Path(__file__).resolve().parent
DEFAULT_MANIFEST = ROOT / "ffi_digests.json"
DEFAULT_CARGO = ROOT / "rust-sdks" / "livekit-ffi" / "Cargo.toml"
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
SEMVER_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+([+-][0-9A-Za-z.-]+)?$")
TRUTHY = frozenset(("1", "true", "yes", "on"))
FALSY = frozenset(("", "0", "false", "no", "off"))
REPO_API_URL = "https://api.github.com/repos/livekit/rust-sdks"
REPO_DOWNLOAD_URL = "https://github.com/livekit/rust-sdks/releases/download"
GITHUB_AUTH_HOSTS = frozenset(("github.com", "api.github.com"))
MAX_TAG_DEREF_DEPTH = 4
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


def _parse_cargo_package_version(
    cargo_text: str,
    source: str,
    *,
    expected_name: str | None = None,
) -> str:
    pkg_header = re.search(r"^\s*\[package\]\s*$", cargo_text, re.MULTILINE)
    if pkg_header is not None:
        rest = cargo_text[pkg_header.end() :]
        next_section = re.search(r"^\s*\[", rest, re.MULTILINE)
        section = rest[: next_section.start()] if next_section is not None else rest
    elif expected_name is None:
        section = cargo_text
    else:
        raise SystemExit(f"Missing [package] section in {source}")

    if expected_name is not None:
        name_match = re.search(r'^name\s*=\s*"([^"]+)"', section, re.MULTILINE)
        actual_name = name_match.group(1) if name_match is not None else None
        if actual_name != expected_name:
            raise SystemExit(
                f"Package name {actual_name!r} in {source} != expected {expected_name!r}"
            )

    m = re.search(r'^version\s*=\s*"([^"]+)"', section, re.MULTILINE)
    if not m or not SEMVER_RE.fullmatch(m.group(1)):
        raise SystemExit(f"Could not parse valid livekit-ffi version from {source}")
    return m.group(1)


def read_cargo_version(cargo_toml: Path) -> str:
    return _parse_cargo_package_version(cargo_toml.read_text(encoding="utf-8"), str(cargo_toml))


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


def _assert_expected_github_release_url(url: str, expected_tag: str) -> None:
    parsed = urlsplit(url)
    if parsed.hostname != "github.com":
        return
    expected_prefix = f"/livekit/rust-sdks/releases/download/{expected_tag}/"
    if not unquote(parsed.path).startswith(expected_prefix):
        raise ValueError(f"Release download URL resolved to unexpected tag: {url}")


class _SafeHttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block HTTPS->HTTP downgrades BEFORE dialing and strip Authorization on cross-host redirects."""

    def __init__(self, expected_release_tag: str | None = None) -> None:
        super().__init__()
        self._expected_release_tag = expected_release_tag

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
        if self._expected_release_tag is not None:
            _assert_expected_github_release_url(newurl, self._expected_release_tag)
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


def release_tag(version: str) -> str:
    return f"livekit-ffi/v{version}"


def release_asset_url(version: str, asset_name: str) -> str:
    return f"{REPO_DOWNLOAD_URL}/{quote(release_tag(version), safe='')}/{asset_name}"


def _build_github_request(url: str, *, accept: str | None = None) -> urllib.request.Request:
    if urlsplit(url).scheme != "https":
        raise SystemExit(f"Refusing non-HTTPS URL: {url}")
    headers = {"User-Agent": "livekit-python-sdks-fetch-ffi/1.0"}
    if accept is not None:
        headers["Accept"] = accept
    req = urllib.request.Request(url, headers=headers)
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token and urlsplit(url).hostname in GITHUB_AUTH_HOSTS:
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    return req


def _fetch_github_json(
    url: str,
    *,
    timeout: int,
    opener: urllib.request.OpenerDirector,
) -> dict[str, object]:
    req = _build_github_request(url, accept="application/vnd.github+json")
    try:
        with opener.open(req, timeout=timeout) as resp:
            if urlsplit(resp.geturl()).scheme != "https":
                raise SystemExit(f"Refusing non-HTTPS final URL: {resp.geturl()}")
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        exc.close()
        raise SystemExit(f"GitHub API request failed for {url}: {exc}") from exc
    except TimeoutError as exc:
        raise SystemExit(f"Timed out querying GitHub API {url}: {exc}") from exc
    except (http.client.HTTPException, OSError, ValueError) as exc:
        raise SystemExit(f"GitHub API request failed for {url}: {exc}") from exc

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Invalid JSON from GitHub API {url}: {exc}") from exc
    if not isinstance(payload, dict):
        raise SystemExit(f"Expected JSON object from GitHub API {url}")
    return payload


def verify_release_tag_target(
    *,
    version: str,
    assets: tuple[str, ...] = MANIFEST_ASSETS,
    expected_commit: str | None = None,
    timeout: int = 120,
    opener: urllib.request.OpenerDirector | None = None,
) -> tuple[str, dict[str, str]]:
    if not SEMVER_RE.fullmatch(version):
        raise SystemExit(f"Invalid version: {version!r}")
    if expected_commit is not None and not HEX40_RE.fullmatch(expected_commit):
        raise SystemExit(
            f"Invalid expected commit SHA (must be 40 lowercase hex chars): {expected_commit!r}"
        )

    expected_tag = release_tag(version)
    http_opener = opener or urllib.request.build_opener(_SafeHttpsRedirectHandler(expected_tag))

    release_url = f"{REPO_API_URL}/releases/tags/{quote(expected_tag, safe='')}"
    release_data = _fetch_github_json(release_url, timeout=timeout, opener=http_opener)
    if release_data.get("draft") is not False:
        raise SystemExit(f"Refusing draft release for {expected_tag!r}")
    if "-" not in version and release_data.get("prerelease") is not False:
        raise SystemExit(f"Refusing prerelease tag {expected_tag!r} for stable version {version!r}")
    actual_release_tag = release_data.get("tag_name")
    if actual_release_tag != expected_tag:
        raise SystemExit(
            f"Release tag mismatch: resolved {actual_release_tag!r}, expected {expected_tag!r}"
        )

    raw_assets = release_data.get("assets")
    if not isinstance(raw_assets, list):
        raise SystemExit(f"Release {expected_tag!r} metadata is missing assets list")
    published_assets: dict[str, str] = {}
    for entry in raw_assets:
        if isinstance(entry, dict):
            name = entry.get("name")
            dl_url = entry.get("browser_download_url")
            if isinstance(name, str) and isinstance(dl_url, str):
                published_assets[name] = dl_url

    verified_urls: dict[str, str] = {}
    for asset_name in sorted(set(assets)):
        dl_url = published_assets.get(asset_name)
        if dl_url is None:
            raise SystemExit(f"Release {expected_tag!r} is missing asset {asset_name!r}")
        canonical_urls = {
            f"{REPO_DOWNLOAD_URL}/{expected_tag}/{asset_name}",
            release_asset_url(version, asset_name),
        }
        if dl_url not in canonical_urls:
            raise SystemExit(
                f"Asset {asset_name!r} download URL {dl_url!r} does not match tag {expected_tag!r}"
            )
        verified_urls[asset_name] = release_asset_url(version, asset_name)

    ref_url = f"{REPO_API_URL}/git/ref/tags/{quote(expected_tag, safe='/')}"
    ref_data = _fetch_github_json(ref_url, timeout=timeout, opener=http_opener)
    expected_ref = f"refs/tags/{expected_tag}"
    if ref_data.get("ref") != expected_ref:
        raise SystemExit(
            f"Git tag ref mismatch: got {ref_data.get('ref')!r}, expected {expected_ref!r}"
        )

    obj = ref_data.get("object")
    commit_sha: str | None = None
    for _ in range(MAX_TAG_DEREF_DEPTH):
        if not isinstance(obj, dict):
            raise SystemExit(f"Malformed git object while resolving {expected_ref!r}")
        obj_type = obj.get("type")
        obj_sha = obj.get("sha")
        if not isinstance(obj_sha, str) or not HEX40_RE.fullmatch(obj_sha):
            raise SystemExit(
                f"Invalid git object SHA while resolving {expected_ref!r}: {obj_sha!r}"
            )
        if obj_type == "commit":
            commit_sha = obj_sha
            break
        if obj_type == "tag":
            tag_data = _fetch_github_json(
                f"{REPO_API_URL}/git/tags/{obj_sha}",
                timeout=timeout,
                opener=http_opener,
            )
            if tag_data.get("tag") != expected_tag:
                raise SystemExit(
                    f"Annotated tag name {tag_data.get('tag')!r} != expected {expected_tag!r}"
                )
            obj = tag_data.get("object")
            continue
        raise SystemExit(f"Unexpected git object type {obj_type!r} for {expected_ref!r}")

    if commit_sha is None:
        raise SystemExit(
            f"Exceeded max annotated tag dereference depth ({MAX_TAG_DEREF_DEPTH}) for {expected_ref!r}"
        )

    if expected_commit is not None and commit_sha != expected_commit:
        raise SystemExit(
            f"Release tag {expected_tag!r} target commit {commit_sha} != expected {expected_commit}"
        )

    cargo_url = f"{REPO_API_URL}/contents/livekit-ffi/Cargo.toml?ref={commit_sha}"
    cargo_data = _fetch_github_json(cargo_url, timeout=timeout, opener=http_opener)
    cargo_b64 = cargo_data.get("content")
    if (
        cargo_data.get("type") != "file"
        or cargo_data.get("encoding") != "base64"
        or not isinstance(cargo_b64, str)
    ):
        raise SystemExit(f"Unexpected Cargo.toml response at commit {commit_sha}")
    try:
        cargo_text = base64.b64decode(cargo_b64).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:
        raise SystemExit(f"Failed to decode Cargo.toml at commit {commit_sha}: {exc}") from exc

    cargo_version = _parse_cargo_package_version(
        cargo_text,
        f"livekit-ffi/Cargo.toml@{commit_sha}",
        expected_name="livekit-ffi",
    )
    if cargo_version != version:
        raise SystemExit(
            f"Tag {expected_tag!r} commit {commit_sha} has livekit-ffi version "
            f"{cargo_version!r}, expected {version!r}"
        )

    return commit_sha, verified_urls


def _download_to_file(
    url: str,
    dest: Path,
    *,
    timeout: int = 120,
    opener: urllib.request.OpenerDirector | None = None,
    expected_release_tag: str | None = None,
) -> None:
    req = _build_github_request(url)
    http_opener = opener or urllib.request.build_opener(
        _SafeHttpsRedirectHandler(expected_release_tag)
    )
    with http_opener.open(req, timeout=timeout) as resp:
        final_url = resp.geturl()
        if urlsplit(final_url).scheme != "https":
            raise SystemExit(f"Refusing non-HTTPS final URL: {final_url}")
        if expected_release_tag is not None:
            _assert_expected_github_release_url(final_url, expected_release_tag)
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
    expected_commit: str | None = None,
    timeout: int = 120,
    opener: urllib.request.OpenerDirector | None = None,
) -> dict[str, str]:
    if not SEMVER_RE.fullmatch(version):
        raise SystemExit(f"Invalid version: {version!r}")
    if not assets:
        raise SystemExit("No release assets specified.")
    expected_tag = release_tag(version)
    http_opener = opener or urllib.request.build_opener(_SafeHttpsRedirectHandler(expected_tag))
    _, verified_urls = verify_release_tag_target(
        version=version,
        assets=assets,
        expected_commit=expected_commit,
        timeout=timeout,
        opener=http_opener,
    )
    digests: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        for asset_name in sorted(set(assets)):
            url = verified_urls[asset_name]
            archive = tmp_root / asset_name
            try:
                _download_to_file(
                    url,
                    archive,
                    timeout=timeout,
                    opener=http_opener,
                    expected_release_tag=expected_tag,
                )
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
            except (
                http.client.HTTPException,
                OSError,
                zlib.error,
                RuntimeError,
                ValueError,
            ) as exc:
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
    expected_commit: str | None = None,
    timeout: int = 120,
    opener: urllib.request.OpenerDirector | None = None,
) -> dict[str, str]:
    digests = collect_release_digests(
        version=version,
        assets=assets,
        expected_commit=expected_commit,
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
    ap.add_argument(
        "--expected-commit",
        default=None,
        help="Expected 40-char git commit SHA that the livekit-ffi release tag must resolve to.",
    )
    args = ap.parse_args(argv)

    if args.update_manifest:
        if args.output is not None or args.plat is not None or args.arch is not None or args.strict:
            ap.error(
                "--update-manifest cannot be combined with --output, --platform, --arch, or --strict"
            )
    else:
        if args.expected_commit is not None:
            ap.error("--expected-commit requires --update-manifest")
        if args.output is None:
            ap.error("--output is required unless --update-manifest is set")

    version = args.version or read_cargo_version(DEFAULT_CARGO)
    if not SEMVER_RE.fullmatch(version):
        raise SystemExit(f"Invalid version: {version!r}")

    if args.update_manifest:
        update_manifest(
            manifest_path=args.manifest,
            version=version,
            expected_commit=args.expected_commit,
        )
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

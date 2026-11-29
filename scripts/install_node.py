"""Install the pinned Node.js and npm for this repository without a version manager.

Only the Python standard library is used, so a fresh host needs python3 and network access:
no nvm, no preinstalled Node.js or npm, and no curl or tar. The pinned versions come from
`.node-version` and `.npm-version`; the archive is verified against the published
SHASUMS256.txt and installed under `${OCTOPUS_TOOLS_DIR:-<repository>/.tools}` where
`scripts/env.sh` already looks for it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from build_support import (  # noqa: E402
    environment_with_tools,
    find_executable,
    publish_directory,
    remove_tree,
)

DISTRIBUTION = "https://nodejs.org/dist"


def read_pin(name: str) -> str:
    value = (ROOT / name).read_text(encoding="utf-8").strip().lstrip("v")
    if not value:
        raise RuntimeError(f"Could not read a version from {ROOT / name}")
    return value


def host_platform() -> tuple[str, bool]:
    system = platform.system()
    machine = platform.machine().lower()
    architecture = {
        "x86_64": "x64",
        "amd64": "x64",
        "aarch64": "arm64",
        "arm64": "arm64",
    }.get(machine)
    operating_system = {
        "Linux": "linux",
        "Darwin": "darwin",
        "Windows": "win",
    }.get(system)
    if operating_system is None or architecture is None:
        raise RuntimeError(
            f"No official Node.js archive for {system} {machine}. Check README.md."
        )
    if operating_system == "win" and architecture == "arm64":
        raise RuntimeError("Node.js publishes no Windows arm64 archive; use x64 emulation.")
    return f"{operating_system}-{architecture}", operating_system == "win"


def archive_format(windows: bool) -> str:
    if windows:
        return "zip"
    try:
        import lzma  # noqa: F401
    except ImportError:
        return "tar.gz"
    return "tar.xz"


def download(url: str, destination: Path) -> None:
    print(f"Downloading {url}...", flush=True)
    with urllib.request.urlopen(url, timeout=120) as response:
        with destination.open("wb") as handle:
            shutil.copyfileobj(response, handle, length=1024 * 1024)


def expected_digest(sumfile: Path, archive_name: str) -> str:
    for line in sumfile.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[1].lstrip("*") == archive_name:
            return fields[0].lower()
    raise RuntimeError(f"The published SHASUMS256.txt has no entry for {archive_name}.")


def verify_digest(archive: Path, expected: str) -> None:
    digest = hashlib.sha256()
    with archive.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    actual = digest.hexdigest()
    if actual != expected:
        raise RuntimeError(
            f"Checksum mismatch for {archive.name}: expected {expected}, found {actual}."
        )


def extract_tar_without_filter(bundle: tarfile.TarFile, root: Path) -> None:
    """Reject archive members that would write outside the extraction directory."""
    resolved_root = root.resolve()
    for member in bundle.getmembers():
        name = Path(member.name)
        if name.is_absolute() or ".." in name.parts:
            raise RuntimeError(f"Unsafe path in the Node.js archive: {member.name}")
        if member.issym() or member.islnk():
            link = Path(member.linkname)
            if link.is_absolute():
                raise RuntimeError(f"Unsafe link in the Node.js archive: {member.name}")
            anchor = root / name.parent if member.issym() else root
            target = os.path.normpath(anchor / link)
            if not Path(target).is_relative_to(resolved_root):
                raise RuntimeError(f"Unsafe link in the Node.js archive: {member.name}")
    bundle.extractall(root)


def extract(archive: Path, staging: Path, extension: str) -> Path:
    root = staging / "unpacked"
    root.mkdir(parents=True)
    if extension == "zip":
        with zipfile.ZipFile(archive) as package:
            resolved_root = root.resolve()
            for member in package.infolist():
                target = (root / member.filename).resolve()
                if not target.is_relative_to(resolved_root):
                    raise RuntimeError(
                        f"Unsafe path in the Node.js archive: {member.filename}"
                    )
            package.extractall(root)
    else:
        with tarfile.open(archive, mode="r:*") as bundle:
            if hasattr(tarfile, "data_filter"):
                bundle.extractall(root, filter="data")
            else:  # Python 3.11.0-3.11.3 have no extraction filters.
                extract_tar_without_filter(bundle, root)
    unpacked = [path for path in root.iterdir() if path.is_dir()]
    if len(unpacked) != 1:
        raise RuntimeError(f"Unexpected Node.js archive layout under {root}.")
    return unpacked[0]


def mark_executables(install_dir: Path) -> None:
    for relative in ("bin/node", "bin/npm", "bin/npx", "bin/corepack"):
        executable = install_dir / relative
        if executable.is_file() or executable.is_symlink():
            mode = executable.stat().st_mode
            executable.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def tool_paths(install_dir: Path, windows: bool) -> dict[str, Path]:
    """Return the installed node binary, its npm launcher and the npm CLI entry point."""
    if windows:
        return {
            "node": install_dir / "node.exe",
            "npm": install_dir / "npm.cmd",
            "npm_cli": install_dir / "node_modules" / "npm" / "bin" / "npm-cli.js",
        }
    return {
        "node": install_dir / "bin" / "node",
        "npm": install_dir / "bin" / "npm",
        "npm_cli": install_dir / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js",
    }


def node_version(node: Path) -> str:
    result = subprocess.run(
        [str(node), "--version"], check=True, capture_output=True, text=True
    )
    return result.stdout.strip().lstrip("v")


def npm_version(node: Path, npm_cli: Path, environment: dict[str, str]) -> str:
    result = subprocess.run(
        [str(node), str(npm_cli), "--version"],
        check=True,
        capture_output=True,
        text=True,
        env=environment,
    )
    return result.stdout.strip()


def bundled_npm_version(install_dir: Path, windows: bool) -> str | None:
    parts: tuple[str, ...] = ("node_modules", "npm", "package.json")
    if not windows:
        parts = ("lib", *parts)
    manifest = install_dir.joinpath(*parts)
    if not manifest.is_file():
        return None
    version = json.loads(manifest.read_text(encoding="utf-8")).get("version")
    return version if isinstance(version, str) else None


def ensure(tools_dir: Path | None = None, *, force: bool = False) -> dict[str, Path]:
    """Install the pinned Node.js and npm, then return their paths."""
    pinned_node = read_pin(".node-version")
    pinned_npm = read_pin(".npm-version")
    platform_tag, windows = host_platform()
    extension = archive_format(windows)
    archive_name = f"node-v{pinned_node}-{platform_tag}.{extension}"
    tools = (tools_dir or Path(os.environ.get("OCTOPUS_TOOLS_DIR", ROOT / ".tools"))).resolve()
    install_dir = tools / f"node-v{pinned_node}-{platform_tag}"
    paths = tool_paths(install_dir, windows)

    if not force and paths["node"].is_file() and node_version(paths["node"]) == pinned_node:
        print(f"Node.js {pinned_node} is already installed: {install_dir}")
    else:
        tools.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{archive_name}.", dir=tools))
        try:
            archive = staging / archive_name
            sumfile = staging / "SHASUMS256.txt"
            download(f"{DISTRIBUTION}/v{pinned_node}/{archive_name}", archive)
            download(f"{DISTRIBUTION}/v{pinned_node}/SHASUMS256.txt", sumfile)
            verify_digest(archive, expected_digest(sumfile, archive_name))
            print(f"Verifying and unpacking into {tools}...", flush=True)
            unpacked = extract(archive, staging, extension)
            backup = tools / f".{install_dir.name}.backup"
            publish_directory(unpacked, install_dir, backup, retain_backup=False)
        finally:
            remove_tree(staging)
        if not windows:
            mark_executables(install_dir)

    for label in ("node", "npm_cli"):
        if not paths[label].is_file():
            raise RuntimeError(f"Node.js installation is incomplete: {paths[label]}")

    environment = environment_with_tools(dict(os.environ), [str(paths["node"])])
    environment["npm_config_cache"] = str(tools / "npm-cache")
    print(f"Node.js v{node_version(paths['node'])}")
    if bundled_npm_version(install_dir, windows) != pinned_npm:
        print(f"Installing npm {pinned_npm}...", flush=True)
        subprocess.run(
            [
                str(paths["node"]),
                str(paths["npm_cli"]),
                "install",
                "--global",
                "--no-audit",
                "--no-fund",
                f"npm@{pinned_npm}",
            ],
            cwd=ROOT,
            env=environment,
            check=True,
        )
    print(f"npm {npm_version(paths['node'], paths['npm_cli'], environment)}")
    return {"directory": install_dir, **paths}


def describe(result: dict[str, Path]) -> None:
    host_node = find_executable("node")
    host_npm = find_executable("npm")
    if os.name == "nt":
        print(f"Add {result['directory']} to PATH, then rerun setup.")
    elif host_node and Path(host_node) == result["node"] and host_npm:
        print("Node.js and npm are already on PATH.")
    else:
        print("Run 'source scripts/env.sh' in this shell to put them on PATH.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--force", action="store_true", help="reinstall even when the pinned version is present"
    )
    parser.add_argument(
        "--tools-dir",
        type=Path,
        default=None,
        help="tool directory used by scripts/env.sh "
        "(default: $OCTOPUS_TOOLS_DIR or this repository's .tools)",
    )
    args = parser.parse_args()
    describe(ensure(args.tools_dir, force=args.force))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, urllib.error.URLError, OSError, subprocess.CalledProcessError) as error:
        print(f"Node.js installation failed: {error}", file=sys.stderr)
        raise SystemExit(1) from None  # The message above is the whole report.

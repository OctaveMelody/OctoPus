"""Create this repository's locked runtime or native-build environment."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from build_support import environment_with_tools, find_executable  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-only", action="store_true", help="skip native build tools")
    args = parser.parse_args()

    uv = find_executable("uv")
    if not uv:
        hint = (
            "Install uv and add it to PATH."
            if os.name == "nt"
            else "Run 'source scripts/env.sh' for local tools. "
            "If uv is missing, run 'bash scripts/install-uv.sh' first."
        )
        raise RuntimeError(f"uv was not found on PATH. {hint} Rerun this setup script.")
    tools: list[str | None] = [uv]
    npm = node = cargo = ""
    if not args.runtime_only:
        node = find_executable("node") or ""
        npm = find_executable("npm") or ""
        cargo = find_executable("cargo") or ""
        missing = [
            name for name, value in (("node", node), ("npm", npm), ("cargo", cargo))
            if not value
        ]
        if missing:
            raise RuntimeError(
                "Native setup requires these tools on PATH: " + ", ".join(missing)
                + ". Install the pinned host tools listed in ENVIRONMENT.md first."
            )
        tools.extend((node, npm, cargo))
    environment = environment_with_tools(dict(os.environ), tools)
    if not args.runtime_only:
        expected_node = (ROOT / ".node-version").read_text(encoding="utf-8").strip()
        actual_node = subprocess.check_output(
            [node, "--version"], text=True, env=environment
        ).strip().removeprefix("v")
        if actual_node != expected_node:
            raise RuntimeError(
                f"Node.js {expected_node} is pinned for this environment; found {actual_node}."
            )
        expected_npm = (ROOT / ".npm-version").read_text(encoding="utf-8").strip()
        actual_npm = subprocess.check_output(
            [npm, "--version"], text=True, env=environment
        ).strip()
        if actual_npm != expected_npm:
            raise RuntimeError(
                f"npm {expected_npm} is pinned for this environment; found {actual_npm}."
            )

    command = [uv, "sync", "--locked", "--extra", "transcription"]
    if not args.runtime_only:
        command.extend(("--extra", "desktop-build"))
    subprocess.run(command, cwd=ROOT, env=environment, check=True)

    if os.name == "nt":
        project_python = ROOT / ".venv" / "Scripts" / "python.exe"
    else:
        project_python = ROOT / ".venv" / "bin" / "python"
    prepare_script = ROOT / "scripts" / "prepare_ocr_models.py"
    prepare_command = [str(project_python), str(prepare_script)]
    configured_model_dir = environment.get("OCTOPUS_OCR_MODEL_DIR")
    if configured_model_dir:
        prepare_command.extend(("--output-dir", configured_model_dir))
    try:
        subprocess.run(prepare_command, cwd=ROOT, env=environment, check=True)
    except subprocess.CalledProcessError as error:
        rerun = " ".join(f'"{part}"' for part in prepare_command)
        raise RuntimeError(
            "Pinned OCR model preparation failed. Check access to the official model "
            f"host and rerun: {rerun}"
        ) from error

    if not args.runtime_only:
        subprocess.run(
            [npm, "ci", "--no-audit", "--no-fund"],
            cwd=ROOT / "ui" / "web",
            env=environment,
            check=True,
        )
        subprocess.run([cargo, "--version"], cwd=ROOT, env=environment, check=True)
    print(f"Locked Python environment ready: {ROOT / '.venv'}")


if __name__ == "__main__":
    main()

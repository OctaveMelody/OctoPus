#!/usr/bin/env bash
# Install uv into the tool directory used by scripts/env.sh.
set -euo pipefail

repository="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
tools="${OCTOPUS_TOOLS_DIR:-$repository/.tools}"
if ! command -v curl >/dev/null 2>&1; then
  printf 'curl is required to install uv. Install curl and rerun this script.\n' >&2
  exit 1
fi

mkdir -p -- "$tools/bin"
install_dir="$(cd -- "$tools/bin" && pwd)"
curl -LsSf https://astral.sh/uv/install.sh |
  UV_INSTALL_DIR="$install_dir" UV_NO_MODIFY_PATH=1 sh

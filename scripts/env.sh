# Source this file in Bash to use locally installed production build tools.
_octopus_activate_build_tools() {
  local repository tools node_pin node_dir node_bin=""
  repository="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)" || return
  tools="${OCTOPUS_TOOLS_DIR:-$repository/.tools}"
  [[ -d "$tools" ]] || return 0
  tools="$(cd -- "$tools" && pwd)" || return

  node_pin="$(<"$repository/.node-version")"
  node_pin="${node_pin#v}"
  for node_dir in "$tools/node-v$node_pin"-*; do
    if [[ -d "$node_dir/bin" ]]; then
      node_bin="$node_dir/bin"
    elif [[ -x "$node_dir/node" || -f "$node_dir/node.exe" ]]; then
      node_bin="$node_dir"
    fi
    [[ -n "$node_bin" ]] && break
  done
  if [[ -z "$node_bin" ]]; then
    printf 'OctoPus: Node.js %s is not installed under %s; using the host Node.\n' \
      "$node_pin" "$tools" >&2
  fi

  export PATH="$tools/bin${node_bin:+:$node_bin}:$tools/cargo/bin:$PATH"
  if [[ -x "$tools/cargo/bin/rustup" ]]; then
    export RUSTUP_HOME="$tools/rustup"
    export CARGO_HOME="$tools/cargo"
  fi
  export npm_config_cache="$tools/npm-cache"
  export UV_CACHE_DIR="$tools/uv-cache"
  export UV_PYTHON_INSTALL_DIR="$tools/python"
}
_octopus_activate_build_tools
unset -f _octopus_activate_build_tools

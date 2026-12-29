#!/bin/bash
# Every program of the runtimes stage says its version, or this fails.
set -euo pipefail
v() { local out; out="$("$@" 2>&1)" || { echo "$*: $out" >&2; exit 1; }; echo "$1: $(grep -m 1 '[0-9]' <<< "$out")"; }
for p in python node bun pnpm just hyperfine watchexec dive act lazygit rustc cargo rustfmt cargo-clippy rust-analyzer rustup docker podman buildah skopeo git-lfs; do v "$p" --version; done
v go version; v kubectl version --client; v helm version --short; v k9s version --short; v tofu version
v ffmpeg -version; v convert -version
v keyring --list-backends

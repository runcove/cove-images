#!/bin/bash
# tools.sh <folder> <tool>...: download pinned programs for CI and check them.
set -euo pipefail
to="${1:?usage: tools.sh <folder> <tool>...}"; shift
mkdir -p "$to"
T="$(mktemp -d)" && [ -d "$T" ] || exit 1
trap 'rm -rf "$T"' EXIT
G=https://github.com
# Three of them also run on arm64. syft is the version that is built into this grype: the two change together,
# and then tests/scan-folder-real.py is run by hand.
arm64=""; [[ "${COVE_MACHINE:-$(uname -m)}" != aarch64 ]] || arm64=-arm64
for tool in "$@"; do
    case "$tool$arm64" in
        actionlint) url=$G/rhysd/actionlint/releases/download/v1.7.12/actionlint_1.7.12_linux_amd64.tar.gz
            sha=8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8 ;;
        zizmor) url=$G/zizmorcore/zizmor/releases/download/v1.33.1/zizmor-x86_64-unknown-linux-gnu.tar.gz
            sha=3e6a301c7a820a2501915f5a9de8c0486da82bdec7965f068477538a98743d43 ;;
        grype) url=$G/anchore/grype/releases/download/v0.124.0/grype_0.124.0_linux_amd64.tar.gz
            sha=eac3d7bfde660dcf286c32da3e470e1dd957fe5fe31bf4b32967587b35fb28fe ;;
        syft) url=$G/anchore/syft/releases/download/v1.58.0/syft_1.58.0_linux_amd64.tar.gz
            sha=8bf6b1b9f1cd0b9eaca595f8f4b45f5d2815850a5b0f78d31fac0023772d24e8 ;;
        gitleaks) url=$G/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz
            sha=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb ;;
        grype-arm64) url=$G/anchore/grype/releases/download/v0.124.0/grype_0.124.0_linux_arm64.tar.gz
            sha=aa47fcf12b17facbb55c7d620ce2eb819e2bc4a2fd3f1b5a67c416532cb5f145 ;;
        syft-arm64) url=$G/anchore/syft/releases/download/v1.58.0/syft_1.58.0_linux_arm64.tar.gz
            sha=3d9c44f7ce58599d3bd81461dfec1db79d0df5590485376831b079896448b1e2 ;;
        gitleaks-arm64) url=$G/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_arm64.tar.gz
            sha=e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080 ;;
        *) echo "tools: no pin for $tool$arm64" >&2; exit 1 ;;
    esac
    curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 -o "$T/$tool.tar.gz" "$url"
    echo "$sha  $T/$tool.tar.gz" | sha256sum -c --quiet -
    mkdir "$T/$tool"
    tar -xzf "$T/$tool.tar.gz" -C "$T/$tool" --no-same-owner
    install -m 0755 "$(find "$T/$tool" -type f -name "$tool" -print -quit)" "$to/$tool"
done

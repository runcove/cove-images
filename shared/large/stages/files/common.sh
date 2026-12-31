# shellcheck shell=bash
# common.sh: read by the scripts beside it, which run in the image while a stage is built.
set -euo pipefail
shopt -s inherit_errexit
RUN="$(cd "$(dirname "$0")" && pwd)"
# shellcheck disable=SC2034 # for the scripts that read this
PINS="$RUN/pins"
# What differs for the other processor type is in a folder of its own.
# shellcheck disable=SC2034
case "$(uname -m)" in
    x86_64) OWN="$PINS" CPU=x86_64 X64=x64 AMD64=amd64 ;;
    aarch64) OWN="$PINS/arm64" CPU=aarch64 X64=arm64 AMD64=arm64 ;;
    *) echo "x86_64 and aarch64 only" >&2; exit 1 ;;
esac
umask 022
tmp="$(mktemp -d)" && [ -e "$tmp" ] || { echo "mktemp failed" >&2; exit 1; }
trap 'rm -rf "$tmp"' EXIT
retry() { local i; for i in 1 2 3; do "$@" && return 0; sleep $((i * 5)); done; return 1; }
fetch() { # <url> <sha256> <file>
    retry curl -fsSL --proto =https --proto-redir =https -o "$3" "$1"
    echo "$2  $3" | sha256sum -c --quiet - || { echo "$1 is not the pinned file" >&2; exit 1; }
}

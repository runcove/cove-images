#!/bin/bash
# cosign.sh <file>: download the pinned cosign for this machine's processor (shared/large/pins/cosign.env, and
# pins/arm64/cosign.env on arm64) as that file and check it.
set -euo pipefail
pins="$(dirname "$0")/../shared/large/pins"
# shellcheck source=/dev/null
. "$pins/cosign.env"
case "${COVE_MACHINE:-$(uname -m)}" in
    x86_64) ;;
    aarch64)
        # shellcheck source=/dev/null
        . "$pins/arm64/cosign.env" ;;
    *) echo "cosign.sh: x86_64 and aarch64 only" >&2; exit 1 ;;
esac
curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 -o "${1:?usage: cosign.sh <file>}" "$COSIGN_URL"
echo "$COSIGN_SHA256  $1" | sha256sum -c --quiet -
chmod 0755 "$1"

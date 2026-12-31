#!/bin/bash
# cosign.sh <file>: download the pinned cosign (shared/large/pins/cosign.env) as that file and check it.
set -euo pipefail
. "$(dirname "$0")/../shared/large/pins/cosign.env"
curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 -o "${1:?usage: cosign.sh <file>}" "$COSIGN_URL"
echo "$COSIGN_SHA256  $1" | sha256sum -c --quiet -
chmod 0755 "$1"

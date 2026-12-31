#!/bin/bash
# crush-signature.sh <crush.env>: Crush's release has a list of checksums that its own release workflow signed.
# The pinned file must be on it. The program itself isn't fetched.
# shellcheck source-path=SCRIPTDIR source=../files/common.sh
. "$(dirname "$0")/common.sh"
# shellcheck source=/dev/null
. "$PINS/cosign.env"
# shellcheck source=/dev/null
[[ "$CPU" != aarch64 ]] || . "$OWN/cosign.env"
# shellcheck source=/dev/null
. "$1"
fetch "$COSIGN_URL" "$COSIGN_SHA256" "$tmp/cosign"; chmod 755 "$tmp/cosign"
for f in checksums.txt checksums.txt.sigstore.json; do
    retry curl -fsSL --proto =https --proto-redir =https -o "$tmp/$f" "${URL%/*}/$f"
done
HOME="$tmp" "$tmp/cosign" verify-blob --bundle "$tmp/checksums.txt.sigstore.json" --certificate-oidc-issuer https://token.actions.githubusercontent.com \
    --certificate-identity "https://github.com/charmbracelet/crush/.github/workflows/release.yml@refs/tags/v$VERSION" "$tmp/checksums.txt"
grep -qxF "$SHA256  ${URL##*/}" "$tmp/checksums.txt" || { echo "Crush's signed list does not name the pinned file" >&2; exit 1; }
echo "Crush $VERSION: its maker's signature is right"

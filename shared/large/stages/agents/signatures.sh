# shellcheck shell=bash
# signatures.sh, read by install.sh: whether a file is what its maker's own release workflow built. Who the maker is
# stands here and in install.sh, never in the pins: those may be written by a night.
# shellcheck source-path=SCRIPTDIR source=../files/common.sh

ISSUER=https://token.actions.githubusercontent.com
cosign() { # fetched once, the program that also checks the base image
    if [[ ! -x "${tmp:?}/cosign" ]]; then
        # shellcheck source=/dev/null
        . "$PINS/cosign.env"
        # shellcheck source=/dev/null
        [[ "$CPU" != aarch64 ]] || . "$OWN/cosign.env"
        fetch "$COSIGN_URL" "$COSIGN_SHA256" "$tmp/cosign.new"; chmod 755 "$tmp/cosign.new"; mv "$tmp/cosign.new" "$tmp/cosign"
    fi
    HOME="$tmp" "$tmp/cosign" "$@"
}
# built_by <file> <name> <repository> <ref>: pins/agents/signed/<name>.json is the statement that the release workflow
# signed about the files it built, as GitHub or npm publishes it. It lies beside the pins, since GitHub's address
# for it answers only 60 times an hour. Without the signature, or with another file, it is worth nothing.
built_by() {
    cosign verify-blob-attestation --bundle "$PINS/agents/signed/$2.json" --type slsaprovenance1 --certificate-oidc-issuer "$ISSUER" \
        --certificate-identity "https://github.com/$3/.github/workflows/release.yml@$4" "$1" \
        || { echo "$2 is not the file that $3 built at $4" >&2; exit 1; }
    echo "$2: built by the release workflow of $3"
}
# crush_signed <crush.env>: Crush's release has a list of checksums that its own release workflow signed. The pinned
# file must be on it. The program itself isn't fetched.
crush_signed() {
    local VERSION URL SHA256 f
    # shellcheck source=/dev/null
    VERSION="$(. "$1"; echo "$VERSION")" URL="$(. "$1"; echo "$URL")" SHA256="$(. "$1"; echo "$SHA256")"
    for f in checksums.txt checksums.txt.sigstore.json; do
        retry curl -fsSL --proto =https --proto-redir =https -o "$tmp/$f" "${URL%/*}/$f"
    done
    cosign verify-blob --bundle "$tmp/checksums.txt.sigstore.json" --certificate-oidc-issuer "$ISSUER" \
        --certificate-identity "https://github.com/charmbracelet/crush/.github/workflows/release.yml@refs/tags/v$VERSION" "$tmp/checksums.txt"
    grep -qxF "$SHA256  ${URL##*/}" "$tmp/checksums.txt" || { echo "Crush's signed list does not name the pinned file" >&2; exit 1; }
    echo "Crush $VERSION: its maker's signature is right"
}

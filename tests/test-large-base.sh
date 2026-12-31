#!/bin/bash
# test-large-base.sh <image folder>: fetch-base.sh stops at a wrong digest, a wrong signer, a wrong
# program to check with, and a part that is not what its digest says. Needs the network; the whole base is not fetched.
set -euo pipefail
cd "$(dirname "$0")/.."
IMAGE="${1:?usage: test-large-base.sh <image folder>}" fails=0
T="$(mktemp -d)" && [[ -d "$T" ]] || exit 1
trap 'rm -rf "$T"' EXIT
# A curl that spoils what comes from the registry by one byte, for the last case.
mkdir "$T/bin"
cat > "$T/bin/curl" <<S
#!/bin/bash
$(command -v curl) "\$@" || exit
out="" registry=0
while [[ \$# -gt 0 ]]; do case "\$1" in -o) out="\$2" ;; https://ghcr.io/v2/*) registry=1 ;; esac; shift; done
[[ "\$registry" = 0 || -z "\$out" ]] || echo >> "\$out"
S
chmod 0755 "$T/bin/curl"

# The cases need nothing of each other: four run at once, and each that is as it should be leaves a file.
tried=0
try() { tried=$((tried + 1)); while [[ "$(jobs -rp | wc -l)" -ge 4 ]]; do wait -n || true; done; one "$@" & }
one() { # <name> <text the refusal must hold> <file> <sed expression> [<PATH>]
    mkdir -p "$T/$1/image"; cp -r shared/large "$T/$1/large"; cp "$IMAGE/image.env" "$T/$1/image/"
    sed -i "$4" "$T/$1/$3"
    if PATH="${5:-$PATH}" bash "$T/$1/large/fetch-base.sh" "$T/$1/image" "$T/$1/out" > "$T/$1/log" 2>&1; then
        echo "FAIL: $1 was taken"
    elif ! grep -q -- "$2" "$T/$1/log" || [[ -e "$T/$1/out/golden.raw" ]]; then
        echo "FAIL: $1 stopped for another reason, or too late"; tail -5 "$T/$1/log"
    else
        echo "ok: $1 ($(grep -m 1 -o -e "$2.*" "$T/$1/log" | cut -c1-100))"; touch "$T/$1/ok"
    fi
}
try wrong-digest "no signatures found" image/image.env "s/^BASE_DIGEST=.*/BASE_DIGEST=sha256:$(printf '0%.0s' {1..64})/"
try wrong-signer "no matching CertificateIdentity found" large/pins/cosign.env 's|publish.yml@|build.yml@|'
try wrong-branch "no matching CertificateIdentity found" large/pins/cosign.env 's|refs/heads/main|refs/heads/other|'
# The loaded images are signed by the other workflow. This one is taken with it, up to the spoiled part, and not without.
loaded="s/^BASE=.*/BASE=ubuntu-2604-loaded/; s/^BASE_DIGEST=.*/BASE_DIGEST=sha256:40ca9b9ba4aac88b6ea4df1275bd1e93b0d52e54be1714d45f9ddd1657baa4e1/"
try loaded-by-default "no matching CertificateIdentity found" image/image.env "$loaded"
try loaded-by-its-workflow "is not what its digest says" image/image.env "$loaded; \$ a BASE_WORKFLOW=publish-large.yml" "$T/bin:$PATH"
try slim-by-the-other "no matching CertificateIdentity found" image/image.env '$ a BASE_WORKFLOW=publish-large.yml'
try third-workflow "is publish.yml or publish-large.yml, not build.yml" image/image.env '$ a BASE_WORKFLOW=build.yml'
try wrong-name "missing or incorrect annotation" large/fetch-base.sh 's|-a name="cove-|-a name="other-|'
try wrong-program "cosign is not the pinned program" large/pins/cosign.env "s/^COSIGN_SHA256=.*/COSIGN_SHA256=$(printf '0%.0s' {1..64})/"
try spoiled-part "is not what its digest says" image/image.env '' "$T/bin:$PATH"
wait; [[ "$(find "$T" -mindepth 2 -maxdepth 2 -name ok | wc -l)" = "$tried" ]] || { echo "FAIL: not all $tried cases were ok"; fails=1; }
# The checking program is the one the images are signed with.
# shellcheck source=/dev/null
. shared/large/pins/cosign.env
if grep -qF "COSIGN: $COSIGN_URL" .github/workflows/publish.yml && grep -qF "COSIGN_SHA256: $COSIGN_SHA256" .github/workflows/publish.yml; then
    echo "ok: the same cosign as in publish.yml"
else
    echo "FAIL: another cosign than in publish.yml"; fails=1
fi
exit "$fails"

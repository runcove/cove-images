#!/bin/bash
# check-signatures.sh <image's folder> <file.rpm>...: each package is signed with the image's key, and no other key counts.
set -euo pipefail
IMAGE="$1"; shift
# shellcheck source=/dev/null
. "$IMAGE/image.env"
key="$IMAGE/mkosi.sandbox/etc/pki/rpm-gpg/$RPM_KEY"
D="$(mktemp -d)" && [ -d "$D" ]; trap 'rm -rf "$D"' EXIT
mapfile -t have < <(gpg --homedir "$D" --show-keys --with-colons "$key" 2>/dev/null | awk -F: '$1 == "pub" { p = 1 } $1 == "fpr" && p { print $10; p = 0 }')
[[ "${have[*]}" == "$RPM_KEY_FINGERPRINT" ]] || { echo "check-signatures: $RPM_KEY is not the key ${RPM_KEY_FINGERPRINT}, but: ${have[*]}" >&2; exit 1; }
rpmkeys --dbpath "$D/db" --import "$key"
[[ $# -gt 0 ]] || { echo "check-signatures: no packages" >&2; exit 1; }
# _pkgverify_level: an unsigned package is an error, not only a wrongly signed one.
printf '%s\0' "$@" | xargs -0 -n 200 rpmkeys --dbpath "$D/db" --define '_pkgverify_level all' --checksig > "$D/out" || { grep -v ' OK$' "$D/out" >&2; exit 1; }
[[ "$(grep -c ': digests signatures OK$' "$D/out")" -eq $# ]] || { echo "check-signatures: not every package is signed:" >&2; grep -v ': digests signatures OK$' "$D/out" >&2; exit 1; }
echo "check-signatures: $# packages, each signed with $RPM_KEY_FINGERPRINT" >&2

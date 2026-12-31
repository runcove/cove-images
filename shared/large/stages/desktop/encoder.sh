#!/bin/bash
# The viewer's video encoder, x264, for a system that doesn't have it: one file of another archive (X264_* in image.env),
# by its checksum, and signed with that archive's key. Neither the archive nor its key stays in the image, so no
# upgrade in a VM changes this library, and none repairs it: a new image does.
# shellcheck source-path=SCRIPTDIR source=../files/common.sh
. "$(dirname "$0")/common.sh"
# shellcheck source=/dev/null
. "$RUN/image.env"
[[ -n "${X264_URL:-}" ]] || { echo "x264 is one of the distribution's packages"; exit 0; }
file="$tmp/${X264_URL##*/}"
fetch "$X264_URL" "$X264_SHA256" "$file"
mapfile -t have < <(gpg --homedir "$tmp" --show-keys --with-colons "$RUN/rpmfusion-free.asc" 2>/dev/null \
    | awk -F: '$1 == "pub" { p = 1 } $1 == "fpr" && p { print $10; p = 0 }')
[[ "${have[*]}" == "$X264_KEY_FINGERPRINT" ]] || { echo "encoder: the key is not $X264_KEY_FINGERPRINT, but: ${have[*]}" >&2; exit 1; }
rpmkeys --dbpath "$tmp/db" --import "$RUN/rpmfusion-free.asc"
rpmkeys --dbpath "$tmp/db" --define '_pkgverify_level all' --checksig "$file" | grep -q ': digests signatures OK$' \
    || { echo "encoder: ${file##*/} is not signed with $X264_KEY_FINGERPRINT" >&2; exit 1; }
# Checked just now, with a key that the image's own rpm doesn't have.
rpm -i --nosignature "$file"
[[ "$(rpm -qa 'x264*')" == "$(basename "$file" .rpm)" ]] || { echo "encoder: more than one package of x264" >&2; exit 1; }
! grep -rqi rpmfusion /etc/yum.repos.d /etc/pki/rpm-gpg || { echo "encoder: the other archive is in the image" >&2; exit 1; }

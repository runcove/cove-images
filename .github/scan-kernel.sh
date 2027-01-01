#!/bin/bash
# scan-kernel.sh <grype> <tree>: look up the kernel of an unpacked Debian image in Debian's own data.
# Debian signs its kernel in a package of its own (source linux-signed-amd64), which grype doesn't match with what Debian
# publishes for `linux`. Both have the same version. Ubuntu's kernel is found by its package linux-modules-<version>, in the
# image's own scan; here only the question whether grype knows Ubuntu's repairs at all, asked with an openssl that is far too old.
# Fedora's and Rocky's packages, the kernel among them, are in the image's own scan. Nothing found there is normal for new packages, so here
# only one question: does grype know their repairs at all? It must, for a kernel that is far too old.
# Stops at a high or critical finding that has a fix, and when no kernel is found.
set -euo pipefail
grype="${1:?usage: scan-kernel.sh <grype> <tree>}" tree="${2:?usage: scan-kernel.sh <grype> <tree>}"
field() { sed -n "s/^$1=\"\{0,1\}\([^\"]*\)\"\{0,1\}\$/\1/p" "$tree/etc/os-release"; }
os="$(field ID) $(field VERSION_ID)"
case "${os% *}" in
    debian) ;;
    ubuntu)
        old="$("$grype" "pkg:deb/ubuntu/openssl@1.0-1?arch=amd64&distro=${os/ /-}" -q -o json < /dev/null)"
        known="$(jq '[.matches[] | select(.vulnerability.fix.state == "fixed")] | length' <<< "$old")"
        [ "$known" -gt 0 ] || { echo "scan-kernel: no repairs known of $os, so the image's own scan is blind" >&2; exit 1; }
        echo "scan-kernel: ubuntu: $known repairs of an old openssl known; the kernel is in the image's own scan"; exit 0 ;;
    fedora | rocky)
        old="$("$grype" "pkg:rpm/${os% *}/kernel-core@1.0-1?arch=x86_64&distro=${os/ /-}&upstream=kernel-1.0-1.src.rpm" -q -o json < /dev/null)"
        known="$(jq '.matches | length' <<< "$old")"
        [ "$known" -gt 0 ] || { echo "scan-kernel: nothing known of $os, so the image's own scan is blind" >&2; exit 1; }
        echo "scan-kernel: ${os% *}: $known repairs of the kernel known; it is in the image's own scan"; exit 0 ;;
    *) echo "scan-kernel: '${os% *}': nobody has checked yet how its kernel can be looked up" >&2; exit 1 ;;
esac
versions="$(awk -v RS= -F'\n' '/^Package: linux-image-[0-9]/ && /\nStatus: install ok installed\n/ {
    for (i = 1; i <= NF; i++) if ($i ~ /^Version: /) print substr($i, 10) }' "$tree/var/lib/dpkg/status" | sort -u)"
[ -n "$versions" ] || { echo "scan-kernel: no installed kernel package in the image" >&2; exit 1; }
while read -r version; do
    [[ $version =~ ^[0-9][0-9A-Za-z.+~-]*$ ]] || { echo "scan-kernel: odd version '$version'" >&2; exit 1; }
    found="$("$grype" "pkg:deb/debian/linux@${version//+/%2B}?distro=debian-${os#* }" -q -o json < /dev/null)"
    known="$(jq '.matches | length' <<< "$found")"
    # Every kernel has open findings: none at all would mean that this lookup no longer works.
    [ "$known" -gt 0 ] || { echo "scan-kernel: linux $version: nothing known at all; does the lookup still work?" >&2; exit 1; }
    fixed="$(jq -r '.matches[].vulnerability | select(.fix.state == "fixed" and (.severity | IN("High", "Critical")))
        | "\(.id) \(.severity), fixed in \(.fix.versions | join(", "))"' <<< "$found" | sort -u)"
    echo "scan-kernel: linux $version: $known known, $(grep -c . <<< "$fixed" || true) of them high or critical with a fix"
    [ -z "$fixed" ] || { echo "$fixed"; exit 1; }
done <<< "$versions"

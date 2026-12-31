#!/bin/bash
# test-large-release.sh: what the desktop stage's release.sh must refuse, with small made-up files and without
# an image: a file that isn't the pinned one, brought along or downloaded, a missing licence text, and a screen
# server built for another X server than the image's.
set -euo pipefail
stage="$(cd "$(dirname "$0")/../shared/large/stages" && pwd)" fails=0
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/run/release" "$T/bin" "$T/made/voxl-debian-13-amd64" "$T/made/xvfb-debian-13-amd64"
cp "$stage/desktop/release.sh" "$stage/files/common.sh" "$T/run/"
printf 'SYSTEM=Debian\nOS_VERSION=13\n' > "$T/run/image.env"
for f in LICENSE GPL-2 GPL-3 x264-copyright SOURCES; do echo text > "$T/made/voxl-debian-13-amd64/$f"; done
for f in copyright SOURCES; do echo text > "$T/made/xvfb-debian-13-amd64/$f"; done
echo version=1.0 > "$T/made/voxl-debian-13-amd64/manifest"
echo source_version=2:21.1-1 > "$T/made/xvfb-debian-13-amd64/manifest"
# Stand-ins: the image's X server is $HAVE, and a download gives the files of $T/net.
printf '#!/bin/sh\necho "$HAVE"\n' > "$T/bin/dpkg-query"
printf '#!/bin/sh\nfor a; do url="$a"; [ "$last" != -o ] || out="$a"; last="$a"; done\nexec cp "%s/net/${url##*/}" "$out"\n' "$T" > "$T/bin/curl"
chmod +x "$T/bin/"*
pack() { # make the two files and pin them
    rm -rf "$T/net"; mkdir "$T/net"
    for p in voxl xvfb; do tar -C "$T/made" -czf "$T/net/$p-debian-13-amd64.tar.gz" "$p-debian-13-amd64"; done
    printf 'RELEASE_URL=https://example.invalid\nVOXL_VERSION=1.0\nSHA256SUMS="\n%s\n"\n' "$(cd "$T/net" && sha256sum ./* | sed 's#\./##')" > "$T/run/release.env"
}
try() { # <name> <text the refusal must hold> <the image's X server>
    local out rc=0
    rm -rf "$T/doc"
    out="$(PATH="$T/bin:$PATH" HAVE="$3" DESKTOP_DOC="$T/doc" bash "$T/run/release.sh" 2>&1)" || rc=$?
    if [[ "$rc" -ne 0 && "$out" == *"$2"* ]]; then echo "ok: $1"; else echo "FAIL: $1: $rc $out"; fails=1; fi
}
pack
try "another X server version is refused" "was built for X server 2:21.1-1, and the image has 2:21.1-2" 2:21.1-2
try "no X server is refused" "was built for X server" ""
# The right one passes every check, and stops at the program, which these files don't have.
try "the same version goes on to the program" "install: cannot" 2:21.1-1
echo more >> "$T/net/xvfb-debian-13-amd64.tar.gz"
try "a changed download is refused" "xvfb-debian-13-amd64.tar.gz is not the pinned file" 2:21.1-1
cp "$T/net/"* "$T/run/release/"; rm -r "$T/net"
try "a changed file brought along is refused" "xvfb-debian-13-amd64.tar.gz is not the pinned file" 2:21.1-1
# On arm64 it asks for that type's files, and takes no others.
rm "$T/run/release/"*; pack
printf '#!/bin/sh\necho aarch64\n' > "$T/bin/uname"; chmod +x "$T/bin/uname"
try "arm64: a release without its files is refused" "release.env has no checksum for voxl-debian-13-arm64" 2:21.1-1
for p in voxl xvfb; do
    cp -r "$T/made/$p-debian-13-amd64" "$T/made/$p-debian-13-arm64"
    tar -C "$T/made" -czf "$T/net/$p-debian-13-arm64.tar.gz" "$p-debian-13-arm64"
    sed -i "/^SHA256SUMS/a $(cd "$T/net" && sha256sum "$p-debian-13-arm64.tar.gz")" "$T/run/release.env"
done
try "arm64: its own files go on to the program" "install: cannot" 2:21.1-1
rm "$T/bin/uname"
rm "$T/made/voxl-debian-13-amd64/GPL-3"; pack
try "a missing licence text is refused" "the release has no voxl/GPL-3" 2:21.1-1

# A system with RPM packages: the X server's version comes from rpm.
printf 'SYSTEM=Debian\nOS_VERSION=13\nFAMILY=redhat\n' > "$T/run/image.env"
printf '#!/bin/sh\n[ "$1 $4" = "-q xorg-x11-server-Xvfb" ] && [ -n "$HAVE" ] && echo "$HAVE"\n' > "$T/bin/rpm"; chmod +x "$T/bin/rpm"
echo text > "$T/made/voxl-debian-13-amd64/GPL-3"; pack
try "rpm: another X server version is refused" "was built for X server 2:21.1-1, and the image has 2:21.1-2" 2:21.1-2
try "rpm: no X server is refused" "was built for X server" ""
try "rpm: the same version goes on to the program" "install: cannot" 2:21.1-1

# encoder.sh: x264 from another archive.
cp "$stage/desktop/encoder.sh" "$stage/desktop/rpmfusion-free.asc" "$T/run/"
encoder() { # <name> <text it must say> <exit code> <line of image.env>...
    local out rc=0 name="$1" text="$2" want="$3"; shift 3
    printf '%s\n' "$@" > "$T/run/image.env"
    out="$(PATH="$T/bin:$PATH" bash "$T/run/encoder.sh" 2>&1)" || rc=$?
    if [[ "$rc" -eq "$want" && "$out" == *"$text"* ]]; then echo "ok: $name"; else echo "FAIL: $name: $rc $out"; fails=1; fi
}
echo text > "$T/net/x264.rpm"; sum="$(sha256sum < "$T/net/x264.rpm" | cut -d' ' -f1)" url=X264_URL=https://example.invalid/x264.rpm
encoder "a system with an x264 of its own needs nothing" "one of the distribution's packages" 0 "SYSTEM=Debian"
encoder "another x264 is refused" "x264.rpm is not the pinned file" 1 "$url" "X264_SHA256=${sum//[0-9]/0}"
encoder "another key is refused" "the key is not ABC, but: E9A491A3DE247814E7E067EAE06F8ECDD651FF2E" 1 "$url" "X264_SHA256=$sum" X264_KEY_FINGERPRINT=ABC
exit "$fails"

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
rm "$T/run/release/"*; rm "$T/made/voxl-debian-13-amd64/GPL-3"; pack
try "a missing licence text is refused" "the release has no voxl/GPL-3" 2:21.1-1
exit "$fails"

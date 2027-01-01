#!/bin/bash
# The viewer and the screen server, ready-made, from the release that release.env names. A file in the folder
# "release" beside this script stands in for its download; its checksum has to be the same one.
# The screen server is refused if it was built for another X server version than the image's own xvfb package:
# the package has its keymaps, its libraries and its security fixes.
# shellcheck source-path=SCRIPTDIR source=../files/common.sh
. "$(dirname "$0")/common.sh"
# shellcheck source=/dev/null
. "$RUN/image.env"
# shellcheck source=/dev/null
. "$RUN/release.env"
# DESKTOP_DOC is for the test only: a folder it may write to.
target="${SYSTEM,,}-$OS_VERSION" doc="${DESKTOP_DOC:-/usr/share/doc/cove-desktop}"
for program in voxl xvfb; do
    name="$program-$target-$AMD64" file="$tmp/$program.tar.gz"
    sum="$(awk -v n="$name.tar.gz" '$2 == n { print $1 }' <<< "$SHA256SUMS")"
    [[ "$sum" =~ ^[0-9a-f]{64}$ ]] || { echo "release.env has no checksum for $name" >&2; exit 1; }
    if [[ -e "$RUN/release/$name.tar.gz" ]]; then
        cp "$RUN/release/$name.tar.gz" "$file"
        echo "$sum  $file" | sha256sum -c --quiet - || { echo "$name.tar.gz is not the pinned file" >&2; exit 1; }
    else
        fetch "$RELEASE_URL/$name.tar.gz" "$sum" "$file"
    fi
    tar -xzf "$file" -C "$tmp" --no-same-owner
    [[ -s "$tmp/$name/manifest" ]] || { echo "$name.tar.gz has no manifest" >&2; exit 1; }
    mkdir -p "$doc"; [[ ! -e "$doc/$program" ]]; cp -r "$tmp/$name" "$doc/$program"
done
# The viewer as built is under the GPL, version 3; SOURCES says where the source of each program is.
for text in voxl/{LICENSE,GPL-2,GPL-3,x264-copyright,SOURCES} xvfb/{copyright,SOURCES}; do
    [[ -s "$doc/$text" ]] || { echo "the release has no $text" >&2; exit 1; }
done
value() { sed -n "s/^$2=//p" "$doc/$1/manifest"; }
[[ "$(value voxl version)" = "$VOXL_VERSION" ]] || { echo "the viewer is $(value voxl version), not $VOXL_VERSION" >&2; exit 1; }
if [[ "${FAMILY:-debian}" == redhat ]]; then
    have="$(rpm -q --qf '%{VERSION}-%{RELEASE}' xorg-x11-server-Xvfb)" || have=""
    # Which files are programs, for SELinux's labels.
    [[ -n "${DESKTOP_DOC:-}" ]] || semodule -N -i "$RUN/cove-desktop.cil"
else
    have="$(dpkg-query -W -f '${source:Version}' xvfb)"
fi
built="$(value xvfb source_version)"
[[ -n "$have" && "$have" = "$built" ]] || { echo "the screen server was built for X server $built, and the image has $have: a new release is needed" >&2; exit 1; }
# <file> <folder>: a program goes to its folder, out of the documents.
place() {
    install -D -o root -g root -m 0755 "$1" "$2/$(basename "$1")"; rm "$1"
    libs="$(ldd "$2/$(basename "$1")")"
    ! grep 'not found' <<< "$libs" >&2 || { echo "$2 misses a library" >&2; exit 1; }
}
place "$doc/voxl/voxl" "/usr/local/lib/voxl/$VOXL_VERSION"
place "$doc/xvfb/Xvfb" /usr/local/lib/cove-desktop/xvfb
ln -s "/usr/local/lib/voxl/$VOXL_VERSION/voxl" /usr/local/bin/voxl
chown -R root:root "$doc"; chmod -R u=rwX,go=rX "$doc"
[[ "$(setpriv --reuid 65534 --regid 65534 --clear-groups voxl --version)" = "voxl $VOXL_VERSION" ]] || { echo "the viewer doesn't run" >&2; exit 1; }
echo "viewer $VOXL_VERSION, screen server $have"

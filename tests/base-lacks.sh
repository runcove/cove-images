#!/bin/bash
# base-lacks.sh <the base's files> <image> <base> <digest>: which of the three things below the published image under a loaded one
# doesn't have yet, by their names in boot-test.sh, on one line. For each a warning at GitHub, which the night's watch reads too.
# The start test asks for them, and they come with the small images: in the change that brings both, the loaded ones still stand on
# the small images before it. What is looked at is the base's own files, unpacked from <digest>, and never the finished image: so one
# that lost the thing on top of a base that has it is red. Each line can go as soon as the published images have the thing.
set -euo pipefail
[[ "$#" = 4 && "$4" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "usage: base-lacks.sh <the files of the base> <image> <base> <digest>" >&2; exit 1; }
B="$1" image="$2" base="$3" digest="$4"
[[ -s "$B/etc/cove/version" && -r "$B/etc/environment" ]] || { echo "base-lacks: $B holds no image" >&2; exit 1; }
version="$(tr -cd '0-9A-Za-z.+-' < "$B/etc/cove/version")" names=()
lacks() { # <name> <the check, as boot-test.sh prints it>
    names+=("$1")
    echo "::warning title=left out::$image: the start test leaves out \"$2\", because its base $base $version ($digest) doesn't have that yet" >&2
}
grep -qx 'IS_SANDBOX=1' "$B/etc/environment" || lacks is-sandbox "IS_SANDBOX for a command over SSH"
[[ -e "$B/etc/profile.d/09-cove-few-programs.sh" ]] || lacks few-programs "programs a command over SSH and a login start"
[[ ! -e "$B/etc/apt/apt.conf.d/20packagekit" ]] || lacks packagekit-quiet "calls of apt to the masked PackageKit"
echo "${names[*]}"

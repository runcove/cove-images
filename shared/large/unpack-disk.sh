#!/bin/bash
# unpack-disk.sh <disk.raw> <dest>: copy the one ext4 partition of a disk into a new folder with
# debugfs, which needs no mount and no root beyond a user namespace's. Owners, modes and file
# capabilities are kept; other extended attributes are not. seal.sh makes SELinux's labels anew (labels.py).
set -euo pipefail
disk="$1" dest="$2"
HERE="$(cd "$(dirname "$0")" && pwd)"
[[ ! -e "$dest" ]] || { echo "unpack-disk: $dest exists" >&2; exit 1; }
start="$(sfdisk -J "$disk" | python3 -c '
import json, sys
p = json.load(sys.stdin)["partitiontable"]["partitions"]
assert len(p) == 1, "more than one partition"
print(p[0]["start"] * 512)')"
mkdir -p "$dest"
debugfs -R "rdump / $dest" "$disk?offset=$start" 2> "$dest.log" || { tail -5 "$dest.log" >&2; exit 1; }
# debugfs reports what it could not write only there.
if grep -v -e '^debugfs [0-9]' -e '^$' "$dest.log" >&2; then echo "unpack-disk: the disk was not read completely" >&2; exit 1; fi
rm "$dest.log"
python3 "$HERE/restore-bits.py" "$disk?offset=$start" "$dest"
# rdump makes links anew, with the time of this moment. They get one that is the same every day, ../tools/file-times.py's.
find "$dest" -type l -exec touch -h -d @1767225600 {} +
[[ -s "$dest/etc/passwd" && ( -s "$dest/var/lib/dpkg/status" || -s "$dest/usr/lib/sysimage/rpm/rpmdb.sqlite" ) ]] || { echo "unpack-disk: $dest is incomplete" >&2; exit 1; }

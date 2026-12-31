#!/bin/bash
# unpack.sh <disk.raw> <empty folder>: the disk's files as a folder, read without mounting it.
set -euo pipefail
offset="$(sfdisk -J "$1" | python3 -c 'import json, sys; p = json.load(sys.stdin)["partitiontable"]["partitions"]; assert len(p) == 1; print(p[0]["start"] * 512)')"
debugfs -R "rdump / $2" "$1?offset=$offset" 2> "$2.log" || { tail -5 "$2.log" >&2; exit 1; }
# debugfs reports what it could not write only there.
if grep -v -e '^debugfs [0-9]' -e '^$' "$2.log" >&2; then echo "unpack: the disk was not read completely" >&2; exit 1; fi
[[ -s "$2/etc/passwd" && ( -s "$2/var/lib/dpkg/status" || -s "$2/usr/lib/sysimage/rpm/rpmdb.sqlite" || -s "$2/var/lib/rpm/rpmdb.sqlite" ) ]] || { echo "unpack: the folder is incomplete" >&2; exit 1; }

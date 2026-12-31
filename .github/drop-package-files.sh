#!/bin/bash
# drop-package-files.sh <tree>: remove from an unpacked disk every file that is, byte for byte, one of a
# package, and the compiled copies Python made of those. What stays is what the search for secrets
# has to read. Works on a copy: the tree is of no use for anything else afterwards.
set -euo pipefail
rpmdb="$(cd "$(dirname "$0")/.." && pwd)/shared/rpm/rpmdb.py"
cd "${1:?usage: drop-package-files.sh <tree>}"
[ -s var/lib/dpkg/status ] || [ -s usr/lib/sysimage/rpm/rpmdb.sqlite ] || [ -s var/lib/rpm/rpmdb.sqlite ] || { echo "drop-package-files: no disk with packages in $1" >&2; exit 1; }
shopt -s nullglob
list="$(mktemp)"; trap 'rm -f "$list"' EXIT
if [ ! -s var/lib/dpkg/status ]; then
    python3 "$rpmdb" --unchanged . > "$list"
else
# md5sum fails when any file differs or is missing, and both are normal here.
{ cat var/lib/dpkg/info/*.md5sums | md5sum -c - 2> /dev/null || true; } | sed -n 's/: OK$//p' > "$list"
fi
[ -s "$list" ] || { echo "drop-package-files: no package file recognised" >&2; exit 1; }
while IFS= read -r file; do
    printf '%s\0' "$file"
    case "$file" in *.py)
        name="${file##*/}"
        for copy in "${file%/*}/__pycache__/${name%.py}".cpython-*.pyc; do printf '%s\0' "$copy"; done ;;
    esac
done < "$list" | xargs -0 rm -f --

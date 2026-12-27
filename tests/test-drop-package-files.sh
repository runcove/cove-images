#!/bin/bash
# test-drop-package-files.sh: only a package's own files and their compiled copies are taken out before the search for secrets.
set -euo pipefail
cd "$(dirname "$0")/.."
T="$(mktemp -d)" && [ -d "$T" ] || exit 1
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/var/lib/dpkg/info" "$T/usr/x/__pycache__"
echo s > "$T/var/lib/dpkg/status"
for file in same changed own; do echo "$file" > "$T/usr/x/$file.py"; : > "$T/usr/x/__pycache__/$file.cpython-314.pyc"; done
echo text > "$T/usr/x/__pycache__/same.txt"
(cd "$T" && md5sum usr/x/same.py && echo "00000000000000000000000000000000  usr/x/changed.py") > "$T/package"
mv "$T/package" "$T/var/lib/dpkg/info/x.md5sums"
.github/drop-package-files.sh "$T"
left="$(cd "$T" && find usr -type f | LC_ALL=C sort | tr '\n' ' ')"
want="usr/x/__pycache__/changed.cpython-314.pyc usr/x/__pycache__/own.cpython-314.pyc usr/x/__pycache__/same.txt usr/x/changed.py usr/x/own.py "
[ "$left" = "$want" ] || { echo "test-drop-package-files: FAIL, left: $left"; exit 1; }
rm "$T/var/lib/dpkg/status"
! .github/drop-package-files.sh "$T" 2> /dev/null || { echo "test-drop-package-files: FAIL, took a folder that is no disk"; exit 1; }
echo "test-drop-package-files: PASS"

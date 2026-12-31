#!/bin/bash
# fetch.sh <image's folder> <cache> <repository>: get the packages of packages.lock, compare each with its sha256,
# check its signature, and make a repository of exactly those. What is in the cache already is compared again.
# The release's packages stay where they are. An update leaves Fedora's servers when a newer one comes; the archive of
# updates and the build system keep it. Which of the four a file comes from makes no difference: its sha256 decides.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)" IMAGE="$1" CACHE="$2" REPO="$3"
# shellcheck source=/dev/null
. "$IMAGE/image.env"
LOCK="$IMAGE/${RPM_LOCK:-packages.lock}" # arm64 has a list of its own
mkdir -p "$CACHE"
# Or the image names its places in REPOS and REPOS_LATER.
REPOS="${REPOS:-} ${REPOS_LATER:-}" RELEASE_REPO="${RELEASE_REPO:-}" UPDATES_REPO="${UPDATES_REPO:-}" UPDATES_ARCHIVE="${UPDATES_ARCHIVE:-}" BUILD_SYSTEM="${BUILD_SYSTEM:-}"
export REPOS CACHE RELEASE_REPO UPDATES_REPO UPDATES_ARCHIVE BUILD_SYSTEM RPM_KEY_FINGERPRINT
one() { # <sha256> <file> <source package>
    local sha="$1" file="$2" key="${RPM_KEY_FINGERPRINT: -8}" build url first arch repo urls=()
    right() { [[ -f "$CACHE/$file" ]] && echo "$sha  $CACHE/$file" | sha256sum -c --quiet - >/dev/null 2>&1; }
    ! right || return 0
    [[ "$3" =~ ^(.+)-([^-]+)-([^-]+)\.src\.rpm$ ]] || { echo "fetch: not a source package's name: $3" >&2; return 1; }
    build="${BASH_REMATCH[1]}/${BASH_REMATCH[2]}/${BASH_REMATCH[3]}"
    first="${file:0:1}" arch="${file%.rpm}" arch="${arch##*.}"
    for repo in $REPOS; do urls+=("$repo/Packages/${first,,}/$file"); done
    [[ -z "$RELEASE_REPO" ]] || urls+=("$RELEASE_REPO/Packages/${first,,}/$file" "$UPDATES_ARCHIVE/Packages/${first,,}/$file"
        "$UPDATES_REPO/Packages/${first,,}/$file" "$BUILD_SYSTEM/$build/data/signed/${key,,}/$arch/$file")
    for url in "${urls[@]}"; do
        curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 --max-time 900 -o "$CACHE/$file.part" "${url//+/%2B}" 2>/dev/null || continue
        mv "$CACHE/$file.part" "$CACHE/$file"
        ! right || return 0
    done
    rm -f "$CACHE/$file" "$CACHE/$file.part"
    echo "fetch: $file is nowhere with the sha256 of packages.lock; run shared/rpm/lock.sh for today's packages" >&2
    return 1
}
export -f one
grep -v '^#' "$LOCK" | xargs -P 8 -L 1 bash -c 'one "$@"' one
rm -rf "$REPO"; mkdir -p "$REPO"
mapfile -t files < <(grep -v '^#' "$LOCK" | awk -v c="$CACHE" '{ print c "/" $2 }')
"$HERE/check-signatures.sh" "$IMAGE" "${files[@]}"
cp -l "${files[@]}" "$REPO/" 2>/dev/null || cp "${files[@]}" "$REPO/"
createrepo_c -q "$REPO"

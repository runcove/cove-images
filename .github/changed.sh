#!/bin/bash
# changed.sh: which images have to be built, as a JSON list of their folders' names. Needs git and jq.
#
#   changed.sh <commit>              those that something changed for since that commit
#   changed.sh --published <owner>   each compared with the commit of its newest image on ghcr.io, asked
#                                    without a login (needs curl). An image that isn't there, or whose
#                                    commit can't be read or isn't in this history, has to be built.
#
# With --large first, the large images, which are built on a published one (BASE in their image.env); without
# it, the others. shared/large/, .github/large/ and build-large.yml count for the first only, and shared/slim/, shared/arm64/,
# mkosi's files and build.yml for the second. A large image whose BASE_DIGEST is empty waits for its base and is left out.
#
# Why not compare with the push before: while one push is published only one more waits, and a newer one takes
# its place. What the dropped push changed would never be built.
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."
die() { echo "changed: ERROR: $*" >&2; exit 1; }

is_image() { git cat-file -e "HEAD:$1/image.env" 2> /dev/null || git cat-file -e "$2:$1/image.env" 2> /dev/null; }

# <image> <commit>: does a file differ that the image is made from, or that says how it is built and checked?
# Every file is one, except those named here, so a new file is one until somebody writes otherwise.
differs() {
    local file top
    local -a other=('shared/large/*' '.github/large/*' .github/workflows/build-large.yml)
    [[ "$large" = 0 ]] || other=('shared/slim/*' 'shared/arm64/*' 'shared/mkosi*' shared/build.sh .github/workflows/build.yml)
    while IFS= read -r -d '' file; do
        for top in "${other[@]}"; do
            # shellcheck disable=SC2053 # a pattern
            [[ "$file" != $top ]] || continue 2
        done
        case "$file" in
            "$1"/*) return 0 ;;
            licences/*/packages.tsv) continue ;; # written from a finished image
            tests/boot-test.sh) return 0 ;;
            tests/*) continue ;;
            shared/night/* | .github/cosign.sh | .github/workflows/publish.yml | .github/workflows/publish-large.yml | .github/workflows/take-back.yml | .github/changed.sh | .gitignore | .yamllint | LICENSE | NOTICE) continue ;;
            licences/*/*) top="${file#licences/}"; top="${top%%/*}" ;;
            */*) top="${file%%/*}" ;;
            *.md) continue ;;
            *) return 0 ;;
        esac
        # The folder of another image, here or in licences/.
        [[ "$top" != "$1" ]] && is_image "$top" "$2" || return 0
    done < "$T/files"
    return 1
}

published() { # <owner> <image>: the commit its newest image was made from, or nothing
    local name="$1/cove-$2" token label next
    ask() { curl -fsS --proto '=https' --retry 3 --max-time 60 "$@"; }
    token="$(ask "https://ghcr.io/token?scope=repository:$name:pull" | jq -er .token)" || return 0
    # Only a date label counts. The job "label" sets it last, so what has one was also signed. The registry gives at most
    # 1000 labels at once, the oldest first, and a header says how to ask for the next ones.
    next="n=1000"; : > "$T/tags"
    while [[ -n "$next" ]]; do
        ask -D "$T/headers" -H "Authorization: Bearer $token" "https://ghcr.io/v2/$name/tags/list?$next" | jq -r '.tags[]?' >> "$T/tags" || return 0
        next="$(tr -d '\r' < "$T/headers" | sed -nE 's/^[Ll]ink: <[^>?]*[?]([^>]*)>; *rel="?next"?.*$/\1/p' | tail -n 1)"
    done
    # One that was taken back doesn't count (shared/night/README.md).
    awk -F'\t' -v image="$2" '!/^#/ && $1 == image { print $2 }' shared/night/taken-back.tsv > "$T/back"
    label="$({ grep -xE '[0-9]{4}-[0-9]{2}-[0-9]{2}(\.[0-9]+)?' "$T/tags" | grep -vxFf "$T/back" || true; } | sort -V | tail -n 1)"
    [[ -n "$label" ]] || return 0
    ask -H "Authorization: Bearer $token" -H 'Accept: application/vnd.oci.image.index.v1+json' \
        "https://ghcr.io/v2/$name/manifests/$label" | jq -r '.annotations["org.opencontainers.image.revision"] // empty' || return 0
}

T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
owner="" commit="" large=0
[[ "${1:-}" != --large ]] || { large=1; shift; }
case "${1:-}" in
    --published) owner="${2,,}"; [[ "$owner" =~ ^[a-z0-9-]+$ ]] || die "usage: changed.sh [--large] --published <owner>" ;;
    ?*) commit="$(git rev-parse --verify --quiet "$1^{commit}")" || die "no commit $1 here" ;;
    *) die "usage: changed.sh [--large] <commit> | --published <owner>" ;;
esac
images=() found=0
for env in */image.env; do
    image="${env%/*}" found=1
    [[ "$(grep -c '^BASE=' "$env" || true)" = "$large" ]] || continue
    if grep -q '^BASE_DIGEST=$' "$env"; then echo "$image: left out, the image it is built on is not published yet" >&2; continue; fi
    if [[ -n "$owner" ]]; then
        commit="$(published "$owner" "$image")"
        if ! [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || ! git merge-base --is-ancestor "$commit" HEAD 2> /dev/null; then
            echo "$image: build, no published image to compare with" >&2; images+=("$image"); continue
        fi
    fi
    # Both names of a moved file.
    git diff --no-renames --name-only -z "$commit" HEAD > "$T/files"
    if differs "$image" "$commit"; then
        echo "$image: build, changed since $commit" >&2; images+=("$image")
    else
        echo "$image: nothing changed since $commit" >&2
    fi
done
[[ "$found" = 1 && -e "$env" ]] || die "no image's folder here"
jq -cn '$ARGS.positional' --args "${images[@]}"

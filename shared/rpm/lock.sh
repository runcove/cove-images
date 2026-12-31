#!/bin/bash
# lock.sh <image> [--arm64]: write <image>/packages.lock, or packages.arm64.lock, anew: the newest version of every
# package the image needs, one "<sha256>  <file>  <its source package>" each. Run it in the builder container
# (.github/builder), then look at the difference.
# This is the only place where versions are chosen. The archive's lists come over HTTPS from the distribution's own server:
# Fedora doesn't sign them. It signs the packages, and that is checked here, and again at each build.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
IMAGE="$(cd "$HERE/../../${1:?usage: lock.sh <image> [--arm64]}" && pwd)"
export COVE_MACHINE=x86_64; [[ "${2:-}" != --arm64 ]] || COVE_MACHINE=aarch64 # for image.env
# shellcheck source=/dev/null
. "$IMAGE/image.env"
T="$(mktemp -d)" && [ -d "$T" ]; trap 'rm -rf "$T"' EXIT
mapfile -t names < <(sed -n '/^Packages=/,$s/^ \+//p' "$IMAGE/mkosi.images/slim/mkosi.conf")
exclude="$(grep -v '^#' "$IMAGE/packages.exclude" | paste -sd,)"
mkdir -p "$T"/{repos,root,cache}
n=0
for url in ${REPOS:-$RELEASE_REPO $UPDATES_REPO}; do
    n=$((n + 1)) repo="repo$n"
    printf '[%s]\nname=%s\nbaseurl=%s\nenabled=1\ngpgcheck=1\ngpgkey=file://%s\n' "$repo" "$repo" "$url" \
        "$IMAGE/mkosi.sandbox/etc/pki/rpm-gpg/$RPM_KEY" > "$T/repos/$repo.repo"
done
dnf5 -y --installroot="$T/root" --use-host-config --releasever="$OS_VERSION" --forcearch="$COVE_MACHINE" \
    --setopt=reposdir="$T/repos" --setopt=cachedir="$T/cache" --setopt=system_cachedir="$T/cache" --setopt=excludepkgs="$exclude" \
    --setopt=plugins=0 --setopt=varsdir="$T" install --downloadonly basesystem "${names[@]}" >&2
mapfile -t files < <(find "$T/cache" -name '*.rpm')
[[ ${#files[@]} -gt 100 ]] || { echo "lock: only ${#files[@]} packages" >&2; exit 1; }
"$HERE/check-signatures.sh" "$IMAGE" "${files[@]}"
{
    echo "# Written by shared/rpm/lock.sh. The newest packages of $(date -u +%Y%m%dT%H%M%SZ)"
    for f in "${files[@]}"; do
        echo "$(sha256sum < "$f" | cut -d' ' -f1)  ${f##*/}  $(rpm -qp --nosignature --qf '%{SOURCERPM}' "$f")"
    done | LC_ALL=C sort -k2
} > "$IMAGE/${RPM_LOCK:-packages.lock}"
echo "lock: ${#files[@]} packages" >&2

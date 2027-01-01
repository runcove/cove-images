#!/bin/bash
# lock-rpm.sh <image> <cache> [--arm64]: for a large image with RPM packages, write <image>/packages.lock, or packages.arm64.lock, anew: the newest version of
# every package its stages add to the slim image, and of those of the slim image that have to be renewed for them. One
# "<sha256>  <file>  <its source package>" each, as ../rpm/lock.sh writes it. Run it in the builder container
# (.github/builder), then write the moment it prints as SNAPSHOT, or ARM64_SNAPSHOT, into image.env and look at the difference.
# The slim image's own packages.lock says what is there already, so the checkout must have the one that BASE_DIGEST was made with.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
IMAGE="$(cd "$HERE/../../${1:?usage: lock-rpm.sh <image> <cache>}" && pwd)" CACHE="${2:?usage: lock-rpm.sh <image> <cache> [--arm64]}"
export COVE_MACHINE=x86_64; [[ "${3:-}" != --arm64 ]] || COVE_MACHINE=aarch64 # for image.env, and for fetch.sh below
# shellcheck source=/dev/null
. "$IMAGE/image.env"
T="$(mktemp -d)" && [ -d "$T" ]; trap 'rm -rf "$T"' EXIT
mkdir -p "$T"/{repos,root,cache} "$CACHE"
"$HERE/../rpm/fetch.sh" "$IMAGE/../$BASE" "$CACHE" "$T/base"
# Only rpm's list of what is installed, no files. Without rpm's plugins: one wants a network of its own for the scripts that make
# users, which a container without more rights can't have.
printf '%s\n' "$T"/base/*.rpm > "$T/files"
rpm --root "$T/root" --initdb
rpm --root "$T/root" --ignorearch -i --justdb --nodeps --noscripts --notriggers --nosignature --noplugins --ignoresize "$T/files"
for repo in RELEASE_REPO UPDATES_REPO; do
    printf '[%s]\nname=%s\nbaseurl=%s\nenabled=1\ngpgcheck=1\ngpgkey=file://%s\n' "$repo" "$repo" "${!repo}" \
        "$IMAGE/mkosi.sandbox/etc/pki/rpm-gpg/$RPM_KEY" > "$T/repos/$repo.repo"
done
read -r -d '' -a names <<< "$RUNTIME_PACKAGES $DESKTOP_PACKAGES" || true
now="$(date -u +%Y%m%dT%H%M%SZ)"
dnf5 -y --installroot="$T/root" --use-host-config --releasever="$OS_VERSION" --forcearch="$COVE_MACHINE" \
    --setopt=reposdir="$T/repos" --setopt=cachedir="$T/cache" --setopt=system_cachedir="$T/cache" --setopt=install_weak_deps=False \
    --setopt=plugins=0 --setopt=varsdir="$T" install --downloadonly "${names[@]}" >&2
mapfile -t files < <(find "$T/cache" -name '*.rpm')
[[ ${#files[@]} -gt 50 ]] || { echo "lock-rpm: only ${#files[@]} packages" >&2; exit 1; }
"$HERE/../rpm/check-signatures.sh" "$IMAGE" "${files[@]}"
{
    echo "# Written by shared/large/lock-rpm.sh. The newest packages of $now"
    for f in "${files[@]}"; do
        echo "$(sha256sum < "$f" | cut -d' ' -f1)  ${f##*/}  $(rpm -qp --nosignature --qf '%{SOURCERPM}' "$f")"
    done | LC_ALL=C sort -k2
} > "$IMAGE/${RPM_LOCK:-packages.lock}"
cp -n "${files[@]}" "$CACHE/"
echo "lock-rpm: ${#files[@]} packages; ${3:+ARM64_}SNAPSHOT=$now" >&2

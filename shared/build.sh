#!/bin/bash
# build.sh: build the image and write its folder: golden.raw (the disk), vmlinuz, initrd.img,
# boot_cmdline, sources.json (what it was made from) and an OCI layout, unsigned. Runs on Linux
# x86_64, and on arm64 for an image whose image.env says ARM64=yes, always for the type it runs on.
# It runs as an ordinary user, who needs a range in /etc/subuid and /etc/subgid.
#
#   build.sh <image> --agent <cove-agent> --agent-version <x.y.z> --agent-notices <folder>
#            --cove-version <x.y.z> --state <folder> [--versions <file>] [--fresh] [--no-layout] [-- <mkosi arguments>]
#
# <image>: the name of its folder beside this one, such as ubuntu-2604-slim.
# --agent: cove's guest agent, only from a published release of cove. --agent-notices: the
# NOTICE, LICENSE and THIRD-PARTY-NOTICES of that release.
# --versions: the file of a night's versions (night/bundle.py), which must be in this checkout already. The image names it,
# and its date and label come from it instead of from the commit.
# <state> holds mkosi's caches and the output, so a second run is quick. --fresh builds the
# package layer again, and so does a change to it. There is no option for an SSH key: cove keeps
# the keys an image came with, so an image has none.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
MKOSI_VERSION=27.1
die() { echo "build: ERROR: $*" >&2; exit 1; }
log() { echo "build: $(date +%H:%M:%S) $*"; }

NAME="${1:-}"; [[ $# -eq 0 ]] || shift
[[ "$NAME" =~ ^[a-z0-9-]+$ && -s "$HERE/../$NAME/image.env" ]] || die "the first argument must be the name of an image's folder"
IMAGE="$(cd "$HERE/../$NAME" && pwd)"
AGENT="" AGENT_VERSION="" NOTICES="" COVE_VERSION="" STATE="" VERSIONS="" FRESH=0 LAYOUT=1 EXTRA=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --agent) AGENT="${2:?}"; shift 2 ;;
        --agent-version) AGENT_VERSION="${2:?}"; shift 2 ;;
        --agent-notices) NOTICES="${2:?}"; shift 2 ;;
        --cove-version) COVE_VERSION="${2:?}"; shift 2 ;;
        --state) STATE="${2:?}"; shift 2 ;;
        --versions) VERSIONS="${2:?}"; shift 2 ;;
        --fresh) FRESH=1; shift ;;
        --no-layout) LAYOUT=0; shift ;;
        --) shift; EXTRA=("$@"); break ;;
        *) die "unknown argument: $1" ;;
    esac
done
[[ -f "$AGENT" ]] || die "--agent must be the cove-agent program"
[[ "$AGENT_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "--agent-version is required, as x.y.z"
[[ "$COVE_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "--cove-version is required, as x.y.z"
for f in NOTICE LICENSE THIRD-PARTY-NOTICES; do [[ -s "$NOTICES/$f" ]] || die "--agent-notices has no $f"; done
[[ -n "$STATE" ]] || die "--state is required"
# shellcheck source=/dev/null
. "$HERE/tools/machine.sh" "$(uname -m)"
[[ "$(mkosi --version)" == "mkosi $MKOSI_VERSION" ]] || die "mkosi $MKOSI_VERSION is needed on PATH"
# mkosi copies these files with their modes into the image.
[[ -z "$(find "$HERE" "$IMAGE" -type f -perm /022 -print -quit)" ]] || die "files here are writable by others; run: chmod -R go-w $HERE $IMAGE"
python3 "$HERE/tools/update-pins.py" --check
python3 "$HERE/../licences/libraries.py" "${LIBRARIES[@]}" --check

# As an ordinary user mkosi maps one id only, and quietly drops every other owner and group a
# package sets. A namespace with the user's whole range keeps them; still no right on the host.
in_ns=()
[[ "$EUID" -eq 0 ]] || in_ns=(unshare --map-root-user --map-auto --)
umask 022
mkdir -p "$STATE"/{cache,pkgcache,out,ws,in}
STATE="$(cd "$STATE" && pwd)"
OUT="$STATE/out" IMG=cove-slim
# shellcheck source=/dev/null
. "$IMAGE/image.env"
[[ "$IMAGE_NAME" == "$NAME" ]] || die "image.env in $NAME names the image '$IMAGE_NAME'"
FAMILY="${FAMILY:-debian}"
[[ "$ARCH" == amd64 || "${ARM64:-}" == yes ]] || die "$NAME has no $ARCH build"
if [[ "$FAMILY" == redhat ]]; then # the moment its list of packages was made
    snapshot="$(sed -nE '1s/^#.* ([0-9]{8}T[0-9]{6}Z)$/\1/p' "$IMAGE/$RPM_LOCK")"
    [[ -n "$snapshot" ]] || die "$RPM_LOCK in $NAME does not begin with its date"
else snapshot="$(sed -n 's/^Snapshot=//p' "$IMAGE/mkosi.conf")"; fi
# Sources of the image's own for the build (mkosi.sandbox) must be of the same moment.
if [[ -d "$IMAGE/mkosi.sandbox" ]] && other="$(grep -rh '^URIs:' "$IMAGE/mkosi.sandbox" | grep -v "/$snapshot\$")"; then
    die "mkosi.sandbox in $NAME has a source that is not the archive of $snapshot: $other"
fi

# The image's date comes from the night's versions or else the commit, unless given.
versions="" epoch="" night=""
if [[ -n "$VERSIONS" ]]; then
    said="$(python3 "$HERE/night/bundle.py" check "$VERSIONS")" || die "this checkout is not the commit with $VERSIONS"
    read -r versions epoch night <<< "$said"
fi
g=(git -c safe.directory="*" -C "$HERE")
created="${SOURCE_DATE_EPOCH:-${epoch:-$("${g[@]}" log -1 --format=%ct)}}"
day="$(date -u -d "@$created" +%Y-%m-%d)"
# What the build makes has nothing of that date: for mkosi it is the moment the packages are from, and tools/file-times.py gives its files their time.
SOURCE_DATE_EPOCH="$(date -u -d "${snapshot:0:8} ${snapshot:9:2}:${snapshot:11:2}:${snapshot:13:2}" +%s)"; export SOURCE_DATE_EPOCH
commit="$("${g[@]}" rev-parse HEAD)"
# The label: the day, and from the second commit of main on that day also a number: 2027-01-31.2
number="$("${g[@]}" log --first-parent --format=%ct | awk -v d="$((created / 86400))" 'int($1 / 86400) == d { n++ } END { print n + 0 }')"
label="$day"; [[ "$number" -le 1 ]] || label+=".$number"
if [[ -n "$VERSIONS" ]]; then label="$night"
elif [[ -n "$("${g[@]}" status --porcelain -- "$HERE" "$IMAGE")" ]]; then commit+="+changes"; fi
pins="$(python3 "$HERE/night/bundle.py" pins "$([[ "$ARCH" == amd64 ]] && echo slim || echo "$ARCH")")"

# mkosi's cache knows the package list and the prepare script; this knows the rest of the layer.
layer=(shared/{slim,mkosi.sandbox} "$NAME/mkosi.images")
# mkosi.extra's rules for apt hold in the build too where mkosi.conf says so (SandboxTrees).
for d in mkosi.sandbox mkosi.extra/etc/apt/preferences.d; do [[ ! -d "$IMAGE/$d" ]] || layer+=("$NAME/$d"); done
[[ "$FAMILY" == debian ]] || layer+=(shared/rpm "$NAME/$RPM_LOCK")
layer+=("${LAYER[@]}")
inputs="$(cd "$HERE/.." && { echo "$snapshot"; find "${layer[@]}" -type f -print0 | sort -z | xargs -0 sha256sum; } | sha256sum)"
force=(-f)
if [[ "$FRESH" -eq 1 || "$(cat "$STATE/inputs" 2>/dev/null)" != "$inputs" ]]; then
    log "building the package layer afresh"
    rm -f "$STATE/inputs"; force=(-f -f)
fi

if [[ "$FAMILY" == redhat ]]; then
    "$HERE/rpm/fetch.sh" "$IMAGE" "$STATE/pkgcache/rpms" "$STATE/repo" || die "the packages of $RPM_LOCK are not complete"
    EXTRA+=(--local-mirror="file://$STATE/repo")
    # mkosi doesn't use a local mirror for Rocky by itself, so it gets the list of repositories ready made.
    if grep -qx 'Distribution=rocky' "$IMAGE/mkosi.conf"; then
        printf '[lock]\nname=lock\nbaseurl=file://%s\nenabled=1\ngpgcheck=1\ngpgkey=file:///etc/pki/rpm-gpg/%s\n' "$STATE/repo" "$RPM_KEY" > "$STATE/mkosi.repo"
        EXTRA+=(--sandbox-tree="$STATE/mkosi.repo:/etc/yum.repos.d/mkosi.repo")
    fi
fi
rm -rf "$STATE/in"; mkdir -p "$STATE/in/notices"
install -m 0755 "$AGENT" "$STATE/in/cove-agent"
install -m 0644 "$NOTICES"/{NOTICE,LICENSE,THIRD-PARTY-NOTICES} "$STATE/in/notices/"
"${in_ns[@]}" mkosi -C "$IMAGE" --output-directory="$OUT" \
    --cache-directory="$STATE/cache" --package-cache-directory="$STATE/pkgcache" \
    --workspace-directory="$STATE/ws" --build-sources="$STATE/in/notices:notices" \
    --environment="COVE_VERSION=$COVE_VERSION" --environment="COVE_BUILD_DATE=$day" --environment="COVE_SNAPSHOT=$snapshot" \
    --extra-tree="$STATE/in/cove-agent:/usr/local/bin/cove-agent" "${MKOSI[@]}" "${EXTRA[@]}" "${force[@]}" build
echo "$inputs" > "$STATE/inputs"

python3 -I "$HERE/tools/file-times.py" disk "$OUT/$IMG.raw" "$snapshot"

# The disk as it will ship, whatever put it together: no key, no password, no other login.
[[ "$FAMILY" == redhat ]] && lists="$IMAGE/$RPM_LOCK" || lists="$(echo "$STATE"/cache/*.metadata.cache/lib/apt/lists)"
rm -rf "$STATE/expect"; "$HERE/tools/expect.sh" "$STATE/expect" "$COVE_VERSION" "$FAMILY" "$IMAGE"
python3 "$HERE/tools/image-check.py" --recipe "$IMAGE" --expect "$STATE/expect" --lists "$lists" --snapshot "$snapshot" \
    --snapshot-host "${SNAPSHOT_HOST:-}" --kernel-package "$KERNEL_PACKAGE" \
    --notices "$STATE/in/notices" --libraries "$LIBRARIES_FILE" "$OUT/$IMG.raw" || die "the image was refused"

G="$STATE/image"
rm -rf "$G"; mkdir -p "$G"
# Moved, not copied: mkosi switches copy-on-write off for it, so on btrfs a copy is a full one.
mv "$OUT/$IMG.raw" "$G/golden.raw"
if [[ "$ARCH" == arm64 ]]; then
    # On a Mac the plain kernel is started, and Ubuntu's is packed into a program for a boot loader.
    python3 "$HERE/tools/kernel-image.py" "$OUT/$IMG.vmlinuz" "$G/vmlinuz"
else install -m 0644 "$OUT/$IMG.vmlinuz" "$G/vmlinuz"; fi
install -m 0644 "$OUT/$IMG.initrd" "$G/initrd.img"
install -m 0644 "$CMDLINE" "$G/boot_cmdline"
python3 "$HERE/tools/build-record.py" --arch "$ARCH" --recipe "$IMAGE" --image "$G" --lists "$lists" --agent "$AGENT" --agent-version "$AGENT_VERSION" \
    --recipe-commit "$commit" --versions-sha256 "$versions" --pins-sha256 "$pins" --mkosi "$MKOSI_VERSION" \
    --snapshot-host "${SNAPSHOT_HOST:-}" --snapshot "$snapshot" --kernel-form "$KERNEL_FORM" > "$G/sources.json" || die "no build record, so no image"
log "image: $G"; ls -ls "$G"
[[ "$LAYOUT" -eq 1 ]] || exit 0
rm -rf "$STATE/layout"
python3 "$HERE/tools/pack.py" --image "$G" --out "$STATE/layout" --arch "$ARCH" --name "$IMAGE_NAME" --version "$label" --os-version "$OS_VERSION" \
    --description "$IMAGE_DESCRIPTION" --licences "$IMAGE_LICENCES" --source "$IMAGE_SOURCE" \
    --created "$created" > "$STATE/digest"
log "layout, unsigned: $STATE/layout $(cat "$STATE/digest")"

#!/bin/bash
# seal-folder.sh: layer.sh's last step on its own, for a build that puts its own steps on an image in a container
# and may not mount anything there. Run it as root of a container that may make device files (CAP_MKNOD), or, where
# that is not allowed either (a rootless build), with --no-devices: an empty file stands in for /dev/null then.
#
#   seal-folder.sh --image <image folder> --base <dir> --base-tree <folder> --tree <folder> --out <dir> [--no-devices]
#                  [--allow <list.tsv>]... [--trace <word>]...
#
# <base> is what fetch-base.sh wrote, <base-tree> its disk as unpack-disk.sh unpacked it, and <tree> the same with
# the build's own steps on top. THE TREE IS CHANGED: cleaned and sealed as layer.sh does it. <out> gets the disk, the
# base's kernel, initrd and boot line. It is refused if the kernel or its modules differ from the base's.
#
# image.env in <image folder> must say SNAPSHOT, a moment such as 20261226T100000Z: ours do, and with one of these folders there is
# nothing to add. An image.env of your own gives the moment your packages are from, or that of the image you build on; never one
# after your build began. What is younger than it was made by the build, so it gets a time from its content, and not that of the
# day (../tools/file-times.py): two builds of the same give the same files. Your own files get such a time too, all between
# January and July 2026. So don't let a program of yours go by a file's time to say how old it is.
#
# Last, disk-check.py searches the finished disk as it does ours: for keys and tokens, folders that everybody may write to,
# programs with more rights than who starts them, changed files of packages and so on. What it refuses gives no <out>.
# Something of your own that it has to let pass stands in a list of yours (--allow), a line each with the reason, in the form
# of ../disk-check.tsv; "images" there is the name of <image folder>. --trace: a word that must not be on the disk, such as the
# build machine's name. It needs python3 (3.11 or newer) and debugfs.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
die() { echo "seal-folder: ERROR: $*" >&2; exit 1; }
IMAGE="" BASE="" BASE_TREE="" TREE="" OUT="" MODE=plain CHECK=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --no-devices) MODE=plain-no-devices; shift; continue ;;
        --image) IMAGE="$(realpath -e "${2:?}")" ;;
        --base) BASE="$(realpath -e "${2:?}")" ;;
        --base-tree) BASE_TREE="$(realpath -e "${2:?}")" ;;
        --tree) TREE="$(realpath -e "${2:?}")" ;;
        --allow) CHECK+=(--list "$(realpath -e "${2:?}")") ;;
        --trace) CHECK+=(--trace "${2:?}") ;;
        --out) OUT="$(realpath -m "${2:?}")" ;;
        *) die "unknown option $1" ;;
    esac
    shift 2
done
[[ -n "$IMAGE" && -n "$BASE" && -n "$BASE_TREE" && -n "$TREE" && -n "$OUT" ]] || die "--image, --base, --base-tree, --tree and --out are needed"
[[ "$TREE" != / && "$TREE" != "$BASE_TREE" ]] || die "--tree must be a folder of its own"
[[ -s "$TREE/etc/os-release" ]] || die "$TREE is not a system's tree"
[[ ! -e "$OUT" ]] || die "$OUT exists"
# shellcheck source=/dev/null
[[ "$(set +u; . "$IMAGE/image.env"; echo "${SNAPSHOT:-}")" =~ ^[0-9]{8}T[0-9]{6}Z$ ]] || die "image.env in $IMAGE has no SNAPSHOT, such as 20261226T100000Z"
# shellcheck source=/dev/null
[[ "$(. "$IMAGE/image.env"; echo "${FAMILY:-debian}")" == debian ]] || die "only for Debian and Ubuntu: SELinux's labels were not tried here"
kernel_of() { (cd "$1"; { find boot -name "vmlinu*" -type f; find usr/lib/modules -type f ! -name "modules.*"; } | LC_ALL=C sort | xargs -d '\n' sha256sum); }
run="$(mktemp -d "$(dirname "$OUT")/seal.XXXXXX")"; trap 'rm -r "$run"' EXIT
mkdir "$run/disk"
diff <(kernel_of "$BASE_TREE") <(kernel_of "$TREE") >&2 || die "the kernel or its modules differ from the base's; they have to stay"
bash "$HERE/seal.sh" "$TREE" "$MODE" "$run" "$BASE/golden.raw" "$BASE_TREE" "$HERE/.." "$IMAGE"
for f in vmlinuz initrd.img boot_cmdline; do cp "$BASE/$f" "$run/disk/$f"; done
python3 "$HERE/../tools/disk-check.py" --image "${IMAGE##*/}" --initrd "$run/disk/initrd.img" --list "$HERE/../disk-check.tsv" --list "$HERE/disk-check.tsv" \
    "${CHECK[@]}" "$run/disk/golden.raw" || die "the finished disk was refused, or could not be searched: see above"
mv "$run/disk" "$OUT"
ls -ls "$OUT"

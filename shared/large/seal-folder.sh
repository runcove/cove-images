#!/bin/bash
# seal-folder.sh: layer.sh's last step on its own, for a build that puts its own steps on an image in a container
# and may not mount anything there. Run it as root of a container that may make device files (CAP_MKNOD), or, where
# that is not allowed either (a rootless build), with --no-devices: an empty file stands in for /dev/null then.
#
#   seal-folder.sh --image <image folder> --base <dir> --base-tree <folder> --tree <folder> --out <dir> [--no-devices]
#
# <base> is what fetch-base.sh wrote, <base-tree> its disk as unpack-disk.sh unpacked it, and <tree> the same with
# the build's own steps on top. THE TREE IS CHANGED: cleaned and sealed as layer.sh does it. <out> gets the disk, the
# base's kernel, initrd and boot line. It is refused if the kernel or its modules differ from the base's.
# Not checked here, unlike in layer.sh: whether a secret is left in the tree.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
die() { echo "seal-folder: ERROR: $*" >&2; exit 1; }
IMAGE="" BASE="" BASE_TREE="" TREE="" OUT="" MODE=plain
while [[ $# -gt 0 ]]; do
    case "$1" in
        --no-devices) MODE=plain-no-devices; shift; continue ;;
        --image) IMAGE="$(realpath -e "${2:?}")" ;;
        --base) BASE="$(realpath -e "${2:?}")" ;;
        --base-tree) BASE_TREE="$(realpath -e "${2:?}")" ;;
        --tree) TREE="$(realpath -e "${2:?}")" ;;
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
[[ "$(. "$IMAGE/image.env"; echo "${FAMILY:-debian}")" == debian ]] || die "only for Debian and Ubuntu: SELinux's labels were not tried here"
kernel_of() { (cd "$1"; { find boot -name "vmlinu*" -type f; find usr/lib/modules -type f ! -name "modules.*"; } | LC_ALL=C sort | xargs -d '\n' sha256sum); }
run="$(mktemp -d "$(dirname "$OUT")/seal.XXXXXX")"; trap 'rm -r "$run"' EXIT
mkdir "$run/disk"
diff <(kernel_of "$BASE_TREE") <(kernel_of "$TREE") >&2 || die "the kernel or its modules differ from the base's; they have to stay"
bash "$HERE/seal.sh" "$TREE" "$MODE" "$run" "$BASE/golden.raw" "$BASE_TREE" "$HERE/.." "$IMAGE"
for f in vmlinuz initrd.img boot_cmdline; do cp "$BASE/$f" "$run/disk/$f"; done
mv "$run/disk" "$OUT"
ls -ls "$OUT"

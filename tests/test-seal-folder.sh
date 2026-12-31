#!/bin/bash
# test-seal-folder.sh [<image folder> <base> <base tree> <work>]: shared/large/seal-folder.sh, and labels.py --none, which
# takes a build machine's SELinux labels off a disk. Without arguments: what needs no image, only debugfs and mke2fs.
# With them, in `podman unshare` or as root of a container: seal a tree for real. <base> is what fetch-base.sh wrote,
# <base tree> its disk as unpack-disk.sh unpacked it (only read), and <work> a folder with room for two copies of it.
set -euo pipefail
LARGE="$(cd "$(dirname "$0")/../shared/large" && pwd)" ROOT="$(cd "$(dirname "$0")/.." && pwd)" n=0
T="$(mktemp -d ${4:+-p "$4"})"; trap 'rm -rf "${T:?}"' EXIT
ok() { n=$((n + 1)); echo "ok $n: $*"; }
fail() { echo "FAIL: $*"; [[ ! -e "$T/log" ]] || tail -15 "$T/log"; exit 1; }

# A small disk with one partition: a file with a label and a capability, one with a label, and one without
disk() { # <file> <MiB>
    truncate -s "$(($2 + 2))M" "$1"; echo "start=2048, size=$(($2 * 2048)), type=83" | sfdisk -q --label dos "$1"
    mkdir -p "$T/files/d"; echo a > "$T/files/d/both"; echo b > "$T/files/label"; echo c > "$T/files/plain"
    mke2fs -q -t ext4 -F -b 4096 -E offset=1048576,no_copy_xattrs -d "$T/files" "$1" "$(($2 * 256))"
}
fs="$T/small.raw?offset=1048576" cap=0100000200040000000000000000000000000000
in_fs() { debugfs -R "$1" "$fs" 2> /dev/null; }
disk "$T/small.raw" 8
python3 -c 'import sys; open(sys.argv[1], "wb").write(bytes.fromhex(sys.argv[2]))' "$T/cap" "$cap"
for f in /d/both /label /d; do debugfs -w -R "ea_set $f security.selinux unconfined_u:object_r:container_file_t:s0:c1,c2" "$fs" 2> /dev/null; done
debugfs -w -R "ea_set -f $T/cap /d/both security.capability" "$fs" 2> /dev/null
in_fs "ea_list /d/both" | grep -q selinux || fail "the test's disk has no label"
python3 -I "$LARGE/labels.py" --none "$T/small.raw" > "$T/log" 2>&1 || fail "taking the labels away"
grep -q "taken from 3 of" "$T/log" || fail "it counts other files"
for f in / /d /d/both /label /plain; do ! in_fs "ea_list $f" | grep -q selinux || fail "$f has a label still"; done
in_fs "ea_list /d/both" | tr -d ' ' | grep -q "security.capability(20)=$cap" || fail "the capability is gone too"
e2fsck -fn "$fs" > "$T/log" 2>&1 || fail "the file system has errors"
sum="$(sha256sum < "$T/small.raw")"; python3 -I "$LARGE/labels.py" --none "$T/small.raw" > "$T/log"
[[ "$sum" = "$(sha256sum < "$T/small.raw")" ]] || fail "a disk without labels was changed"
ok "a build machine's labels go, capabilities stay, and a disk without labels is not touched"

refused() { # <words> <option...>
    local want="$1"; shift
    if bash "$LARGE/seal-folder.sh" "$@" > "$T/log" 2>&1; then fail "taken, and should not be: $*"; fi
    grep -q -- "$want" "$T/log" || fail "it does not say: $want"
    [[ ! -e "$T/out" ]] || fail "it wrote something"
}
mkdir -p "$T"/{b,bt/boot,t/etc,t/boot}; echo x > "$T/t/etc/os-release"; echo 1 > "$T/bt/boot/vmlinuz-1"; echo 2 > "$T/t/boot/vmlinuz-1"
mkdir -p "$T"/{bt,t}/usr/lib/modules
all=(--base "$T/b" --base-tree "$T/bt" --tree "$T/t" --out "$T/out")
refused "are needed" --image "$ROOT/ubuntu-2604-loaded" --no-devices
refused "unknown option --force" --image "$ROOT/ubuntu-2604-loaded" "${all[@]}" --force
refused "a folder of its own" --image "$ROOT/ubuntu-2604-loaded" "${all[@]}" --tree "$T/bt"
refused "a folder of its own" --image "$ROOT/ubuntu-2604-loaded" "${all[@]}" --tree /
refused "not a system's tree" --image "$ROOT/ubuntu-2604-loaded" "${all[@]}" --tree "$T/b"
refused "only for Debian and Ubuntu" --image "$ROOT/fedora-44-loaded" "${all[@]}"
refused "the kernel or its modules differ" --image "$ROOT/ubuntu-2604-loaded" "${all[@]}"
[[ "$(find "$T" -maxdepth 1 -name 'seal.*')" = "" && "$(cat "$T/t/boot/vmlinuz-1")" = 2 ]] || fail "a refusal left something"
ok "refused: missing and unknown options, a wrong tree, SELinux's systems, another kernel"
[[ $# -gt 0 ]] || { echo "PASS: $n checks"; exit 0; }

image="$(realpath "$1")" base="$(realpath "$2")" tree="$(realpath "$3")"
all=(--image "$image" --base "$base" --base-tree "$tree" --tree "$T/tree" --out "$T/out")
cp -a --reflink=auto "$tree" "$T/tree"
echo "a step of the build" > "$T/tree/etc/own-step"; echo x > "$T/tree/etc/ssh/ssh_host_test_key"; echo x > "$T/tree/tmp/left"
if ! mknod "$T/try" c 1 3 2> /dev/null; then
    refused "may not make device files" "${all[@]}"
    [[ -z "$(find "$T/tree/dev" "$T/tree/run" -mindepth 1 -maxdepth 1 \( -name null -o -name '*random' -o -name sshd -o -name layer-seal \))" ]] \
        || fail "the refusal left something in the tree"
    ok "without device files it is refused, unless --no-devices says so"; all+=(--no-devices)
fi
bash "$LARGE/seal-folder.sh" "${all[@]}" > "$T/log" 2>&1 || fail "sealing"
grep '^seal: \|^labels: ' "$T/log"
fs="$T/out/golden.raw?offset=$(sfdisk -J "$T/out/golden.raw" | python3 -c 'import json, sys; print(json.load(sys.stdin)["partitiontable"]["partitions"][0]["start"] * 512)')"
[[ "$(in_fs "cat /etc/own-step")" = "a step of the build" ]] || fail "the build's own step is not on the disk"
for f in /etc/ssh/ssh_host_test_key /tmp/left /dev/null /dev/zero /dev/urandom /run/sshd /run/layer-seal; do
    ! in_fs "stat $f" | grep -q '^Inode:' || [[ -e "$tree$f" ]] || fail "$f is on the disk"
done
for f in vmlinuz initrd.img boot_cmdline; do cmp "$base/$f" "$T/out/$f" || fail "$f is not the base's"; done
for f in / /etc/passwd /usr/bin/bash; do ! in_fs "ea_list $f" | grep -q selinux || fail "$f has the build machine's label"; done
caps() { find "$1" -xdev -type f -perm /111 -exec getcap {} + 2> /dev/null | sed "s|^$1||" | sort; }
while read -r f _; do in_fs "ea_list $f" | grep -q security.capability || fail "$f lost its capability"; done < <(caps "$tree")
python3 -I "$ROOT/shared/large/labels.py" --none "$T/out/golden.raw" | grep -q "taken from 0 of" || fail "labels are left"
ok "a tree sealed without mounts: the build's step is there, nothing of the seal's own, no label, the base's kernel"
echo "PASS: $n checks"

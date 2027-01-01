#!/bin/bash
# test-seal-folder.sh [<image folder> <base> <base tree> <work>]: shared/large/seal-folder.sh, and labels.py --none, which
# takes a build machine's SELinux labels off a disk. Without arguments: what needs no image, only debugfs and mke2fs.
# With them, in `podman unshare` or as root of a container: seal a tree for real. <base> is what fetch-base.sh wrote,
# <base tree> its disk as unpack-disk.sh unpacked it (only read), and <work> a folder with room for two copies of it.
set -euo pipefail
LARGE="$(cd "$(dirname "$0")/../shared/large" && pwd)" ROOT="$(cd "$(dirname "$0")/.." && pwd)" n=0
T="$(mktemp -d ${4:+-p "$4"})"; trap 'rm -rf "${T:?}"' EXIT
ok() { n=$((n + 1)); echo "ok $n: $*"; }
fail() { echo "FAIL: $*"; [[ ! -e "$T/log" ]] || grep -v 'WARNING: nothing in' "$T/log" | tail -15; exit 1; }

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
mkdir "$T/own"; sed '/^SNAPSHOT=/d' "$ROOT/ubuntu-2604-loaded/image.env" > "$T/own/image.env"
refused "has no SNAPSHOT" --image "$T/own" "${all[@]}"
echo SNAPSHOT=yesterday >> "$T/own/image.env"; refused "has no SNAPSHOT" --image "$T/own" "${all[@]}"
refused "the kernel or its modules differ" --image "$ROOT/ubuntu-2604-loaded" "${all[@]}"
[[ "$(find "$T" -maxdepth 1 -name 'seal.*')" = "" && "$(cat "$T/t/boot/vmlinuz-1")" = 2 ]] || fail "a refusal left something"
ok "refused: missing and unknown options, a wrong tree, SELinux's systems, another kernel"

# What the stages' checks left: seal.sh's own lines, on a small tree
R="$T/left" esm=var/lib/ubuntu-advantage/apt-esm
mkdir -p "$R"/root/{.config/{go/telemetry/local,uv},.codex/tmp/a,.local/state/goose/logs/cli} "$R/$esm"/{etc/apt,var/{lib/{dpkg,apt/lists/partial},cache/apt/archives/partial}}
touch "$R"/root/{.config/{go/telemetry/local/x,uv/uv.toml},.codex/tmp/a/.lock,.codex/own,.local/state/goose/logs/cli/1.log} "$R/$esm"/{etc/apt/sources.list,var/{lib/{dpkg/status,apt/lists/{lock,x_InRelease}},cache/apt/pkgcache.bin}}
sed -n "/^# What the stages' own checks left/,/^# Leftovers: end/p" "$LARGE/seal.sh" > "$T/lines"; [[ -s "$T/lines" ]] || fail "seal.sh has no such lines"
R="$R" bash -euo pipefail "$T/lines"; mkdir "$T/empty"; R="$T/empty" bash -euo pipefail "$T/lines" || fail "a tree without them"
want=".codex/own .config/uv/uv.toml"; [[ "$(cd "$R/root" && find . -type f | sed 's|^./||' | sort | xargs)" = "$want" ]] || fail "other files in /root than $want"
[[ ! -e "$R/root/.config/go" && ! -e "$R/root/.local/state/goose" ]] || fail "an empty folder is left"
[[ "$(cd "$R/$esm" && find . -type f | sort | xargs)" = "./etc/apt/sources.list ./var/lib/dpkg/status" && -d "$R/$esm/var/lib/apt/lists/partial" && -d "$R/$esm/var/cache/apt/archives/partial" ]] \
    || fail "Ubuntu Pro's folder"
ok "the leftovers of the build's checks and Ubuntu Pro's lists go, and nothing beside them"

# AppArmor's profiles: seal.sh's own lines, with a stand-in for the image's parser, which compiles as the real one names things
sed -n "/^# AppArmor's profiles, compiled ahead again/,/^# Profiles: end/p" "$LARGE/seal.sh" > "$T/lines"; [[ -s "$T/lines" ]] || fail "seal.sh doesn't compile AppArmor's profiles"
[[ "$(grep -n '^# Profiles: end' "$LARGE/seal.sh" | cut -d: -f1)" -lt "$(grep -n '^"${file_times\[@\]}" tree' "$LARGE/seal.sh" | cut -d: -f1)" ]] || fail "compiled after the files got their times"
profiles() { # <family>: with a fresh tree, whose stage brought "own" and a newer "a" with an old time
    rm -rf "$T/aa"; mkdir -p "$T"/aa/{base,tree}/{etc/apparmor.d,var/cache/apparmor/k1.0} "$T/aa/tree/run/layer-seal"
    for t in base tree; do echo a1 > "$T/aa/$t/etc/apparmor.d/a"; echo "compiled a1" > "$T/aa/$t/var/cache/apparmor/k1.0/a"; echo k1 > "$T/aa/$t/var/cache/apparmor/k1.0/.features"; done
    echo a2 > "$T/aa/tree/etc/apparmor.d/a"; touch -d 2020-01-01 "$T/aa/tree/etc/apparmor.d/a"; echo own > "$T/aa/tree/etc/apparmor.d/own"
    echo "compiled gone" > "$T/aa/tree/var/cache/apparmor/k1.0/gone"; [[ -z "${2:-}" ]] || eval "$2"
    cat > "$T/run-lines" <<'RUN'
shopt -s nullglob; made=()
refuse() { echo "seal: refused: $*" >&2; exit 1; }
named() { case "${1##*/}" in README | *.dpkg-* | *.orig | *"~") ;; *) grep -v '^#' "$1" || true ;; esac; } # what the parser finds in a file of a folder
in_tree() {
    local features="" f k
    if [[ "$*" == "apparmor_parser --skip-kernel-load --names /run/layer-seal/ask" ]]; then
        for f in "$R"/run/layer-seal/ask/*; do [[ "$(cat "$f")" != broken ]] || return 1; named "$f"; done; return
    fi
    [[ "$*" == "apparmor_parser --skip-kernel-load --write-cache "*" --cache-loc=/var/cache/apparmor /etc/apparmor.d" ]] || refuse "another call: $*"
    for f in "$@"; do [[ "$f" != --kernel-features=* ]] || features="$R${f#*=}"; done
    [[ "$(readlink "$R/proc/self/fd/3")" == /var/cache/apparmor/k1.0 ]] || { echo "Could not get cachename"; mkdir "$R/var/cache/apparmor/k1.0"; cp "$features" "$R/var/cache/apparmor/k1.0/.features"; return; }
    k="$R/var/cache/apparmor/${OTHER:-$(cat "$features")}.0"; mkdir "$k"; cp "$features" "$k/.features"
    for f in "$R"/etc/apparmor.d/*; do [[ -f "$f" && "${f##*/}" != "${SKIP:-}" && -n "$(named "$f")" ]] || continue
        [[ ! -L "$R/etc/apparmor.d/force-complain/${f##*/}" ]] || continue; echo "compiled $(cat "$f")" > "$k/${f##*/}"; done
}
RUN
    FAMILY="$1" base="$T/aa/base" R="$T/aa/tree" in="$T/aa/tree/run/layer-seal" bash -euo pipefail <(cat "$T/run-lines" "$T/lines") > "$T/log" 2>&1
}
have() { (cd "$T/aa/tree/var/cache/apparmor" && grep -r . . | LC_ALL=C sort | xargs); }
profiles debian || fail "compiling the profiles"
[[ "$(have)" = "./k1.0/.features:k1 ./k1.0/a:compiled a2 ./k1.0/own:compiled own" ]] || fail "other profiles are compiled: $(have)"
profiles redhat || fail "a system without AppArmor"; [[ "$(have)" = *"a:compiled a1 ./k1.0/gone:compiled gone" ]] || fail "a system without AppArmor was changed"
! profiles debian 'rm -r "$T/aa/base/var/cache/apparmor/k1.0"' || fail "a base without compiled profiles is taken"
! profiles debian 'cp -r "$T/aa/base/var/cache/apparmor/k1.0" "$T/aa/base/var/cache/apparmor/k2.0"' || fail "a base for two kernels is taken"
! SKIP=own profiles debian || fail "a profile that was not compiled is taken"; grep -q "profile own was not compiled" "$T/log" || fail "it does not name the profile"
SKIP=own profiles debian 'mkdir "$T/aa/tree/etc/apparmor.d/disable"; ln -s ../own "$T/aa/tree/etc/apparmor.d/disable/own"' || fail "a profile that is switched off is refused"
for f in x.dpkg-dist x.dpkg-old x.dpkg-new x.orig "x~" README; do
    F="$f" profiles debian 'echo x > "$T/aa/tree/etc/apparmor.d/$F"' || fail "$f is refused, which the parser leaves out"
    [[ "$(have)" != *"compiled x"* && ! -e "$T/aa/tree/run/layer-seal/ask" ]] || fail "$f left something"
done
profiles debian 'echo "# nothing" > "$T/aa/tree/etc/apparmor.d/remark"' || fail "a file without a profile is refused"
profiles debian 'mkdir "$T/aa/tree/etc/apparmor.d/force-complain"; ln -s /etc/apparmor.d/own "$T/aa/tree/etc/apparmor.d/force-complain/own"' || fail "a profile that only complains is refused"
SKIP=own profiles debian 'mkdir "$T/aa/tree/etc/apparmor.d/disable"; ln -s /etc/apparmor.d/own "$T/aa/tree/etc/apparmor.d/disable/own"' || fail "a profile switched off by a link from / is refused"
! SKIP=own profiles debian 'echo broken > "$T/aa/tree/etc/apparmor.d/own"' || fail "a file that the parser can't read is taken"
! OTHER=k2 profiles debian || fail "profiles for another kernel are taken"; grep -q "compiled for another kernel" "$T/log" || fail "it does not say that the kernel is another"
ok "AppArmor's profiles are compiled anew for the base's kernel, a stage's own too, before the files get their times"

# The search at the end: the real one on a small disk, with stand-ins for the sealing and the base's files
cp -r "$ROOT/shared" "$T/shared"
echo 'cp "$SMALL" "$3/disk/golden.raw"' > "$T/shared/large/seal.sh"
echo 1 > "$T/t/boot/vmlinuz-1"; touch "$T"/b/{vmlinuz,boot_cmdline}; (cd "$T/files" && echo plain | cpio -o -H newc 2> /dev/null) > "$T/b/initrd.img"
sealed() { SMALL="$T/small.raw" bash "$T/shared/large/seal-folder.sh" --image "$ROOT/ubuntu-2604-loaded" "${all[@]}" "$@" > "$T/log" 2>&1; }
rm -r "$T/files/d" "$T/files/label"; mkdir -p "$T"/files/{etc,var/lib/dpkg/info}
echo "root:x:0:0:root:/root:/bin/bash" > "$T/files/etc/passwd"; echo "root:*:1::::::" > "$T/files/etc/shadow"; touch "$T/files/var/lib/dpkg/"{status,diversions}
echo /etc/passwd > "$T/files/var/lib/dpkg/info/base-files.list"; touch "$T/files/etc/machine-id"
disk2() { rm -f "$T/small.raw"; truncate -s 10M "$T/small.raw"; echo "start=2048, size=16384, type=83" | sfdisk -q --label dos "$T/small.raw"
    mke2fs -q -t ext4 -F -b 4096 -E offset=1048576,root_owner=0:0 -d "$T/files" "$T/small.raw" 2048; }
disk2; sealed || fail "a clean disk"
[[ -s "$T/out/golden.raw" ]] || fail "no disk"; rm -r "$T/out"
mkdir -m 0777 "$T/files/etc/open"; disk2
! sealed || fail "a folder that everybody may write to"
grep -q "etc/open" "$T/log" && grep -q "the finished disk was refused" "$T/log" || fail "it does not say why"
[[ ! -e "$T/out" && -z "$(find "$T" -maxdepth 1 -name 'seal.*')" ]] || fail "a refused disk was left"
chmod 0755 "$T/files/etc/open"; echo ours-build-7 > "$T/files/etc/open/x"; disk2
sealed || fail "the same with the right mode"; rm -r "$T/out"
! sealed --trace ours-build-7 || fail "the build machine's name"
printf 'trace\t*\t/etc/open/x\ta test\n' > "$T/ours.tsv"; sealed --trace ours-build-7 --allow "$T/ours.tsv" || fail "the builder's own list"; rm -r "$T/out"
ok "the finished disk is searched: a folder open to everybody and a trace of the build are refused, a list of one's own counts"
[[ $# -gt 0 ]] || { echo "PASS: $n checks"; exit 0; }

image="$(realpath "$1")" base="$(realpath "$2")" tree="$(realpath "$3")"
all=(--image "$image" --base "$base" --base-tree "$tree" --tree "$T/tree" --out "$T/out")
cp -a --reflink=auto "$tree" "$T/tree"
echo "a step of the build" > "$T/tree/etc/own-step"; echo x > "$T/tree/etc/ssh/ssh_host_test_key"; echo x > "$T/tree/tmp/left"
printf 'profile own-step /opt/own-step flags=(unconfined) {\n}\n' > "$T/tree/etc/apparmor.d/own-step"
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
for f in /etc/ssh/ssh_host_test_key /tmp/left /dev/null /dev/zero /dev/urandom /run/sshd /run/layer-seal /proc/self; do
    ! in_fs "stat $f" | grep -q '^Inode:' || [[ -e "$tree$f" ]] || fail "$f is on the disk"
done
kernel="$(cd "$tree/var/cache/apparmor" && echo *)"
in_fs "stat /var/cache/apparmor/$kernel/own-step" | grep -q '^Inode:' || fail "the profile of the build's step is not compiled"
for f in vmlinuz initrd.img boot_cmdline; do cmp "$base/$f" "$T/out/$f" || fail "$f is not the base's"; done
for f in / /etc/passwd /usr/bin/bash; do ! in_fs "ea_list $f" | grep -q selinux || fail "$f has the build machine's label"; done
caps() { find "$1" -xdev -type f -perm /111 -exec getcap {} + 2> /dev/null | sed "s|^$1||" | sort; }
while read -r f _; do in_fs "ea_list $f" | grep -q security.capability || fail "$f lost its capability"; done < <(caps "$tree")
python3 -I "$ROOT/shared/large/labels.py" --none "$T/out/golden.raw" | grep -q "taken from 0 of" || fail "labels are left"
ok "a tree sealed without mounts: the build's step is there, nothing of the seal's own, no label, the base's kernel"
echo "PASS: $n checks"

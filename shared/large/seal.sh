#!/bin/bash
# seal.sh: layer.sh's last step, run as root of a user namespace with its own mounts. It cleans
# and seals the tree <lower> (an overlay's lowerdir list, in the folder given first) in one more
# overlay, so the kept folders stay as the playbooks left them, and writes <run>/disk/golden.raw.
# Arguments: see the call in layer.sh.
# With "plain" as <lower>, the folder given first is itself the tree: nothing is mounted, and the tree is changed.
# seal-folder.sh calls it like that, for a build that may not mount anything. "plain-no-devices" is the same without
# making device files.
set -euo pipefail
cd "$1"; shift
lower="$1" run="$2" disk="$3" base="$4" shared="$5" image="$6"
R="$run/merged"
last=$SECONDS; part() { echo "seal: $((SECONDS - last))s $*"; last=$SECONDS; }
refuse() { echo "seal: refused: $*" >&2; exit 1; }
# shellcheck source=/dev/null
. "$image/image.env"
FAMILY="${FAMILY:-debian}"
file_times=(python3 -I "$shared/tools/file-times.py")
made=()
unmake() { [[ "${#made[@]}" -eq 0 ]] || rm -rf "${made[@]}"; made=(); }
if [[ "$lower" == plain* ]]; then
    R="$PWD"; trap unmake EXIT
    # The programs of the image that the seal calls need these four. Everything made here goes again below.
    [[ -d "$R/dev" && -d "$R/run" ]] || refuse "$R has no /dev or /run"
    for d in "null 1 3" "zero 1 5" "random 1 8" "urandom 1 9"; do
        read -r name major minor <<< "$d"
        [[ ! -e "$R/dev/$name" ]] || continue
        if [[ "$lower" == plain-no-devices ]]; then
            # An empty file takes what they write to /dev/null. Without the others OpenSSL asks the kernel for random bytes.
            [[ "$name" != null ]] || { made+=("$R/dev/null"); install -m 666 /dev/null "$R/dev/null"; }
            continue
        fi
        mknod -m 666 "$R/dev/$name" c "$major" "$minor" || refuse "this container may not make device files (it needs CAP_MKNOD, or --no-devices)"
        made+=("$R/dev/$name")
    done
    for d in sshd layer-seal; do [[ ! -e "$R/run/$d" ]] || refuse "/run/$d is in the tree already"; done
    mkdir -m 755 "$R/run/sshd"; made+=("$R/run/sshd" "$R/run/layer-seal")
else
    mkdir -p "$run/upper" "$run/ovl" "$R"
    LIBMOUNT_FORCE_MOUNT2=always mount -t overlay overlay -o "userxattr,volatile,lowerdir=$lower,upperdir=$run/upper,workdir=$run/ovl" "$R"
    mount --rbind /dev "$R/dev"; mount -t proc proc "$R/proc"
    # sshd wants its folder in /run before it tells its settings, which the seal reads.
    mount -t tmpfs -o mode=755 tmpfs "$R/run"; mkdir -m 755 "$R/run/sshd"
fi

# What starting the tree in a container and installing packages left behind.
rm -f "$R"/etc/ssh/ssh_host_*
find "$R/var/log" -type f \( -name '*.log' -o -name '*.log.*' -o -name '*.gz' -o -name '*.[0-9]' -o -name '*.old' \
    -o -name syslog -o -name messages -o -name wtmp.db \) -delete
find "$R/var/log" -type f \( -name btmp -o -name wtmp -o -name lastlog \) -exec truncate -s 0 {} +
# systemd's marks that a VM of this image was started before, and what it made on that start.
# .autorelabel: Fedora's own, made on a start without SELinux, and a VM would label every file again and restart.
rm -f "$R/.autorelabel"
rm -rf "$R"/{etc,var}/.updated "$R/etc/.pwd.lock" "$R/root/.ansible"
# What the stages' own checks left when they started each program once: names and dates of that day. The programs make it again.
rm -rf "$R/root/.config/go/telemetry" "$R/root/.codex/tmp" "$R/root/.local/state/goose/logs"
for d in .config/go .codex .local/state/goose; do [[ ! -d "$R/root/$d" ]] || rmdir --ignore-fail-on-non-empty "$R/root/$d"; done
# Ubuntu Pro's own package lists, from the network of that day. Each `apt update` in a VM fetches them (esm-cache.service); the folders
# stay, as without them it makes all of it anew.
for d in lib/apt/lists cache/apt; do
    [[ ! -d "$R/var/lib/ubuntu-advantage/apt-esm/var/$d" ]] || find "$R/var/lib/ubuntu-advantage/apt-esm/var/$d" -type f -delete
done
# Leftovers: end
[[ -e "$base/etc/udev/hwdb.bin" ]] || rm -f "$R/etc/udev/hwdb.bin"
[[ -e "$base/var/lib/systemd/linger" ]] || rmdir "$R/var/lib/systemd/linger" 2> /dev/null || true
rm -rf "$R"/var/cache/apt/archives/*.deb "$R"/var/cache/libdnf5/* "$R"/var/spool/cron/crontabs/*
find "$R/tmp" "$R/var/tmp" -mindepth 1 -delete

# Container images made in here are stored in a form a VM's Docker or Podman can't use (another
# storage driver, other attributes).
shopt -s nullglob
D="$R/var/lib/docker" C="$R/var/lib/containers/storage"
for f in "$D"/fuse-overlayfs/[!l]* "$D"/overlay2/[!l]* "$D"/vfs/dir/* "$C"/overlay/[!l]* "$C"/vfs/dir/* \
    "$R"/var/lib/containerd/io.containerd.snapshotter.v1.*/snapshots/*; do
    refuse "${f#"$R"} is part of a container image made in the build; load it when the VM starts"
done
# What Docker and containerd wrote when they ran in the build goes, the storage driver too, with which Docker would
# stay. Each VM's Docker makes its own at its first start.
rm -f "$R/etc/docker/key.json"
for f in "$D" "$R/var/lib/containerd"; do [[ ! -d "$f" ]] || find "$f" -mindepth 1 -delete; done

# The same seal and checks as in the base, with the image's own environment and nothing of the caller's.
in_tree() { env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root LC_ALL=C FAMILY="$FAMILY" SYSTEM="$SYSTEM" SOURCE_PAGE="$SOURCE_PAGE" chroot "$R" "$@"; }
in="$R/run/layer-seal"; mkdir "$in"
cp "$shared"/seal/*.sh "$in/"
in_tree sh /run/layer-seal/seal.sh
in_tree sh /run/layer-seal/seal-authorized-keys.sh --no-root-key
in_tree sh /run/layer-seal/sshd-enforce.sh verify "$FAMILY" --root / --user root
# What podman writes into a container, back as the base has it. The resolvers come below, after the check.
rm -f "$R/etc/resolv.conf"; : > "$R/etc/resolv.conf"
for f in etc/hosts etc/hostname; do
    rm -f "$R/$f"; [[ ! -e "$base/$f" ]] || cp -a "$base/$f" "$R/$f"
done
: > "$R/etc/machine-id"
COVE_BOX_ROOT="$R" COVE_SEAL_TEST=1 APT_HOSTS="${APT_HOSTS:?}" sh "$shared/seal/box-config-check.sh"
# The same two files as ../mkosi.finalize puts into the base last.
last_files=(etc/resolv.conf etc/ssh/sshd_config.d/00-cove-hardening.conf)
for f in "${last_files[@]}"; do install -D -m 0644 "$shared/last/$f" "$R/$f"; done
# AppArmor's profiles, compiled ahead again as in ../mkosi.postinst.chroot: the stages and their packages bring profiles of their own,
# which each new VM would compile at its first start. All of them, as a package's file keeps its old time and wouldn't look changed.
# For the same kernel as in the base, whose own record says what it offers.
if [[ "$FAMILY" == debian ]]; then
    features=("$base"/var/cache/apparmor/*/.features) compiled="$R/var/cache/apparmor"
    [[ "${#features[@]}" -eq 1 && -s "${features[0]}" ]] || refuse "the base has no compiled AppArmor profiles, or for more than one kernel"
    kernel="${features[0]#"$base/var/cache/apparmor/"}" kernel="${kernel%/.features}"
    cp "${features[0]}" "$in/features"
    find "$compiled" -mindepth 1 -delete
    # The parser asks /proc for the name of the folder it opened. Where nothing may be mounted, each number it may have leads there.
    if [[ ! -e "$R/proc/self" ]]; then
        made+=("$R/proc/self"); mkdir -p "$R/proc/self/fd"
        for n in {0..63}; do ln -s "/var/cache/apparmor/$kernel" "$R/proc/self/fd/$n"; done
    fi
    in_tree apparmor_parser --skip-kernel-load --write-cache --kernel-features=/run/layer-seal/features --cache-loc=/var/cache/apparmor /etc/apparmor.d
    cmp "${features[0]}" "$compiled/$kernel/.features" || refuse "AppArmor's profiles were compiled for another kernel than the base's"
    # It ends well also when it could write nothing. What it leaves out on purpose may be there: a profile that is switched off or only
    # complains, and a file in which it finds no profile when it goes through a folder (a package's leftover, a README, only remarks).
    for f in "$R"/etc/apparmor.d/*; do
        name="${f##*/}" d="$R/etc/apparmor.d"
        [[ -f "$f" && ! -s "$compiled/$kernel/$name" ]] || continue
        # Links, which often lead to a place that is there only inside the image
        [[ ! -L "$d/disable/$name" && ! -e "$d/disable/$name" && ! -L "$d/force-complain/$name" && ! -e "$d/force-complain/$name" ]] || continue
        mkdir "$in/ask"; cp "$f" "$in/ask/"
        profiles="$(in_tree apparmor_parser --skip-kernel-load --names /run/layer-seal/ask)" && [[ -z "$profiles" ]] || refuse "AppArmor's profile $name was not compiled"
        rm -r "$in/ask"
    done
fi
# Profiles: end
"${file_times[@]}" tree "$R" "${SNAPSHOT:?}"
# -r: the old caches go, each of which holds the time its folder had.
[[ ! -x "$R/usr/bin/fc-cache" ]] || in_tree fc-cache -s -r
if [[ "$lower" == plain* ]]; then unmake; else umount "$R/proc" "$R/run"; umount -l "$R/dev"; fi
# The start tests look here for systemd's version. pack.sh writes the whole record in its place.
python3 -I - "$R/usr/share/doc/cove-box/packages.tsv" > "$run/disk/sources.json" <<'P'
import csv, json, sys
with open(sys.argv[1], newline="") as f:
    rows = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
    json.dump({"packages": [{"name": r["binary-package"], "version": r["version"]} for r in rows]}, sys.stdout)
P
part "clean, seal and check"

# The disk: the base's partition table, with its one partition as large as the files need. cove-agent
# grows it to the VM's disk.
new="$run/disk/golden.raw"
start="$(sfdisk -J "$disk" | python3 -c 'import json, sys; print(json.load(sys.stdin)["partitiontable"]["partitions"][0]["start"] * 512)')"
field() { debugfs -R 'show_super_stats -h' "$disk?offset=$start" 2>/dev/null | sed -n "s/^$1: *//p"; }
uuid="$(field 'Filesystem UUID')" label="$(field 'Filesystem volume name')"
[[ -n "$uuid" && "$label" != "<none>" ]] || { echo "seal: the base's file system can't be read" >&2; exit 1; }
used="$(du -sxB1 "$R" | cut -f1)"
# A tenth for the file system's own tables, and 1 GiB of room for the first start.
mib=$(((used + used / 10) / 1048576 + 1024)) least=$((($(stat -c %s "$disk") - start) / 1048576 - 1))
[[ "$mib" -ge "$least" ]] || mib="$least"
truncate -s "$((start + (mib + 1) * 1048576))" "$new"
sfdisk -d "$disk" | sed -E -e '/^last-lba:/d' -e "s/, size= *[0-9]+/, size= $((mib * 2048))/" | sfdisk -q "$new"
E2FSPROGS_FAKE_TIME=1767225600 mke2fs -q -t ext4 -F -b 4096 -U "$uuid" -L "$label" -m 1 -E "offset=$start,hash_seed=$uuid,lazy_itable_init=1,root_owner=0:0" -d "$R" "$new" "$((mib * 256))"
part "write the file system"
e2fsck -fn "$new?offset=$start" >/dev/null || { echo "seal: the new file system has errors" >&2; exit 1; }
if [[ "$FAMILY" == redhat ]]; then
    grep -qx 'SELINUX=enforcing' "$R/etc/selinux/config" || refuse "SELinux is not enforcing in this image"
    python3 -I "$shared/large/labels.py" "$new" "$R"
    part "write SELinux's labels"
else
    # On a machine with SELinux mke2fs copies that machine's labels, which mean nothing in an image without it.
    python3 -I "$shared/large/labels.py" --none "$new"
    part "take the build machine's labels away"
fi
"${file_times[@]}" disk "$new" "$SNAPSHOT"
part "set the files' times"
e2fsck -fn "$new?offset=$start" >/dev/null || { echo "seal: the file system has errors after the labels and times" >&2; exit 1; }
for f in "${last_files[@]}"; do
    debugfs -R "cat /$f" "$new?offset=$start" 2>/dev/null | cmp -s - "$shared/last/$f" || refuse "/$f on the disk is not shared/last/$f"
done
part "check the file system"

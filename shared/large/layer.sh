#!/bin/bash
# layer.sh: put Ansible playbooks on top of a finished image and write the new finished image,
# without starting a VM. An ordinary user is enough; no root, no KVM.
#
#   layer.sh --image <image folder> --base <dir> --work <dir> --out <dir>
#            --stage <playbook.yml> [--stage ...]
#            [--packages <folder>] [--secret <name>=<file>]... [--fresh] [--retry] [-- <ansible-playbook option>...]
#
# <base> holds golden.raw, vmlinuz, initrd.img and boot_cmdline, as fetch-base.sh writes them. The
# steps:
#   1. unpack the base's one partition (kept in <work>, so only the first build does it);
#   2. each stage: put an overlay on the tree of the stage before, boot it with systemd in a
#      rootless podman container and run the playbook in it over ssh (hosts: layer). What the
#      stage changed is kept as a folder under a key made from the base, the image.env, the
#      playbook and its inputs, so a build repeats only the stages from the first change on;
#   3. refuse the result if a stage changed the kernel, or if it holds a secret (secrets.py);
#   4. clean and seal in a throwaway overlay with ../seal, and write the disk: the base's partition
#      table and a new root file system with the base's UUID and label, as large as it needs.
# The kernel, the initrd and the boot line are the base's files, copied.
#
# A playbook names what it reads beside itself in lines "# layer-inputs: <path>...", relative to its
# folder; without one, all of the folder counts. The image's image.env always counts, and the playbook
# has its folder as the variable image.
#
# A stage's key can't see what the network serves. --fresh builds every stage again.
#
# --retry is for writing a playbook: it runs a failed stage again on top of what it left. Such a
# stage is not kept, so the next build without --retry runs it from its clean start.
#
# A secret is a file on this machine. The stage sees it at /run/layer-secrets/<name>, a
# read-only mount in the container's /run, which is not part of the tree.
#
# An image with RPM packages has a packages.lock beside its image.env, which counts for every stage. --packages names the
# repository that ../rpm/fetch.sh made from it. The stages see it at /run/layer-packages.
#
# While a stage runs, these are mounts too, never files in the tree: the ssh key the playbook
# comes in with, the ssh host key, and a stand-in for cove-agent (it needs a VM) and for
# sysctl's writes (the kernel is the host's). Checks that need a VM's own kernel or a desktop
# belong in a start of the finished image: a playbook names each with a debug message
# "vm-check: <command> # <why>", and layer.sh writes them to <out>/vm-checks.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SHARED="$(cd "$HERE/.." && pwd)"
die() { echo "layer: ERROR: $*" >&2; exit 1; }
FORMAT=1 # raise it when a stage would come out differently: it is part of every stage's key
T0=$SECONDS TLAST=$SECONDS
step() { echo "layer: time $((SECONDS - TLAST))s $*" | tee -a "$WORK/times"; TLAST=$SECONDS; }

ARGS=("$@") IMAGE="" BASE="" WORK="" OUT="" PACKAGES="" FRESH=0 RETRY=0
STAGES=() SECRETS=() ANSIBLE=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --base) BASE="$(realpath "${2:?}")"; shift 2 ;;
        --work) WORK="${2:?}"; shift 2 ;;
        --out) OUT="${2:?}"; shift 2 ;;
        --image) IMAGE="$(realpath "${2:?}")"; shift 2 ;;
        --stage) STAGES+=("${2:?}"); shift 2 ;;
        --packages) PACKAGES="$(realpath "${2:?}")"; shift 2 ;;
        --secret) SECRETS+=("${2:?}"); shift 2 ;;
        --fresh) FRESH=1; shift ;;
        --retry) RETRY=1; shift ;;
        --) shift; ANSIBLE=("$@"); break ;;
        *) die "unknown argument: $1" ;;
    esac
done
[[ "$EUID" -ne 0 ]] || die "run it as an ordinary user"
for f in golden.raw vmlinuz initrd.img boot_cmdline; do [[ -f "$BASE/$f" ]] || die "the base has no $f"; done
[[ -f "$IMAGE/image.env" ]] || die "--image wants a folder with an image.env"
[[ -n "$WORK" && -n "$OUT" ]] || die "--work and --out are required"
[[ "${#STAGES[@]}" -gt 0 ]] || die "at least one --stage is required"
[[ ! -e "$OUT" ]] || die "$OUT exists"
LOCK="$IMAGE/$(. "$IMAGE/image.env"; echo "${RPM_LOCK:-packages.lock}")"
[[ ! -e "$LOCK" || -s "$PACKAGES/repodata/repomd.xml" ]] || die "$IMAGE has a ${LOCK##*/}: --packages wants its repository"
umask 022
mkdir -p "$WORK/trees"; WORK="$(realpath "$WORK")"
# -o: podman's helpers outlive the build and must not keep the lock.
if [[ -z "${LAYER_LOCKED:-}" ]]; then
    rc=0; LAYER_LOCKED=1 flock -n -o -E 75 "$WORK/lock" bash "$0" "${ARGS[@]}" || rc=$?
    [[ "$rc" -ne 75 ]] || die "another build uses $WORK"
    exit "$rc"
fi
: > "$WORK/times"
RUN="$(mktemp -d "$WORK/run.XXXXXX")"; NAME="layer-$(basename "$RUN" | tr . -)"
cleanup() {
    podman rm -f -t 5 "$NAME" >/dev/null 2>&1 || true
    podman unshare umount "$RUN/root" 2>/dev/null || true
    podman unshare rm -rf "${RUN:?}"
}
trap cleanup EXIT

secret_mounts=() secret_files=()
for s in "${SECRETS[@]}"; do
    n="${s%%=*}" f="$(realpath "${s#*=}")"
    [[ "$n" =~ ^[A-Za-z0-9_-]+$ && -s "$f" ]] || die "--secret wants <name>=<file that is not empty>"
    secret_mounts+=(-v "$f:/run/layer-secrets/$n:ro"); secret_files+=("$f")
done

package_mount=(); [[ -z "$PACKAGES" ]] || package_mount=(-v "$PACKAGES:/run/layer-packages:ro")

hash_files() { find "$@" -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -c1-32; }
# The kernel a tree carries: /boot's kernels and every module.
kernel_of() { podman unshare bash -c 'cd "$1"; { find boot -name "vmlinu*" -type f; find usr/lib/modules -type f ! -name "modules.*"; } 2>/dev/null | LC_ALL=C sort | xargs -d "\n" sha256sum' - "$1"; }

run_stage() { # <playbook> <tree> <log>
    local play="$1" tree="$2" log="$3" port rc=0
    ssh-keygen -q -t ed25519 -N '' -C layer-build -f "$RUN/key" <<<y >/dev/null
    ssh-keygen -q -t ed25519 -N '' -C layer-host -f "$RUN/host" <<<y >/dev/null
    printf '#!/bin/sh\nexec systemd-notify --ready --exec \\; sleep infinity\n' > "$RUN/agent"
    # Reads are answered, writes do nothing: most of them would be refused here anyway.
    cat > "$RUN/sysctl" <<'STUB'
#!/bin/sh
for a in "$@"; do case "$a" in -w | --write | -p* | --load* | --system | *=*) exit 0 ;; esac; done
exec /usr/sbin/sysctl "$@"
STUB
    chmod 755 "$RUN/agent" "$RUN/sysctl"
    # podman makes a missing mount point in the tree: note which, and take them out again.
    local made=() m
    for m in /root/.ssh /root/.ssh/authorized_keys /etc/ssh/ssh_host_ed25519_key /usr/local/bin/cove-agent /usr/local/sbin/sysctl; do
        podman unshare test -e "$tree$m" || made=("$m" "${made[@]}")
    done
    # Every right is root's inside this user's own namespace, none is the machine's. The tasks
    # expect what root has in a VM: their browser checks read other processes' namespaces.
    podman run -d --name "$NAME" --security-opt label=disable --security-opt seccomp=unconfined \
        --systemd=always --cap-add ALL --security-opt unmask=ALL --shm-size 2g --hostname cove-image-build-container \
        -p 127.0.0.1::22 \
        -v "$RUN/key.pub:/root/.ssh/authorized_keys" -v "$RUN/host:/etc/ssh/ssh_host_ed25519_key" \
        -v "$RUN/agent:/usr/local/bin/cove-agent" -v "$RUN/sysctl:/usr/local/sbin/sysctl:ro" \
        "${package_mount[@]}" "${secret_mounts[@]}" --rootfs "$tree" /sbin/init >/dev/null
    # Some programs behave differently when they see podman's marker (a browser may turn its
    # sandbox off by itself). The tasks are written for a VM, so take the marker away.
    podman exec "$NAME" sh -c 'umount /run/.containerenv 2>/dev/null; rm -f /run/.containerenv; test ! -e /run/.containerenv' \
        || die "podman's marker file can't be removed"
    port="$(podman port "$NAME" 22/tcp | sed 's/.*://')"
    (cd "$(dirname "$play")" && ANSIBLE_NOCOLOR=1 ANSIBLE_HOST_KEY_CHECKING=False \
        ANSIBLE_SSH_ARGS='-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o IdentitiesOnly=yes' ANSIBLE_CALLBACKS_ENABLED=ansible.posix.profile_tasks \
        ansible-playbook -i 'layer,' -e ansible_host=127.0.0.1 -e "ansible_port=$port" -e ansible_user=root -e ansible_python_interpreter=/usr/bin/python3 \
        -e "ansible_ssh_private_key_file=$RUN/key" -e "image=$IMAGE" "${ANSIBLE[@]}" "$play") > "$log" 2>&1 || rc=$?
    podman stop -t 60 "$NAME" >/dev/null || true
    podman rm -f "$NAME" >/dev/null
    for m in "${made[@]}"; do
        podman unshare sh -c 'if [ -d "$1" ]; then rmdir "$1" 2>/dev/null || true; elif [ ! -s "$1" ]; then rm -f "$1"; fi' - "$tree$m"
    done
    return "$rc"
}

main() {
# The base's identity: its content once, then remembered by path, size and time.
stamp="$(stat -c '%n %s %Y %i' "$BASE/golden.raw")"
memo="$WORK/trees/base-$(sha256sum <<<"$stamp" | cut -c1-32)"
if [[ ! -f "$memo.ok" ]]; then
    podman unshare rm -rf "$memo"
    podman unshare bash "$HERE/unpack-disk.sh" "$BASE/golden.raw" "$memo"
    kernel_of "$memo" > "$memo.kernel"
    sha256sum < "$BASE/golden.raw" | cut -d' ' -f1 > "$memo.new"; mv "$memo.new" "$memo.ok"
    step "unpack the base"
fi
key="$(cat "$memo.ok")" lower="$(basename "$memo")"  # names in <work>/trees: an overlay takes a list of limited length
for s in "${STAGES[@]}"; do
    play="$(realpath "$s")"; [[ -f "$play" ]] || die "no playbook $play"
    read -r -a inputs <<<"$(sed -n 's/^# layer-inputs: *//p' "$play" | tr '\n' ' ')"
    [[ "${#inputs[@]}" -gt 0 ]] || inputs=(.)
    inputs=("${inputs[@]/#/$(dirname "$play")/}")
    for i in "${inputs[@]}"; do [[ -e "$i" ]] || die "$play: no input $i"; done
    key="$({ echo "$FORMAT $key ${ANSIBLE[*]}"; sha256sum < "$play"; sha256sum < "$IMAGE/image.env"; [[ ! -e "$LOCK" ]] || sha256sum < "$LOCK"; hash_files "${inputs[@]}"; } | sha256sum | cut -c1-32)"
    next="$WORK/trees/$key" label="$(basename "$play" .yml)"
    if [[ -f "$next.ok" && "$FRESH" -eq 0 ]]; then
        lower="$key:$lower"; cat "$next.vm-checks" >> "$RUN/vm-checks"; step "$label: unchanged, reused"; continue
    fi
    retried=0 left=""
    [[ "$RETRY" -eq 0 ]] || left="$(sed -n "s/^$label //p" "$WORK/failed" 2>/dev/null || true)"
    if [[ -n "$left" ]]; then
        retried=1; [[ "$left" == "$next" ]] || { podman unshare rm -rf "$next"; podman unshare mv "$left" "$next"; }
    else
        podman unshare rm -rf "$next"
    fi
    podman unshare rm -rf "$next.ovl"; rm -f "$next.ok"
    echo "$label $next" > "$WORK/failed"
    # volatile: package installs sync after every file, which a build that starts again after a
    # crash doesn't need; one sync at the end instead. The mount stays in the mount
    # namespace all of this user's podman commands share.
    podman unshare sh -ec 'cd "$4"; mkdir -p "$2" "$2.ovl" "$3"; chmod 755 "$2"
        LIBMOUNT_FORCE_MOUNT2=always mount -t overlay overlay -o "userxattr,volatile,lowerdir=$1,upperdir=$2,workdir=$2.ovl" "$3"' - "$lower" "$key" "$RUN/root" "$WORK/trees"
    run_stage "$play" "$RUN/root" "$WORK/$label.log" || { tail -40 "$WORK/$label.log" >&2; die "$label failed: $WORK/$label.log (changes: $next)"; }
    step "$label: playbook"
    [[ "${#secret_files[@]}" -eq 0 ]] || podman unshare python3 "$HERE/secrets.py" "$RUN/root" "${secret_files[@]}" || die "$label left a secret in the tree"
    kernel_of "$RUN/root" | diff "$memo.kernel" - > "$WORK/kernel.diff" || die "$label changed the kernel or its modules ($WORK/kernel.diff); a stage keeps the base's"
    podman unshare umount "$RUN/root"; podman unshare rm -rf "$next.ovl"
    sed -n 's/^ *"msg": "vm-check: \(.*\)"$/\1/p' "$WORK/$label.log" > "$next.vm-checks"
    sync -f "$WORK"; rm -f "$WORK/failed"
    [[ "$retried" -eq 1 ]] || touch "$next.ok"
    lower="$key:$lower"; cat "$next.vm-checks" >> "$RUN/vm-checks"
    step "$label: checks"
done

mkdir -p "$RUN/disk"
podman unshare unshare --mount --pid --fork --kill-child bash "$HERE/seal.sh" "$WORK/trees" "$lower" "$RUN" \
    "$BASE/golden.raw" "$memo" "$SHARED" "$IMAGE"
step "clean, seal and write the disk"
for f in vmlinuz initrd.img boot_cmdline; do cp "$BASE/$f" "$RUN/disk/$f"; done
cp "$RUN/vm-checks" "$RUN/disk/vm-checks"
mkdir -p "$(dirname "$OUT")"; mv "$RUN/disk" "$OUT"
echo "layer: time $((SECONDS - T0))s in all" | tee -a "$WORK/times"
ls -ls "$OUT"
[[ ! -s "$OUT/vm-checks" ]] || { echo "layer: NOT CHECKED YET, to run in a VM started from this image:"; cat "$OUT/vm-checks"; }
}
main

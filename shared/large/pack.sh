#!/bin/bash
# pack.sh --image <folder here> --base <folder of fetch-base.sh> --disk <folder of layer.sh> --out <new folder> [--versions <file>]
# --versions as for shared/build.sh.
# The finished large image as an OCI layout, unsigned, with the record of what it is made from: like shared/build.sh does
# it for the others. Prints the index's checksum and the date label, one a line. Needs debugfs, git, and
# Python 3.14 with numpy: the workflow runs it in the builder container, where the repository is another user's.
set -euo pipefail
shopt -s inherit_errexit
HERE="$(cd "$(dirname "$0")" && pwd)"
die() { echo "pack: ERROR: $*" >&2; exit 1; }
while [[ $# -gt 0 ]]; do
    case "$1" in
        --image) IMAGE="${2:?}" ;; --base) BASEDIR="${2:?}" ;; --disk) DISK="${2:?}" ;; --out) OUT="${2:?}" ;; --versions) VERSIONS="${2:?}" ;;
        *) die "unknown option $1" ;;
    esac
    shift 2
done
[[ -n "${IMAGE:-}" && -n "${BASEDIR:-}" && -n "${DISK:-}" && -n "${OUT:-}" && ! -e "$OUT" ]] || die "four options are needed, and a folder that isn't there yet"
[[ "$IMAGE" =~ ^[a-z0-9-]+$ ]] || die "not the name of an image: $IMAGE"
# shellcheck source=/dev/null
. "$HERE/../../$IMAGE/image.env"
[[ "$IMAGE_NAME" == "$IMAGE" ]] || die "$IMAGE/image.env names another image"
g=(git -c "safe.directory=*" -C "$HERE")
[[ "$("${g[@]}" rev-parse --is-shallow-repository)" == false ]] || die "the date label needs every commit"
created="$("${g[@]}" log -1 --format=%ct)"
number="$("${g[@]}" log --first-parent --format=%ct | awk -v d="$((created / 86400))" 'int($1 / 86400) == d { n++ } END { print n + 0 }')"
label="$(date -u -d "@$created" +%Y-%m-%d)"; [[ "$number" -le 1 ]] || label+=".$number"
versions=""
if [[ -n "${VERSIONS:-}" ]]; then
    said="$(python3 "$HERE/../night/bundle.py" check "$VERSIONS")" || die "this checkout is not the commit with $VERSIONS"
    read -r versions created label <<< "$said"
fi
pins="$(python3 "$HERE/../night/bundle.py" pins large)"
case "$(uname -m)" in
    x86_64) arch=amd64 lock="$HERE/pins/mise.lock" ;; aarch64) arch=arm64 lock="$HERE/pins/arm64/mise.lock" ;; *) die "x86_64 and aarch64 only" ;;
esac
agents="$(python3 -I "$HERE/stages/agents/pins.py" record "$HERE/pins/agents" "$(uname -m)")"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
start="$(sfdisk -J "$DISK/golden.raw" | python3 -c 'import json, sys; p = json.load(sys.stdin)["partitiontable"]["partitions"]; assert len(p) == 1, "one partition expected"; print(p[0]["start"] * 512)')"
debugfs -R "dump /usr/share/doc/cove-box/packages.tsv $T/packages.tsv" "$DISK/golden.raw?offset=$start" 2> /dev/null
[[ -s "$T/packages.tsv" ]] || die "the image has no list of its packages"
python3 -I - "$BASEDIR/config.json" "$DISK" "$T/packages.tsv" "$lock" "$IMAGE" "$("${g[@]}" rev-parse HEAD)" \
    "$BASE@$BASE_DIGEST" "$SNAPSHOT" "$arch" "$pins" "$versions" "$agents" > "$DISK/sources.json" <<'P'
import csv, hashlib, json, pathlib, sys, tomllib
config, disk, packages, lock, recipe, commit, base, snapshot, arch, pins, versions, agents = sys.argv[1:]
key = "platforms.linux-" + {"amd64": "x64", "arm64": "arm64"}[arch]
old, disk = json.loads(pathlib.Path(config).read_text())["sources"], pathlib.Path(disk)
def sha(name):
    with open(disk / name, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()
new = [{"name": n, "version": e[0]["version"], "url": e[0][key]["url"],
        "sha256": e[0][key]["checksum"].removeprefix("sha256:")}
       for n, e in sorted(tomllib.loads(pathlib.Path(lock).read_text())["tools"].items())]
with open(packages, newline="") as f:
    rows = list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))
json.dump({"recipe": recipe, "recipe_commit": commit, "pins_sha256": pins, **({"versions_sha256": versions} if versions else {}), "base": base, "base_recipe_commit": old["recipe_commit"], "archive_snapshot": snapshot,
           "agent_version": old["agent_version"], "agent_sha256": old["agent_sha256"], "kernel": old["kernel"],
           "kernel_sha256": sha("vmlinuz"), "initrd_sha256": sha("initrd.img"), "rootfs_sha256": sha("golden.raw"),
           "downloads": old["downloads"] + new + json.loads(agents), "packages": rows}, sys.stdout)
P
digest="$(python3 "$HERE/../tools/pack.py" --image "$DISK" --out "$OUT" --arch "$arch" --name "$IMAGE_NAME" --version "$label" --os-version "$OS_VERSION" \
    --description "$IMAGE_DESCRIPTION" --licences "$IMAGE_LICENCES" --source "$IMAGE_SOURCE" --created "$created")"
printf '%s\n%s\n' "$digest" "$label"

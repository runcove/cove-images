#!/bin/bash
# fetch-base.sh <image folder> <empty or new folder>: fetch the published image that a large image
# is built on (BASE and BASE_DIGEST in its image.env) from ghcr.io, without a login. Every part is
# checked against the digest of the index, and the index's signature before anything else: it must
# come from this repository's publishing workflow (pins/cosign.env). It writes golden.raw, vmlinuz,
# initrd.img and boot_cmdline, of the variant for the processor type it runs on. Needs curl, jq and zstd.
# The slim images are signed by publish.yml, and the loaded ones by publish-large.yml: to build on one of those, image.env
# says BASE_WORKFLOW=publish-large.yml. There is no third value.
set -euo pipefail
shopt -s inherit_errexit
die() { echo "fetch-base: ERROR: $*" >&2; exit 1; }
# shellcheck source=/dev/null
. "${1:?usage: fetch-base.sh <image folder> <new folder>}/image.env"
# shellcheck source=/dev/null
. "$(dirname "$0")/pins/cosign.env"
case "${COVE_MACHINE:-$(uname -m)}" in
    x86_64) arch=amd64 ;;
    aarch64)
        arch=arm64
        # shellcheck source=/dev/null
        . "$(dirname "$0")/pins/arm64/cosign.env" ;;
    *) die "x86_64 and aarch64 only" ;;
esac
out="${2:?usage: fetch-base.sh <image folder> <new folder>}"
[[ "${BASE:-}" =~ ^[a-z0-9.-]+$ && "${BASE_DIGEST:-}" =~ ^sha256:[0-9a-f]{64}$ ]] || die "image.env needs BASE and BASE_DIGEST"
case "${BASE_WORKFLOW:=publish.yml}" in
    publish.yml | publish-large.yml) SIGNER="${SIGNER/"/publish.yml@"/"/$BASE_WORKFLOW@"}" ;;
    *) die "BASE_WORKFLOW is publish.yml or publish-large.yml, not $BASE_WORKFLOW" ;;
esac
mkdir -p "$out"; [[ -z "$(ls -A "$out")" ]] || die "$out is not empty"
name="${BASE_OWNER:-runcove}/cove-$BASE"
ask() { curl -fsSL --proto '=https' --retry 3 "$@"; }
T="$(mktemp -d)" && [[ -d "$T" ]] || die "no temporary folder"
trap 'rm -rf "$T"' EXIT
ask --proto-redir '=https' --max-time 600 -o "$T/cosign" "$COSIGN_URL"
echo "$COSIGN_SHA256  $T/cosign" | sha256sum -c --quiet - || die "cosign is not the pinned program"
chmod 0755 "$T/cosign"
# Its own empty folder for a login: none is needed, and one of the caller's must not play a part.
mkdir "$T/docker"
# The signature names the types in the index, and a small image may have arm64 beside amd64.
signed() { # <types>
    DOCKER_CONFIG="$T/docker" "$T/cosign" verify --certificate-oidc-issuer "$SIGNER_ISSUER" --certificate-identity "$SIGNER" \
        -a name="cove-$BASE" -a arch="$1" "ghcr.io/$name@$BASE_DIGEST" > "$T/signature" 2> "$T/log"
}
{ [[ "$arch" == amd64 ]] && signed amd64; } || signed amd64+arm64 \
    || { tail -5 "$T/log" >&2; die "$name@$BASE_DIGEST has no signature of $SIGNER"; }
token="$(ask --max-time 60 "https://ghcr.io/token?scope=repository:$name:pull" | jq -er .token)" || die "no anonymous token for $name"
part() { # <manifests | blobs> <digest> <file>
    ask --max-time 1800 -H @<(echo "Authorization: Bearer $token") -H 'Accept: application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json' \
        -o "$3" "https://ghcr.io/v2/$name/$1/$2"
    echo "${2#sha256:}  $3" | sha256sum -c --quiet - || die "$2 of $name is not what its digest says"
}
part manifests "$BASE_DIGEST" "$out/index.json"
manifest="$(jq -er --arg arch "$arch" '[.manifests[] | select(.platform.os == "linux" and .platform.architecture == $arch)] | if length == 1 then .[0].digest else error("not one") end' "$out/index.json")" \
    || die "$name has not exactly one $arch variant"
part manifests "$manifest" "$out/manifest.json"
part blobs "$(jq -er .config.digest "$out/manifest.json")" "$out/config.json"
layer() { jq -er --arg t "application/vnd.cove.$1" '[.layers[] | select(.mediaType == $t)] | if length == 1 then .[0].digest else error("not one") end' "$out/manifest.json"; }
part blobs "$(layer kernel.v1)" "$out/vmlinuz"
part blobs "$(layer initrd.v1)" "$out/initrd.img"
part blobs "$(layer rootfs.raw.v1+zstd)" "$out/disk.zst"
zstd -q -d --sparse "$out/disk.zst" -o "$out/golden.raw"; rm "$out/disk.zst"
jq -er .boot.cmdline "$out/config.json" > "$out/boot_cmdline"
echo "fetch-base: $name@$BASE_DIGEST, signed by $SIGNER"

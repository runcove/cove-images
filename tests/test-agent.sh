#!/bin/bash
# test-agent.sh: agent.sh takes the right files, from a folder and from addresses, and refuses a
# changed, a missing and an unnamed one. The files are made up; no network.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/../shared" && pwd)"
T="$(mktemp -d)" && [ -d "$T" ] || exit 1
trap 'rm -rf "$T"' EXIT
bad=0
A=cove-agent-x86_64-unknown-linux-musl B=cove-agent-aarch64-unknown-linux-musl

# In place of curl: the last part of the address is a file of the release.
mkdir "$T/bin"
cat > "$T/bin/curl" <<'CURL'
#!/bin/bash
while [[ $# -gt 1 ]]; do [[ "$1" != -o ]] || out="$2"; shift; done
cp "$RELEASE/${1##*/}" "$out"
CURL
chmod +x "$T/bin/curl"

# expect <name> <exit code> <text the output must hold> <commands that change the files or agent.env>
expect() {
    local d="$T/$1" rc=0 out f p
    mkdir -p "$d/release"; cd "$d"
    for f in "$A" "$B" THIRD-PARTY-NOTICES LICENSE NOTICE; do echo "made-up $f" > "release/$f"; done
    { echo COVE_VERSION=1.2.3; echo AGENT_VERSION=1.2.4; echo "AGENT_FOLDER=$d/release"
      for p in "AGENT $A" "AGENT_ARM64 $B" "THIRD_PARTY_NOTICES THIRD-PARTY-NOTICES" "LICENSE LICENSE" "NOTICE NOTICE"; do
          echo "${p% *}_SHA256=$(sha256sum "release/${p#* }" | cut -d' ' -f1)"
          echo "${p% *}_URL=https://example.com/v1.2.3/${p#* }"
      done; } > agent.env
    eval "$4"
    out="$(RELEASE="$d/release" PATH="$T/bin:$PATH" COVE_MACHINE="${machine:-x86_64}" "$HERE/tools/agent.sh" "$d/out" agent.env 2>&1)" || rc=$?
    if [[ "$rc" == 0 ]]; then
        [[ -x out/cove-agent && "$(cat out/cove-agent out/THIRD-PARTY-NOTICES out/LICENSE out/NOTICE)" == "$(cd release && cat "cove-agent-${machine:-x86_64}-unknown-linux-musl" THIRD-PARTY-NOTICES LICENSE NOTICE)" ]] || rc=wrong-files
    elif [[ -e out ]]; then rc=folder-left; fi
    if [[ "$rc" == "$2" && "$out" == *"$3"* ]]; then echo "ok    $1"; else echo "FAIL  $1: $rc, wanted $2 and '$3': $out"; bad=1; fi
}
web='sed -i s/^AGENT_FOLDER=.*/AGENT_FOLDER=/ agent.env'
expect folder 0 'cove-agent 1.2.4 of cove 1.2.3' ':'
machine=aarch64
expect folder-arm64 0 'agent.env, for arm64' ':'
expect addresses-arm64 0 'agent.env, for arm64' "$web"
expect changed-arm64 1 "$B does not have the checksum" "echo x >> release/$B"
expect no-checksum-arm64 1 'has no AGENT_ARM64_SHA256' 'sed -i /^AGENT_ARM64_SHA256/d agent.env'
machine=riscv64
expect other-machine 1 'x86_64 and aarch64 only' ':'
machine=x86_64
expect addresses 0 'cove-agent 1.2.4 of cove 1.2.3' "$web"
for f in "$A" THIRD-PARTY-NOTICES LICENSE NOTICE; do
    expect "folder-changed-$f" 1 "$f does not have the checksum" "printf X | dd of=release/$f bs=1 seek=3 conv=notrunc status=none"
    expect "folder-missing-$f" 1 "$f is not in" "rm release/$f"
    expect "address-changed-$f" 1 "$f does not have the checksum" "$web; printf X | dd of=release/$f bs=1 seek=3 conv=notrunc status=none"
    expect "address-missing-$f" 1 "$f could not be downloaded" "$web; rm release/$f"
done
expect no-checksum 1 'has no NOTICE_SHA256' 'sed -i /^NOTICE_SHA256/d agent.env'
expect no-address 1 'has no LICENSE_URL' "$web; sed -i /^LICENSE_URL/d agent.env"
expect plain-http 1 'has no AGENT_URL that starts with https' "$web; sed -i s/^AGENT_URL=https/AGENT_URL=http/ agent.env"
expect no-version 1 'has no AGENT_VERSION' 'sed -i /^AGENT_VERSION/d agent.env'
expect nothing-yet 1 'names no published cove release yet' "cp '$HERE/agent.env' agent.env; sed -i 's/=.*/=/' agent.env"
[[ "$bad" == 0 ]] && echo "test-agent: PASS"
exit "$bad"

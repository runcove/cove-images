#!/bin/bash
# test-first-call-renew.sh: a program that is in the image at one version, and that root renews by the maker's signed
# manifest, as Claude Code. The stand-in server and the helpers are those of test-first-call.sh, and so are the needs.
set -euo pipefail
# shellcheck source=tests/test-first-call.sh
. "$(dirname "$0")/test-first-call.sh"
manifest() { # <version in the address> <version in the manifest> [key] [what the program answers]
    local d="$T/www/m/$1"; mkdir -p "$d/linux-x64"; echo "$1" > "$T/www/stable"
    printf '#!/bin/sh\necho "%s"\n' "${4:-$2 (Tool)}" > "$d/linux-x64/tool"
    printf '{"version": "%s", "platforms": {"linux-arm64": {"checksum": "%s"}, "linux-x64": {"checksum": "%s"}}}\n' \
        "$2" "${sum//[0-9]/0}" "$(sha256sum < "$d/linux-x64/tool" | cut -d' ' -f1)" > "$d/manifest.json"
    rm -f "$d/manifest.json.sig"; gpg -q --batch -u "${3:-good}" --armor --detach-sign -o "$d/manifest.json.sig" "$d/manifest.json"
}
renew() { unshare -r "$T/lib/first-call" --renew agent > "$T/out" 2> "$T/err"; }
stays() { # <words>: --renew fails with them, and 2.1.9 is still the one and runs
    ! renew || fail "renewed, and should not be"
    grep -q "$1" "$T/err" || fail "--renew does not say: $1"
    [[ "$(ls "$T/system/agent")" = $'2.1.9\nlock' && "$("$T/agent" 2>&1)" = "2.1.9 (Tool)" ]] || fail "the old one is not as it was"
}
manifest 2.1.9 2.1.9; M="$W/m/2.1.9"
pin agent "$M/linux-x64/tool" "$(sha256sum < "$T/www/m/2.1.9/linux-x64/tool" | cut -d' ' -f1)" "VERSION=2.1.9 SIGNED=$M/manifest.json \
SIGNATURE=$M/manifest.json.sig KEY=good.gpg $good LATEST=$W/stable RELEASES=$W/m LIST=manifest.json LIST_SIGNATURE=sig PLATFORM=linux-x64 TRY=--version"
manifest 2.1.10 2.1.10
unshare -r "$T/lib/first-call" --get agent > "$T/out" 2> "$T/err" || fail "the pinned version"
[[ "$(cat "$T/out")" = "$T/system/agent/2.1.9/tool" ]] || fail "--get took another version than the pinned one"
ok "with a pinned file, --get fetches exactly that one, though the maker has a newer one"
manifest 2.1.10 2.1.10 other; stays "signature on the list of checksums is wrong"
manifest 2.1.10 2.1.10; sed -i 's/2\.1\.10/2.1.11/' "$T/www/m/2.1.10/manifest.json"; stays "signature on the list of checksums is wrong"
manifest 2.1.10 2.1.10; echo "# x" >> "$T/www/m/2.1.10/linux-x64/tool"; stays "wrong checksum"
manifest 2.1.10 2.1.8; stays "is of version 2.1.8, and nothing below 2.1.9"
echo "<html>" > "$T/www/stable"; stays "names no version"
ok "renewing by a manifest: another key, a changed manifest, another file, an older version, no version: the old one stays"
manifest 2.1.10 2.1.10 good "Illegal instruction"; stays "2.1.10 does not run here"; ok "a new version that does not run: the old one stays"
rc=0; "$T/lib/first-call" --renew agent > "$T/out" 2> "$T/err" || rc=$?
{ [[ "$rc" = 1 && ! -e "$mine/agent" ]] && grep -q "only root" "$T/err"; } || fail "a user renewed what root's copy hides"; ok "only root renews root's copy"
manifest 2.1.10 2.1.10; renew || fail "renewing"
[[ "$(ls "$T/system/agent")" = $'2.1.10\nlock' && "$("$T/agent" 2>&1)" = "2.1.10 (Tool)" ]] || fail "not renewed"
: > "$T/requests"; renew || fail "renewing again"; ! grep -q linux-x64 "$T/requests" || fail "fetched again"
manifest 2.1.9 2.1.9; ! renew || fail "went back"; grep -q "nothing below 2.1.10 is accepted" "$T/err" || fail "went back below the renewed one"
[[ "$("$T/agent" 2>&1)" = "2.1.10 (Tool)" ]] || fail "after an older list"
ok "root renews it for everybody; the same version is not fetched again, and an older one never, also above the pinned one"
# A program under way, started by the same root: this one can't see what runs outside its namespace, as the real one can.
cp "$(command -v sleep)" "$T/system/agent/2.1.10/busy"; manifest 2.1.11 2.1.11
# shellcheck disable=SC2016 # for the shell in the namespace
unshare -r bash -c '"$1/system/agent/2.1.10/busy" 60 & "$1/lib/first-call" --renew agent; rc=$?; ls "$1/system/agent"; kill $!; exit $rc' - "$T" \
    > "$T/out" 2> "$T/err" || fail "renewing while it runs"
{ grep -qx 2.1.10 "$T/out" && grep -q "2.1.10 is still running" "$T/err"; } || fail "the running one was taken away"
[[ "$("$T/agent" 2>&1)" = "2.1.11 (Tool)" ]] || fail "the new one is not the one that runs"; renew || fail "renewing after it ended"
[[ "$(ls "$T/system/agent")" = $'2.1.11\nlock' ]] || fail "the old one stayed for ever"; ok "a version that still runs stays until the next --renew"
echo "PASS: $n checks"

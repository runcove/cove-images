#!/bin/bash
# scan-folder.sh with a made-up tree and stand-ins for syft and grype.
set -uo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"; T="$(mktemp -d)" && [ -d "$T" ] || exit 1
trap 'rm -rf "$T"' EXIT
fails=0
cat > "$T/syft" <<'S'
#!/bin/bash
# As the real one in a folder: installed packages only with the reader for them. BLIND names a kind it no longer finds.
folder="${2#dir:}" readers="" out=""
while [ $# -gt 0 ]; do case "$1" in --select-catalogers) readers="$2" ;; syft-json=*) out="${1#syft-json=}" ;; esac; shift; done
found() { [[ "$readers" == *"+$1-cataloger"* && "${BLIND:-}" != "$2" && -n "$(find "$folder" -name "$3")" ]] && echo "{\"type\":\"$2\"}"; }
{ echo '{"type":"deb"}'; found javascript-package npm package.json; found ruby-installed-gemspec gem '*.gemspec'; found php-composer-installed php-composer installed.json; } |
    jq -s '{artifacts: .}' > "$out"
S
cat > "$T/grype" <<'G'
#!/bin/bash
# Knows a repaired hole in everything that is no package of the distribution. STALE: has no repair of anything.
echo "$*" >> "$(dirname "$0")/asked"
[ "$GRYPE_DB_VALIDATE_AGE $GRYPE_DB_MAX_ALLOWED_BUILT_AGE" = "true 48h" ] || { echo "no limit for the age of the data"; exit 3; }
report="$(jq --arg state "${STALE:-fixed}" '{matches: [.artifacts[] | select(.type != "deb") | {artifact: ., vulnerability: {fix: {state: $state}}}]}' "${1#sbom:}")"
echo "$report"
[[ "$*" != *"--fail-on high"* || "$(jq '.matches | length' <<< "$report")" = 0 ]] || exit 2
G
chmod +x "$T/syft" "$T/grype"
want() { # want <exit code> <word> <what> [<variable>=<value>]
    : > "$T/asked"
    out="$(env "${@:4}" "$here/.github/scan-folder.sh" "$T" "$T/tree" --config "a list.yaml" --fail-on high 2>&1)"; rc=$?
    if [ "$rc" = "$1" ] && grep -q "$2" <<< "$out"; then echo "ok: $3"; else echo "FAIL: $3: exit $rc: $out"; fails=1; fi
}
mkdir -p "$T/tree/usr/lib/node_modules/x"
want 0 "looked at 1 deb" "a folder without old packages passes, with data of at most two days"
want 0 "looked at 1 deb" "nobody outside can lift that limit" GRYPE_DB_VALIDATE_AGE=false GRYPE_DB_MAX_ALLOWED_BUILT_AGE=900h
if grep -q -- '^sbom:[^ ]* --config a list.yaml --fail-on high$' "$T/asked"; then echo "ok: grype gets the options"; else echo "FAIL: grype gets the options"; fails=1; fi
echo '{}' > "$T/tree/usr/lib/node_modules/x/package.json"
want 2 '"npm"' "an installed npm package with a repaired hole stops the build"
rm "$T/tree/usr/lib/node_modules/x/package.json"
for kind in npm gem php-composer; do want 1 "old $kind package, so this scan is blind" "a syft that no longer finds $kind stops the build" "BLIND=$kind"; done
want 1 "scan is blind" "a grype that knows no repairs stops the build" STALE=not-fixed
exit "$fails"

#!/bin/bash
# scan-folder.sh <folder with syft and grype> <folder to scan> <grype's options>...: grype over everything installed in a folder.
# In a folder, syft, which grype uses to find the packages, reads only the lock files of some languages and not what is installed, and grype has
# no option for it. So syft makes the list, with those readers added, and grype reads the list. Every scan of a folder goes through here.
# Data about weaknesses that are older than two days are an error: grype itself would take five-day-old ones.
# Before that the same way has to find an old package of each of these languages, or this stops.
set -euo pipefail
bin="${1:?usage: scan-folder.sh <programs> <folder> <option>...}" folder="${2:?usage: scan-folder.sh <programs> <folder> <option>...}"; shift 2
readers=+javascript-package-cataloger,+ruby-installed-gemspec-cataloger,+php-composer-installed-cataloger,+bitnami-cataloger,+conan-info-cataloger
T="$(mktemp -d)" && [ -d "$T" ] || exit 1
trap 'rm -rf "$T"' EXIT
export GRYPE_DB_VALIDATE_AGE=true GRYPE_DB_MAX_ALLOWED_BUILT_AGE=48h
# As grype asks syft itself: the functions in a Go program, and no package without a version.
list() {
    SYFT_CHECK_FOR_APP_UPDATE=false SYFT_GOLANG_CAPTURE_SYMBOLS=all SYFT_COMPLIANCE_MISSING_VERSION=drop \
        "$bin/syft" scan "dir:$1" --base-path "$1" --select-catalogers "$readers" -q -o "syft-json=$2" < /dev/null
}
mkdir -p "$T/old/usr/lib/node_modules/lodash" "$T/old/usr/lib/ruby/specifications" "$T/old/usr/share/php/composer"
echo '{"name": "lodash", "version": "4.17.4"}' > "$T/old/usr/lib/node_modules/lodash/package.json"
printf 'Gem::Specification.new do |s|\n  s.name = "rack".freeze\n  s.version = "2.0.1"\nend\n' > "$T/old/usr/lib/ruby/specifications/rack-2.0.1.gemspec"
echo '{"packages": [{"name": "phpmailer/phpmailer", "version": "v5.2.16"}]}' > "$T/old/usr/share/php/composer/installed.json"
list "$T/old" "$T/old.json"
"$bin/grype" "sbom:$T/old.json" -o json < /dev/null > "$T/known.json"
for kind in npm gem php-composer; do
    jq -e --arg kind "$kind" 'any(.matches[]; .artifact.type == $kind and .vulnerability.fix.state == "fixed")' "$T/known.json" > "$T/answer" ||
        { echo "scan-folder: nothing found against an old $kind package, so this scan is blind" >&2; exit 1; }
done
list "$folder" "$T/list.json"
jq -r '[.artifacts[].type] | group_by(.) | map("\(length) \(.[0])") | "scan-folder: looked at " + join(", ")' "$T/list.json" >&2
"$bin/grype" "sbom:$T/list.json" "$@" < /dev/null

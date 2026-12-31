#!/bin/bash
# packages.sh <name of a list in image.env> [<apt-get option>...]
# The distribution's packages, from the archive as it was at SNAPSHOT (image.env), checked against the
# archive's key. The image's own apt sources stay as they are.
# shellcheck source-path=SCRIPTDIR source=common.sh
. "$(dirname "$0")/common.sh"
# shellcheck source=/dev/null
. "$RUN/image.env"
[[ "${FAMILY:-debian}" == debian ]] || { rm -rf "$tmp"; exec bash "$RUN/packages-rpm.sh" "$1"; }
export DEBIAN_FRONTEND=noninteractive
while read -r url suites; do
    printf 'Types: deb\nURIs: %s\nSuites: %s\nComponents: %s\nCheck-Valid-Until: no\nSigned-By: %s\n\n' \
        "$url" "$suites" "$APT_COMPONENTS" "$APT_KEYRING"
done <<< "$APT_SOURCES" > "$RUN/stage.sources"
mkdir -p "$RUN/lists/partial"
apt=(apt-get -q -y -o "Dir::Etc::SourceList=$RUN/stage.sources" -o Dir::Etc::SourceParts=- -o "Dir::State::Lists=$RUN/lists" -o Acquire::Retries=5)
retry "${apt[@]}" update --error-on=any
list="${1:?usage: packages.sh <list> [<apt-get option>...]}"; shift
read -r -d '' -a packages <<< "${!list:?}" || true
retry "${apt[@]}" install "$@" "${packages[@]}"
apt-get clean

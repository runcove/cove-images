#!/bin/bash
# The distribution's packages, from the archive as it was at SNAPSHOT (image.env), checked against the
# archive's key. The image's own apt sources stay as they are.
# shellcheck source-path=SCRIPTDIR source=common.sh
. "$(dirname "$0")/common.sh"
# shellcheck source=/dev/null
. "$RUN/image.env"
export DEBIAN_FRONTEND=noninteractive
while read -r archive suites; do
    printf 'Types: deb\nURIs: https://%s/archive/%s/%s\nSuites: %s\nComponents: main\nCheck-Valid-Until: no\nSigned-By: /usr/share/keyrings/debian-archive-keyring.gpg\n\n' \
        "$SNAPSHOT_HOST" "$archive" "$SNAPSHOT" "$suites"
done <<< "$APT_SOURCES" > "$RUN/stage.sources"
mkdir -p "$RUN/lists/partial"
apt=(apt-get -q -y -o "Dir::Etc::SourceList=$RUN/stage.sources" -o Dir::Etc::SourceParts=- -o "Dir::State::Lists=$RUN/lists" -o Acquire::Retries=5)
retry "${apt[@]}" update --error-on=any
read -r -d '' -a packages <<< "$RUNTIME_PACKAGES" || true
retry "${apt[@]}" install --no-install-recommends "${packages[@]}"
apt-get clean

#!/bin/bash
# agent.sh <new folder> [<agent.env>]: get cove's guest agent and its notices as agent.env says,
# compare every file with its sha256, and put them into the folder as build.sh takes them:
# cove-agent, THIRD-PARTY-NOTICES, LICENSE, NOTICE. The agent is the one for the machine it runs on, or for
# COVE_MACHINE (x86_64 or aarch64). With one wrong or missing file there is no folder.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
to="${1:?usage: agent.sh <new folder> [<agent.env>]}"
die() { echo "agent: ERROR: $*" >&2; exit 1; }
# shellcheck source=/dev/null
. "${2:-$HERE/agent.env}"
# shellcheck source=/dev/null
. "$HERE/tools/machine.sh" "${COVE_MACHINE:-$(uname -m)}"
[[ ! -e "$to" ]] || die "$to is there already"
[[ -n "${AGENT_FOLDER:-}" || -n "${AGENT_URL:-}" ]] || die "agent.env names no published cove release yet, so there is nothing to build with"
for v in COVE_VERSION AGENT_VERSION; do [[ "${!v:-}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "agent.env has no $v, as x.y.z"; done
T="$(mktemp -d)" && [ -d "$T" ] || die "no temporary folder"
trap 'rm -rf "$T"' EXIT
mkdir "$T/files"

take() { # <name in agent.env> <file's name in the release> <name for build.sh>
    local url="$1_URL" sha="$1_SHA256"
    [[ "${!sha:-}" =~ ^[0-9a-f]{64}$ ]] || die "agent.env has no $sha"
    if [[ -n "${AGENT_FOLDER:-}" ]]; then
        (cd "$HERE/.." && cat -- "$AGENT_FOLDER/$2") > "$T/files/$3" || die "$2 is not in $AGENT_FOLDER"
    else
        [[ "${!url:-}" == https://* ]] || die "agent.env has no $url that starts with https://"
        curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 -o "$T/files/$3" "${!url}" || die "$2 could not be downloaded"
    fi
    echo "${!sha}  $T/files/$3" | sha256sum -c --status - || die "$2 does not have the checksum in agent.env"
}
take "$AGENT_SUM" "$AGENT_FILE" cove-agent
take THIRD_PARTY_NOTICES THIRD-PARTY-NOTICES THIRD-PARTY-NOTICES
take LICENSE LICENSE LICENSE
take NOTICE NOTICE NOTICE
chmod 0755 "$T/files" "$T/files/cove-agent"
mv "$T/files" "$to"
echo "agent: cove-agent $AGENT_VERSION of cove $COVE_VERSION and its notices, checksums as in agent.env, for $ARCH"

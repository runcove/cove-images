#!/bin/bash
# check-public.sh [<file with private words>]: refuse a file, a commit message or a past version of
# a file that names something internal, or holds a key.
#
# Checked in every commit of every branch and tag, in their messages, authors, committers and
# taggers, in the names of branches and tags, and in the files as they are now: private and
# shared addresses, internal host names, e-mail addresses, chat links, private keys,
# tokens, SSH public keys, and files named like a key. The words of the optional file (one
# extended regular expression per line, any case) are private themselves, so they are not in this
# repository: without the file, the last line says that they were not checked. A line
# "public-author: Name <address>" in it is no word: this one identity may commit, although a word fits it.
# The four files of cove's guest agent in cove-agent/ are those of a cove release and are read there, not
# here: a program holds such words as "PRIVATE KEY", and its notices hold addresses. They are skipped only
# while that folder holds just them, each with its checksum in shared/agent.env. Any other file
# that was ever in that folder is read. A branch for arm64 has a fifth, the same release's program for arm64: it is skipped
# only while every version of it, in any branch, has the checksum below.
# What is refused is named by its kind and its place only, never by its text: the log of this check may be public.
set -euo pipefail
cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
words="${1:-}"
[[ -z "$words" || -s "$words" ]] || { echo "check-public: $words is missing or empty" >&2; exit 2; }
T="$(mktemp -d)" && [ -d "$T" ] || exit 2
trap 'rm -rf "$T"' EXIT
bad=0

agent=cove-agent/cove-agent-x86_64-unknown-linux-musl
agent_files=(cove-agent/{LICENSE,NOTICE,THIRD-PARTY-NOTICES} "$agent")
released() { # are the files in cove-agent/ just the four that agent.env names?
    [[ -s shared/agent.env ]] || return 1
    [[ "$(git ls-files --cached --others cove-agent | LC_ALL=C sort)" == "$(printf '%s\n' "${agent_files[@]}")" ]] || return 1
    (   # shellcheck source=/dev/null
        . shared/agent.env
        printf '%s  %s\n' "$LICENSE_SHA256" cove-agent/LICENSE "$NOTICE_SHA256" cove-agent/NOTICE \
            "$THIRD_PARTY_NOTICES_SHA256" cove-agent/THIRD-PARTY-NOTICES "$AGENT_SHA256" "$agent" | sha256sum -c --strict --status - )
}
arm64=cove-agent/cove-agent-aarch64-unknown-linux-musl arm64_sha256=7a330a24138cf15343a4849922819aaf306349276f7f7e309cd7c3b4014acb70
arm64_released() {
    local blob
    while read -r blob; do
        [[ "$(git cat-file blob "$blob" | sha256sum)" == "$arm64_sha256  -" ]] || return 1
    done < <(git log -m --format= --raw --no-abbrev HEAD --all -- "$arm64" 2>/dev/null | awk '$4 !~ /^0+$/ { print $4 }' | sort -u)
}
paths=(.) skip=""
if released; then
    ! arm64_released || agent_files+=("$arm64")
    paths+=(':(exclude)cove-agent') skip="$(printf ' b/%s ' "${agent_files[@]}")"
fi

# Lines as "place: text": the files now, every line any commit added, and the messages.
git ls-files -z --cached --others --exclude-standard -- "${paths[@]}" | xargs -0 grep -aHn '' > "$T/all"
if git rev-parse -q --verify HEAD > /dev/null; then
    { git log --format='%h author: %an <%ae>%n%h committer: %cn <%ce>' HEAD --all
      git for-each-ref --format='%(if)%(taggername)%(then)%(refname:short) tagger: %(taggername) %(taggeremail)%(end)' refs/tags | sed '/^$/d'
    } | sort -u -k2 > "$T/people"
    cat "$T/people" >> "$T/all"
    git for-each-ref --format='ref %(refname)' >> "$T/all"
    git for-each-ref --format='%(contents)' refs/tags | sed 's/^/a tag: message: /' >> "$T/all"
    git log -p -m --no-color --no-ext-diff --text --format='commit %H%n+message: %B' HEAD --all \
        | awk -v skip="$skip" '/^commit [0-9a-f]+$/ { c = substr($2, 1, 12); m = 1; f = "message"; next } /^diff --git / { m = 0; f = $4; next }
               skip != "" && !m && index(skip, " " f " ") { next }
               m || /^\+/ { print c " " f ": " $0 }' >> "$T/all"
fi

# The place alone, of a line "place: text". The name of a branch or tag is text too.
place() {
    sed -E -e 's/^ref .*/the name of a branch or tag/;t' -e 's/^a tag: message: .*/the message of a tag/;t' -e 's/^([0-9a-f]{7,40}) (author|committer): .*/commit \1: \2/;t' \
        -e 's/^.* tagger: .*/the tagger of a tag/;t' -e 's/^([0-9a-f]{12}) message: .*/commit \1: message/;t' -e 's/^([0-9a-f]{12}) b\/([^:]*): .*/commit \1: \2/;t' \
        -e 's/^([^:]*:[0-9]+):.*/\1/;t' -e 's/.*/a place this check cannot name/' | sort -u | head -5
}
refuse() { # <what> <pattern> [<what is allowed>]
    local found
    found="$(grep -aiP -- "$2" "$T/all" | { if [[ -n "${3:-}" ]]; then grep -avP -- "$3"; else cat; fi; } | place)" || true
    [[ -z "$found" ]] || { echo "check-public: REFUSED: $1"; sed 's/^/    /' <<< "$found"; bad=1; }
}
# The tests of the build record hold made-up addresses and names, which it must refuse.
MADE_UP='^[^:]*tests/test-build-record\.py'
B='(?<![0-9.])' E='(?![0-9.]*[0-9])'
# Everybody who commits has an e-mail address.
PEOPLE='^\S+ (author|committer|tagger): '
# 127.0.0.0/8 is every machine's own. A version such as 10.5.2 has three numbers, not four.
refuse 'a private address' "$B(10\\.[0-9]{1,3}|192\\.168|172\\.(1[6-9]|2[0-9]|3[01])|169\\.254|100\\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7]))(\\.[0-9]{1,3}){2}$E" "$MADE_UP|such as 10\\.0\\.0\\.1"
refuse 'a private address' '(?<![0-9a-f:])f[cd][0-9a-f]{2}:[0-9a-f:]+' "$MADE_UP"
refuse 'an internal host name' '[a-z0-9-]+\.(internal|lan|corp|intranet|ts\.net|home\.arpa)(?![a-z0-9(|\\])' "$MADE_UP"
refuse 'an e-mail address' '[a-z0-9._+-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.(?!service|socket)[a-z]{2,}(?![a-z0-9.(])' "$MADE_UP|source@runcove\\.dev|@openssh\\.com|@([a-z0-9-]+\\.)*example\\.com(?![a-z0-9.-])|$PEOPLE"
refuse 'a chat link' '[a-z0-9-]+\.slack\.com|/archives/C[A-Z0-9]{8,}'
refuse 'a private key' '-----BEGIN [A-Z ]*PRIVATE KEY'
refuse 'an SSH public key' '(ssh-(rsa|ed25519)|ecdsa-sha2-nistp[0-9]+) AAAA[A-Za-z0-9+/]{20,}'
refuse 'a token' '\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|glpat-[A-Za-z0-9_-]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|sk-ant-[A-Za-z0-9-]{20,}|hvs\.[A-Za-z0-9]{20,})'
if [[ -n "$words" ]]; then
    public="$(sed -n 's/^public-author: //p' "$words")"
    PUBLIC="$public" awk '{ who = $0; sub(/^[^ ]+ (author|committer|tagger): /, "", who) } who == $0 || ENVIRON["PUBLIC"] == "" || who != ENVIRON["PUBLIC"]' \
        "$T/all" > "$T/rest"
    mv "$T/rest" "$T/all"
    while IFS= read -r word; do
        [[ -z "$word" || "$word" == \#* || "$word" == public-author:* ]] || refuse 'a private word (see the list, line '"$(grep -nxF -- "$word" "$words" | head -1 | cut -d: -f1)"')' "$word"
    done < "$words"
fi
names="$({ git ls-files --cached --others --exclude-standard; git log -m --format= --name-only HEAD --all 2>/dev/null || true; } | sort -u \
    | grep -iE '(^|/)(authorized_keys2?|known_hosts|id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|ssh_host_[^/]*|\.env|\.netrc|[^/]*\.(pem|key|p12|pfx|kdbx|age))$')" || true
[[ -z "$names" ]] || { echo "check-public: REFUSED: a file named like a key"; echo "$names"; bad=1; }
[[ "$bad" == 0 ]] || exit 1
echo "check-public: ok$([[ -n "$words" ]] || echo ', but no list of private words was given: names were not checked')"

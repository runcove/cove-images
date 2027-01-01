#!/bin/bash
# The coding agents that may be in the image, each at the version that ../../pins/agents names, and the first-call commands for the others.
# Nothing of npm's install scripts runs. What npm signed = what the lock file says = what is installed: `pins.py signed` checks the first, on
# each name, version and checksum, npm the checksums, and `pins.py installed` the whole second one. `npm audit signatures` asks the registry
# about a version, NOT about the installed file; it also knows when a version came out, and whether its key was still in use then.
# shellcheck source-path=SCRIPTDIR source=../files/common.sh
. "$(dirname "$0")/common.sh"
# shellcheck source=signatures.sh
. "$RUN/signatures.sh"
export HOME="$tmp/home" MISE_DATA_DIR=/usr/local/share/mise MISE_GLOBAL_CONFIG_FILE=/etc/mise/config.toml
PATH="/usr/local/share/mise/shims:$PATH"
A=/opt/cove/agents doc=/usr/share/doc/cove-agents lib=/usr/local/libexec/cove; mkdir -p "$HOME" "$A/npm" "$doc" "$lib"
cp -r "$RUN/licences/." "$doc/"

# Codex, Gemini CLI, pi
python3 -I "$RUN/pins.py" signed "$PINS/agents"
cp "$PINS"/agents/package{,-lock}.json "$A/npm/"
(cd "$A/npm" && retry npm ci --ignore-scripts --no-fund --no-audit --omit=dev)
python3 -I "$RUN/pins.py" installed "$PINS/agents" "$A/npm" "$CPU" # before anything uses it
(cd "$A/npm" && retry npm audit signatures --omit=dev)
one() { [[ $# = 1 && -x "$1" ]] || { echo "expected one program: $*" >&2; exit 1; }; echo "$1"; }
m="$A/npm/node_modules"
mapfile -t codex < <(find "$m" -path "*/vendor/$CPU-*/bin/codex" -type f)
ln -sfn "$(one "${codex[@]}")" /usr/local/bin/codex
for p in gemini pi; do
    # shellcheck disable=SC2016
    printf '#!/bin/sh\nexec /usr/local/share/mise/shims/node %s "$@"\n' "$(readlink -e "$m/.bin/$p")" > "/usr/local/bin/$p"
    chmod 755 "/usr/local/bin/$p"
done

# Goose, agent-desktop, agent-browser
pinned() { python3 -I "$RUN/pins.py" file "$PINS/agents" "$1" "${2:-$CPU}"; } # its version, address and checksum
pin="$(pinned goose)"; read -r version url sum <<< "$pin"; fetch "$url" "$sum" "$tmp/goose"
built_by "$tmp/goose" goose aaif-goose/goose "refs/tags/v$version"
mkdir "$tmp/g"; tar -xjf "$tmp/goose" -C "$tmp/g" --no-same-owner ./goose
install -m 0755 "$tmp/g/goose" /usr/local/bin/goose
pin="$(pinned agent-desktop)"; read -r _ url sum <<< "$pin"; fetch "$url" "$sum" "$tmp/desktop"
built_by "$tmp/desktop" agent-desktop vercel-labs/agent-desktop refs/heads/main
mkdir -p /usr/local/lib/agent-desktop "$tmp/b" /usr/local/lib/agent-browser
tar -xzf "$tmp/desktop" -C /usr/local/lib/agent-desktop --no-same-owner agent-desktop agent-desktop-linux-clipboard-owner
# agent-browser is two packages of npm's: the program for this processor type, and one with its skills and licences. The program looks for
# the skills in the folders above its own. What else is in them (npm's starter, its scripts) is left out.
from_npm() { # <file> <address> <npm's checksum, a SHA-512>
    retry curl -fsSL --proto =https -o "$1" "$2"
    [[ "$(openssl dgst -sha512 -binary "$1" | base64 -w0)" = "$3" ]] || { echo "$2 is not the pinned file" >&2; exit 1; }
}
pin="$(pinned agent-browser)"; read -r _ url sum <<< "$pin"; from_npm "$tmp/browser" "$url" "$sum"
built_by "$tmp/browser" "cli-linux-$X64-gnu" vercel-labs/agent-browser refs/heads/main
pin="$(pinned agent-browser both)"; read -r _ url sum <<< "$pin"; from_npm "$tmp/skills" "$url" "$sum"
built_by "$tmp/skills" agent-browser vercel-labs/agent-browser refs/heads/main
tar -xzf "$tmp/browser" -C "$tmp/b" --no-same-owner package/bin/agent-browser
install -D -m 0755 "$tmp/b/package/bin/agent-browser" /usr/local/lib/agent-browser/bin/agent-browser
tar -xzf "$tmp/skills" -C /usr/local/lib/agent-browser --strip-components=1 --no-same-owner \
    package/LICENSE package/README.md package/package.json package/skill-data package/skills package/cli/src/native/a11y
# The browser never runs as root, and other users drive the desktop only when they are in this group.
useradd --system --user-group --no-create-home --home-dir /var/lib/cove-browser --shell /usr/sbin/nologin cove-browser
install -d -m 0700 -o cove-browser -g cove-browser /var/lib/cove-browser
groupadd --system cove-desktop-users
install -m 0755 "$RUN/browser-run" "$RUN/desktop-carry" "$RUN/desktop-step-in" "$lib/"
install -m 0755 "$RUN/agent-browser" "$RUN/agent-desktop" /usr/local/bin/
visudo -cqf "$RUN/sudoers"; install -m 0440 "$RUN/sudoers" /etc/sudoers.d/cove-desktop-users

# The first-call commands
F=$lib/first-call; mkdir -p "$F/pins"
install -m 0755 "$RUN/first-call/first-call" "$F/first-call"
python3 -I "$RUN/pins.py" fill "$PINS/agents" "$CPU" "$RUN/first-call" "$F/pins"; chmod 0644 "$F"/pins/*.env
for k in claude:31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE firefox:14F26682D0916CDD81E37B6D61B7B526D98F0353; do
    g="$tmp/gpg-${k%%:*}"; mkdir -m 700 "$g"
    gpg --homedir "$g" --batch -q --import "$RUN/first-call/${k%%:*}.asc"
    gpg --homedir "$g" --batch --export "${k#*:}" > "$F/pins/${k%%:*}.gpg"; gpgconf --homedir "$g" --kill all
    [[ -s "$F/pins/${k%%:*}.gpg" ]] || { echo "the key of ${k%%:*} is not the expected one" >&2; exit 1; }
done
crush_signed "$F/pins/crush.env"
for f in "$F"/pins/*.env; do n="$(basename "$f" .env)"; [[ ! -e "/usr/local/bin/$n" ]]; ln -s "$F/first-call" "/usr/local/bin/$n"; done
ln -s "$F/first-call" /usr/local/bin/first-call
# Claude Code is in the image, as its maker publishes it: first-call fetches it here as it fetches the others later,
# with the same checksum and signature, to the place for every user. The command stays the same link.
# Later root brings it up to date with first-call --renew claude.
"$F/first-call" --get claude; rm /opt/cove/first-call/claude/lock
install -m 0644 "$RUN/first-call/cove-first-call.service" /etc/systemd/system/ # not switched on
# The desktop's menu entry "Web Browser" asks for x-www-browser. Any browser's package has a higher number and wins.
update-alternatives --install /usr/bin/x-www-browser x-www-browser /usr/local/bin/firefox 5
if grep -qx 'ID=ubuntu' /etc/os-release; then # which limits user namespaces; first-call says the rest
    install -m 0644 "$RUN/first-call/apparmor" /etc/apparmor.d/cove-first-call
    if [[ ! -e /etc/apparmor.d/abi/5.0 ]]; then # Ubuntu 24.04: AppArmor 4, whose own profiles for browsers look like this
        sed -i -e 's|<abi/5\.0>|<abi/4.0>|' -e '/@{exec_path} mr,/d' /etc/apparmor.d/cove-first-call
    fi
    apparmor_parser --skip-kernel-load --skip-cache --debug /etc/apparmor.d/cove-first-call > /dev/null
    c="$F/first-call --get"
    echo "ALL ALL=(root) NOPASSWD: $c chromium, $c chromium-headless-shell, $c firefox" > "$tmp/sudo"
    visudo -cqf "$tmp/sudo"; install -m 0440 "$tmp/sudo" /etc/sudoers.d/cove-first-call
fi

# No agent updates itself: a new image brings the new one, or its address.
mkdir -p /etc/codex /etc/opencode
echo 'check_for_update_on_startup = false' > /etc/codex/managed_config.toml
# shellcheck disable=SC2016 # a name, not a variable
echo '{"$schema":"https://opencode.ai/config.json","autoupdate":false}' > /etc/opencode/opencode.json

# The licence texts of the parts: each npm package's own, and a file with those of the libraries that are
# built into the programs or whose package has none (../../agent-libraries.py wrote it).
libraries="$PINS/agents/libraries.txt.xz"; [[ "$CPU" != aarch64 ]] || libraries="$PINS/agents/arm64/libraries.txt.xz"
install -m 0644 "$libraries" "$doc/libraries.txt.xz"
python3 -I "$RUN/parts.py" "$m" "$doc" > "$doc/parts.tsv"
python3 -I "$RUN/pins.py" versions "$PINS/agents" > "$doc/versions.txt"
chown -R -h root:root "$A" "$doc" /usr/local/lib/agent-browser /usr/local/lib/agent-desktop
find "$A" ! -type l -perm /022 -exec chmod go-w {} +
bash "$RUN/check.sh"

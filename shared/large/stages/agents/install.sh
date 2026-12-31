#!/bin/bash
# The coding agents that may be in the image, each at its pinned version, and the first-call commands for the others.
# Nothing of npm's install scripts runs. npm checks each package against package-lock.json.
# shellcheck source-path=SCRIPTDIR source=../files/common.sh
. "$(dirname "$0")/common.sh"
export HOME="$tmp/home" MISE_DATA_DIR=/usr/local/share/mise MISE_GLOBAL_CONFIG_FILE=/etc/mise/config.toml
PATH="/usr/local/share/mise/shims:$PATH"
A=/opt/cove/agents doc=/usr/share/doc/cove-agents lib=/usr/local/libexec/cove; mkdir -p "$HOME" "$A/npm" "$doc" "$lib"
cp -r "$RUN/licences/." "$doc/"

# Codex, Gemini CLI, pi
cp "$PINS"/agents/package{,-lock}.json "$A/npm/"
(cd "$A/npm" && retry npm ci --ignore-scripts --no-fund --no-audit --omit=dev)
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
[[ "$CPU" = aarch64 ]] || fetch https://github.com/aaif-goose/goose/releases/download/v1.61.1/goose-x86_64-unknown-linux-gnu.tar.bz2 \
    34cd9a484a15564d3f462843359d24e4964ae328be3625024003d29f318e586c "$tmp/goose"
[[ "$CPU" = x86_64 ]] || fetch https://github.com/aaif-goose/goose/releases/download/v1.61.1/goose-aarch64-unknown-linux-gnu.tar.bz2 \
    57a5480c7d71c49fb1e1153bb24f08511c2b58cb467babd7659b7020967a4067 "$tmp/goose"
mkdir "$tmp/g"; tar -xjf "$tmp/goose" -C "$tmp/g" --no-same-owner ./goose
install -m 0755 "$tmp/g/goose" /usr/local/bin/goose
[[ "$CPU" = aarch64 ]] || fetch https://github.com/vercel-labs/agent-desktop/releases/download/v1.2.0/agent-desktop-v1.2.0-x86_64-unknown-linux-gnu.tar.gz \
    591ae7f4a38479dc045df97e27447c0c8b530441730ab6b990e27c813162af44 "$tmp/desktop"
[[ "$CPU" = x86_64 ]] || fetch https://github.com/vercel-labs/agent-desktop/releases/download/v1.2.0/agent-desktop-v1.2.0-aarch64-unknown-linux-gnu.tar.gz \
    68e8ebbb4f80e44485d2f1cf972943a38ee43108e2e0ce56bdfa641fd1599f68 "$tmp/desktop"
mkdir -p /usr/local/lib/agent-desktop/1.2.0 "$tmp/b" /usr/local/lib/agent-browser/0.41.1
tar -xzf "$tmp/desktop" -C /usr/local/lib/agent-desktop/1.2.0 --no-same-owner agent-desktop agent-desktop-linux-clipboard-owner
retry curl -fsSL --proto =https -o "$tmp/browser" https://registry.npmjs.org/agent-browser/-/agent-browser-0.41.1.tgz
[[ "$(openssl dgst -sha512 -binary "$tmp/browser" | base64 -w0)" = "9DhCeIhcpxu3Mj+f25Bolk6N+BT5SpOttRSZw0Ytz5MZ8zpKeVp2bv9Zxo1gajlvZE3l//rOoiRdq+qTYHBg1Q==" ]] \
    || { echo "agent-browser is not the pinned file" >&2; exit 1; }
tar -xzf "$tmp/browser" -C "$tmp/b" --no-same-owner
cp -r "$tmp/b/package/." /usr/local/lib/agent-browser/0.41.1/
find /usr/local/lib/agent-browser/0.41.1/bin -type f ! -name "agent-browser-linux-$X64" -delete
chmod 755 "/usr/local/lib/agent-browser/0.41.1/bin/agent-browser-linux-$X64"
ln -s "agent-browser-linux-$X64" /usr/local/lib/agent-browser/0.41.1/bin/agent-browser
# The browser never runs as root, and other users drive the desktop only when they are in this group.
useradd --system --user-group --no-create-home --home-dir /var/lib/cove-browser --shell /usr/sbin/nologin cove-browser
install -d -m 0700 -o cove-browser -g cove-browser /var/lib/cove-browser
groupadd --system cove-desktop-users
install -m 0755 "$RUN/browser-run" "$RUN/desktop-carry" "$RUN/desktop-step-in" "$lib/"
install -m 0755 "$RUN/agent-browser" "$RUN/agent-desktop" /usr/local/bin/
visudo -cqf "$RUN/sudoers"; install -m 0440 "$RUN/sudoers" /etc/sudoers.d/cove-desktop-users

# The first-call commands
F=$lib/first-call; mkdir -p "$F/pins"
install -m 0755 "$RUN/first-call/first-call" "$F/first-call"; install -m 0644 "$RUN"/first-call/*.env "$F/pins/"
# For arm64 each pin ends with what differs there: another file of the same version.
if [[ "$CPU" = aarch64 ]]; then
    for f in "$RUN"/first-call/arm64/*.env; do cat "$f" >> "$F/pins/${f##*/}"; done
fi
for k in claude:31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE firefox:14F26682D0916CDD81E37B6D61B7B526D98F0353; do
    g="$tmp/gpg-${k%%:*}"; mkdir -m 700 "$g"
    gpg --homedir "$g" --batch -q --import "$RUN/first-call/${k%%:*}.asc"
    gpg --homedir "$g" --batch --export "${k#*:}" > "$F/pins/${k%%:*}.gpg"; gpgconf --homedir "$g" --kill all
    [[ -s "$F/pins/${k%%:*}.gpg" ]] || { echo "the key of ${k%%:*} is not the expected one" >&2; exit 1; }
done
bash "$RUN/crush-signature.sh" "$F/pins/crush.env"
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
chown -R -h root:root "$A" "$doc" /usr/local/lib/agent-browser /usr/local/lib/agent-desktop
find "$A" ! -type l -perm /022 -exec chmod go-w {} +
bash "$RUN/check.sh"

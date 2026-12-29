#!/bin/bash
# The coding agents that may be passed on, each at its pinned version, and the first-call commands for the others.
# Nothing of npm's install scripts runs. npm checks each package against package-lock.json, uv against aider.txt.
# shellcheck source-path=SCRIPTDIR source=../files/common.sh
. "$(dirname "$0")/common.sh"
export HOME="$tmp/home" MISE_DATA_DIR=/usr/local/share/mise MISE_GLOBAL_CONFIG_FILE=/etc/mise/config.toml
PATH="/usr/local/share/mise/shims:$PATH"
A=/opt/cove/agents doc=/usr/share/doc/cove-agents lib=/usr/local/libexec/cove; mkdir -p "$HOME" "$A/npm" "$doc" "$lib"
cp -r "$RUN/licences/." "$doc/"

# Codex, Gemini CLI, OpenCode, pi
cp "$PINS"/agents/package{,-lock}.json "$A/npm/"
(cd "$A/npm" && retry npm ci --ignore-scripts --no-fund --no-audit --omit=dev)
one() { [[ $# = 1 && -x "$1" ]] || { echo "expected one program: $*" >&2; exit 1; }; echo "$1"; }
m="$A/npm/node_modules"
mapfile -t codex < <(find "$m" -path '*/vendor/x86_64-*/bin/codex' -type f)
ln -sfn "$(one "${codex[@]}")" /usr/local/bin/codex
# The build without AVX2 runs on every processor. The others go.
ln -sfn "$(one "$m/opencode-linux-x64-baseline/bin/opencode")" /usr/local/bin/opencode
for d in "$m"/opencode-linux-*; do [[ "$d" = */opencode-linux-x64-baseline ]] || rm -rf "$d"; done
for p in gemini pi; do
    # shellcheck disable=SC2016
    printf '#!/bin/sh\nexec /usr/local/share/mise/shims/node %s "$@"\n' "$(readlink -e "$m/.bin/$p")" > "/usr/local/bin/$p"
    chmod 755 "/usr/local/bin/$p"
done

# Aider
export UV_PYTHON_INSTALL_DIR=/opt/cove/uv/python UV_CACHE_DIR="$tmp/uv" UV_LINK_MODE=copy
retry uv venv -q --managed-python --python 3.12 "$A/aider"
retry uv pip install -q --python "$A/aider/bin/python" --require-hashes --only-binary :all: --no-deps -r "$PINS/agents/aider.txt"
ln -sfn "$A/aider/bin/aider" /usr/local/bin/aider

# Goose, agent-desktop, agent-browser
fetch https://github.com/aaif-goose/goose/releases/download/v1.61.1/goose-x86_64-unknown-linux-gnu.tar.bz2 \
    34cd9a484a15564d3f462843359d24e4964ae328be3625024003d29f318e586c "$tmp/goose"
mkdir "$tmp/g"; tar -xjf "$tmp/goose" -C "$tmp/g" --no-same-owner ./goose
install -m 0755 "$tmp/g/goose" /usr/local/bin/goose
fetch https://github.com/vercel-labs/agent-desktop/releases/download/v1.2.0/agent-desktop-v1.2.0-x86_64-unknown-linux-gnu.tar.gz \
    591ae7f4a38479dc045df97e27447c0c8b530441730ab6b990e27c813162af44 "$tmp/desktop"
mkdir -p /usr/local/lib/agent-desktop/1.2.0 "$tmp/b" /usr/local/lib/agent-browser/0.41.1
tar -xzf "$tmp/desktop" -C /usr/local/lib/agent-desktop/1.2.0 --no-same-owner agent-desktop agent-desktop-linux-clipboard-owner
retry curl -fsSL --proto =https -o "$tmp/browser" https://registry.npmjs.org/agent-browser/-/agent-browser-0.41.1.tgz
[[ "$(openssl dgst -sha512 -binary "$tmp/browser" | base64 -w0)" = "9DhCeIhcpxu3Mj+f25Bolk6N+BT5SpOttRSZw0Ytz5MZ8zpKeVp2bv9Zxo1gajlvZE3l//rOoiRdq+qTYHBg1Q==" ]] \
    || { echo "agent-browser is not the pinned file" >&2; exit 1; }
tar -xzf "$tmp/browser" -C "$tmp/b" --no-same-owner
cp -r "$tmp/b/package/." /usr/local/lib/agent-browser/0.41.1/
find /usr/local/lib/agent-browser/0.41.1/bin -type f ! -name agent-browser-linux-x64 -delete
chmod 755 /usr/local/lib/agent-browser/0.41.1/bin/agent-browser-linux-x64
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
for k in claude:31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE firefox:14F26682D0916CDD81E37B6D61B7B526D98F0353; do
    g="$tmp/gpg-${k%%:*}"; mkdir -m 700 "$g"
    gpg --homedir "$g" --batch -q --import "$RUN/first-call/${k%%:*}.asc"
    gpg --homedir "$g" --batch --export "${k#*:}" > "$F/pins/${k%%:*}.gpg"; gpgconf --homedir "$g" --kill all
    [[ -s "$F/pins/${k%%:*}.gpg" ]] || { echo "the key of ${k%%:*} is not the expected one" >&2; exit 1; }
done
bash "$RUN/crush-signature.sh" "$F/pins/crush.env"
for f in "$F"/pins/*.env; do n="$(basename "$f" .env)"; [[ ! -e "/usr/local/bin/$n" ]]; ln -s "$F/first-call" "/usr/local/bin/$n"; done
ln -s "$F/first-call" /usr/local/bin/first-call
install -m 0644 "$RUN/first-call/cove-first-call.service" /etc/systemd/system/ # not switched on
# The desktop's menu entry "Web Browser" asks for x-www-browser. Any browser's package has a higher number and wins.
update-alternatives --install /usr/bin/x-www-browser x-www-browser /usr/local/bin/firefox 5
if grep -qx 'ID=ubuntu' /etc/os-release; then # which limits user namespaces; first-call says the rest
    install -m 0644 "$RUN/first-call/apparmor" /etc/apparmor.d/cove-first-call
    apparmor_parser --skip-kernel-load --skip-cache --debug /etc/apparmor.d/cove-first-call > /dev/null
    c="$F/first-call --get"
    echo "ALL ALL=(root) NOPASSWD: $c chromium, $c chromium-headless-shell, $c firefox" > "$tmp/sudo"
    visudo -cqf "$tmp/sudo"; install -m 0440 "$tmp/sudo" /etc/sudoers.d/cove-first-call
fi

# No agent in the image updates itself: a new image brings the new one.
mkdir -p /etc/codex /etc/opencode
echo 'check_for_update_on_startup = false' > /etc/codex/managed_config.toml
# shellcheck disable=SC2016 # a name, not a variable
echo '{"$schema":"https://opencode.ai/config.json","autoupdate":false}' > /etc/opencode/opencode.json
echo AIDER_CHECK_UPDATE=false >> /etc/environment

# The licence texts of the parts: each npm and Python package's own, and a file with those of the libraries that are
# built into the programs or whose package has none (../../agent-libraries.py wrote it).
install -m 0644 "$PINS/agents/libraries.txt.xz" "$doc/libraries.txt.xz"
python3 -I "$RUN/parts.py" "$m" "$A"/aider/lib/python*/site-packages "$doc" > "$doc/parts.tsv"
chown -R -h root:root "$A" "$doc" /usr/local/lib/agent-browser /usr/local/lib/agent-desktop
find "$A" ! -type l -perm /022 -exec chmod go-w {} +
bash "$RUN/check.sh"

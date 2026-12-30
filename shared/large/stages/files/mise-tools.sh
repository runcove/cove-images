#!/bin/bash
# The tools in mise.toml, added to the image's own list for mise. The lock is there for these installs only: with
# it, mise takes the pinned address and checksum or fails. A VM's own `mise upgrade` works as usual.
# shellcheck source-path=SCRIPTDIR source=common.sh
. "$(dirname "$0")/common.sh"
export HOME=/root MISE_YES=1 MISE_DATA_DIR=/usr/local/share/mise MISE_GLOBAL_CONFIG_FILE=/etc/mise/config.toml MISE_LOCKFILE=1 MISE_LOCKED=1
tools="$(sed -n '/^\[tools\]/,/^\[settings/{/ = /p}' "$RUN/mise.toml")"
printf '%s\n' "$tools" > "$tmp/tools"
sed -i "/^\[tools\]/r $tmp/tools" "$MISE_GLOBAL_CONFIG_FILE"
install -m 0644 "$PINS/mise.lock" /etc/mise/mise.lock
while read -r tool _; do
    retry mise install "$tool" --yes
    # mise's exit code is not reliable: the tool must be listed, and not as missing.
    mise ls 2> /dev/null | awk -v n="$tool" '$1 == n { s = 1; if (/\(missing\)/) m = 1 } END { exit !(s && !m) }' \
        || { echo "mise did not install $tool" >&2; mise ls >&2; exit 1; }
done < "$tmp/tools"
mise reshim
rm /etc/mise/mise.lock
# mise's Python brings its own pip; an older one can't read the cooldown in /etc/pip.conf.
unset MISE_LOCKFILE MISE_LOCKED
PIP_CONFIG_FILE=/dev/null retry mise exec python -- python -m pip install -q --require-hashes --no-deps --only-binary :all: \
    --ignore-installed --root-user-action=ignore -r "$PINS/pip.txt"
chmod -R a+rX,go-w "$MISE_DATA_DIR"
rm -rf /root/.cache

#!/bin/bash
# keyring with a plain file as its store, for every user: uv and pip ask it for logins of package indexes, and a VM
# has no desktop keyring. From checked wheels, offline, so a package without a pin fails here.
# shellcheck source-path=SCRIPTDIR source=common.sh
. "$(dirname "$0")/common.sh"
export HOME=/root UV_TOOL_DIR=/opt/cove/uv/tools UV_TOOL_BIN_DIR=/usr/local/bin UV_PYTHON_INSTALL_DIR=/opt/cove/uv/python
PIP_CONFIG_FILE=/dev/null retry /usr/bin/python3 -m pip download -q --require-hashes --no-deps --only-binary :all: --python-version 3.12 \
    -d "$tmp/wheels" -r "$PINS/keyring.txt"
uv tool install -q --offline --no-index --find-links "$tmp/wheels" --python 3.12 keyring --with keyrings.alt
# The receipt must be the one an install from the index leaves, so that `uv tool upgrade` works.
receipt="$UV_TOOL_DIR/keyring/uv-receipt.toml"
sed -i -e '/^no-index = /d' -e '/^find-links = /d' "$receipt"
! grep -q -e "$tmp" -e no-index "$receipt" || { echo "keyring: its receipt names the build's folder" >&2; cat "$receipt" >&2; exit 1; }
chmod -R a+rX,go-w /opt/cove/uv
rm -rf /root/.cache
printf '%s\n' 'export PYTHON_KEYRING_BACKEND=keyrings.alt.file.PlaintextKeyring' 'export UV_KEYRING_PROVIDER=subprocess' \
    'export PIP_KEYRING_PROVIDER=subprocess' > /etc/profile.d/keyring-backend.sh

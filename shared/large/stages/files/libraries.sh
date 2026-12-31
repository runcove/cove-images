#!/bin/bash
# The licence texts of mise's tools, Rust and the libraries in them, for this processor type (../../libraries.py wrote them).
# shellcheck source-path=SCRIPTDIR source=common.sh
. "$(dirname "$0")/common.sh"
install -D -m 0644 "$OWN/libraries.txt.xz" /usr/share/doc/cove-tools/large-libraries.txt.xz

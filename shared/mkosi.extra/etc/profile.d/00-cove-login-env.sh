# shellcheck shell=sh
# Cove: source runtime login-shell secrets injected by cove-agent (@login env sink).
# The file lives on tmpfs (/run) — no secret ever touches the canonical disk.
[ -r /run/cove/login-env.sh ] && . /run/cove/login-env.sh

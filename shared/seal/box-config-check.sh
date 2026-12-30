#!/bin/sh
# box-config-check.sh: the image's network configuration names nothing of whoever built it.
# Exit 0: all of it holds. Exit 1: a line per file that is wrong (never a secret). Exit 2: set
# up wrong.
#
#   - /etc/resolv.conf is an empty regular file: a box ships no resolver address (cove-agent
#     writes each VM's at run time), as the Mac box's seal does;
#   - no apt source names a host outside the distro's and the tools' public ones (PUBLIC_HOSTS
#     below), and no apt option sets a proxy;
#   - the same for dnf's sources and options;
#   - no pip, uv, npm, pnpm, yarn, bun, cargo, mise or docker config, in /etc, /root, /etc/skel or
#     a home, names a URL on a host outside PUBLIC_HOSTS, sets a proxy, or names a registry mirror;
#   - no proxy variable (http_proxy, https_proxy, ftp_proxy, all_proxy, any case) is set in /etc,
#     in /root or in /etc/skel's shell and fetch-tool startup files.
# Limits: only the files above are read, so a setting in another place (a unit's command line,
# a tool's own default file) is not found; a host is the text between :// and the next / : or space.
#
# COVE_BOX_ROOT is put before every path, and only with COVE_SEAL_TEST=1: mkosi.finalize uses it.
set -eu

# The hosts an apt source or a tool's configuration may name. APT_HOSTS comes from the image's image.env.
PUBLIC_HOSTS=" ${APT_HOSTS:?} registry.npmjs.org registry.yarnpkg.com pypi.org files.pythonhosted.org crates.io index.crates.io static.crates.io "

R=${COVE_BOX_ROOT:-}
[ -z "$R" ] || [ "${COVE_SEAL_TEST:-}" = 1 ] || { echo "box-config-check: COVE_BOX_ROOT is set without COVE_SEAL_TEST=1; this image must not ship" >&2; exit 2; }
R=${R%/}

RC=0
fail() { echo "box-config-check: FAIL $*"; RC=1; }

# /etc/resolv.conf: an empty regular file, not a link and not absent.
if [ -L "$R/etc/resolv.conf" ] || [ ! -f "$R/etc/resolv.conf" ]; then
  fail "/etc/resolv.conf is not a regular file; a box ships it empty"
elif [ -s "$R/etc/resolv.conf" ]; then
  fail "/etc/resolv.conf is not empty; a box ships no resolver address"
fi

# The hosts a file's URLs name, one per line, comments skipped.
hosts_in() { # <file>
  grep -vE '^[[:space:]]*(#|;|//)' "$1" 2>/dev/null \
    | grep -oE '[A-Za-z][A-Za-z0-9+.-]*://[^/[:space:]"'"'"',]+' \
    | sed -E 's#^[^:]*://##; s#^[^@]*@##; s#:[0-9]+$##' | tr 'A-Z' 'a-z' | sort -u || true
}
check_hosts() { # <file> <label>
  [ -f "$1" ] || return 0
  # (A function's variables are global in sh: not h, the loop variable of the callers below.)
  for host in $(hosts_in "$1"); do
    case "$PUBLIC_HOSTS" in *" $host "*) ;; *) fail "$2 names the host $host, which is not a public default of the distro or the tools" ;; esac
  done
}
# A proxy or mirror setting, whatever its value but empty.
check_keys() { # <file> <label>
  [ -f "$1" ] || return 0
  if grep -vE '^[[:space:]]*(#|;|//)' "$1" | grep -iE '(^|[^a-z])(https?[-_]?proxy|proxy|noproxy|registry-mirrors|insecure-registries|replace-with|trusted-host|index-url|extra-index-url|find-links|default-index|npmRegistryServer)[[:space:]]*[:=]?[[:space:]]*["'"'"'[]?[^]"'"'"'[:space:]]' >/dev/null; then
    fail "$2 sets a proxy, a mirror or another index"
  fi
}

# dnf
for f in "$R"/etc/yum.repos.d/* "$R"/etc/dnf/dnf.conf "$R"/etc/dnf/*/*; do check_hosts "$f" "${f#"$R"}"; check_keys "$f" "${f#"$R"}"; done

# apt
for f in "$R/etc/apt/sources.list" "$R"/etc/apt/sources.list.d/*; do check_hosts "$f" "${f#"$R"}"; done
for f in "$R/etc/apt/apt.conf" "$R"/etc/apt/apt.conf.d/*; do
  [ -f "$f" ] || continue
  if grep -vE '^[[:space:]]*(#|//)' "$f" | grep -iE 'Acquire::[A-Za-z0-9:_-]*Proxy' | grep -viE 'DIRECT|"false"|"no"|""' >/dev/null; then
    fail "${f#"$R"} sets an apt proxy"
  fi
done

# The tools' config files, in /etc and in each home (root's, /etc/skel's and every /home/*).
homes="$R/root $R/etc/skel"
for d in "$R"/home/*; do [ -d "$d" ] && homes="$homes $d"; done
for f in "$R/etc/pip.conf" "$R/etc/uv/uv.toml" "$R/etc/npmrc" "$R/usr/local/etc/npmrc" "$R/etc/mise/config.toml" "$R/etc/docker/daemon.json"; do
  check_hosts "$f" "${f#"$R"}"; check_keys "$f" "${f#"$R"}"
done
for h in $homes; do
  for rel in .pip/pip.conf .config/pip/pip.conf .config/uv/uv.toml .npmrc .yarnrc .yarnrc.yml .config/pnpm/rc .config/pnpm/config.yaml .bunfig.toml .config/.bunfig.toml .cargo/config.toml .cargo/config .config/mise/config.toml .wgetrc .curlrc; do
    f="$h/$rel"
    check_hosts "$f" "${f#"$R"}"; check_keys "$f" "${f#"$R"}"
  done
done

# Proxy variables set where a shell, systemd or a fetch tool would read them.
PROXY_RE='^[[:space:]]*(export[[:space:]]+)?(http|https|ftp|all)_proxy[[:space:]]*=[[:space:]]*[^[:space:]#]|^[[:space:]]*(Default)?Environment=.*(http|https|ftp|all)_proxy='
for f in "$R/etc/environment" "$R/etc/profile" "$R/etc/bash.bashrc" "$R/etc/zshenv" "$R/etc/zshrc" "$R/etc/zsh/zshenv" "$R/etc/zsh/zshrc" "$R/etc/wgetrc" \
  "$R"/etc/environment.d/* "$R"/etc/profile.d/* "$R"/etc/systemd/system.conf "$R"/etc/systemd/system.conf.d/* "$R"/etc/systemd/user.conf "$R"/etc/default/* \
  "$R"/etc/systemd/system/*.d/* "$R"/etc/systemd/system/*.service; do
  [ -f "$f" ] || continue
  if grep -iE "$PROXY_RE" "$f" >/dev/null 2>&1; then fail "${f#"$R"} sets a proxy variable"; fi
done
for h in $homes; do
  for rel in .profile .bashrc .bash_profile .zshenv .zprofile .zshrc .zshrc.local; do
    f="$h/$rel"
    [ -f "$f" ] || continue
    if grep -iE "$PROXY_RE" "$f" >/dev/null 2>&1; then fail "${f#"$R"} sets a proxy variable"; fi
  done
done

[ "$RC" -eq 0 ] || exit 1
echo "box-config-check: ok"

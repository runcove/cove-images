#!/bin/bash
# Cove starship prompt — bash interactive shells only. zsh login shells source
# /etc/profile too, so they must return before evaluating bash-generated hooks.
[ -n "${BASH_VERSION:-}" ] || return
case "$-" in *i*) ;; *) return ;; esac

# Prepend mise shims so the binary resolves regardless of profile.d ordering.
export PATH="/usr/local/share/mise/shims:$PATH"
# mise first: it puts the real tools on PATH before the shims, so that this file, each prompt
# and 03-cove-tools.sh start a tool directly and not mise and then the tool.
command -v mise >/dev/null 2>&1 && eval "$(mise activate bash)"
command -v starship >/dev/null 2>&1 || return
export STARSHIP_CONFIG=/etc/starship.toml
eval "$(starship init bash)"
# Bash 5.3 mishandles starship's PS0 arithmetic-expansion trick — the
# literal tail `STARSHIP_START_TIME:0:0}` leaks before every command.
# Dropping PS0 disables the command-duration timer but keeps the prompt.
PS0=""

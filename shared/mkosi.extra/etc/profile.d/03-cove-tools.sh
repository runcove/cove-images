#!/bin/bash
# Cove tool integrations — bash interactive shells only. zsh login shells
# source /etc/profile too, so they must return before evaluating bash hooks.
[ -n "${BASH_VERSION:-}" ] || return
case "$-" in *i*) ;; *) return ;; esac

command -v zoxide >/dev/null 2>&1 && eval "$(zoxide init bash)"
command -v fzf    >/dev/null 2>&1 && eval "$(fzf --bash)"
command -v mise   >/dev/null 2>&1 && eval "$(mise activate bash)"

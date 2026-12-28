#!/bin/bash
# Cove interactive shell aliases — modern CLI tool replacements.
# Only active in interactive shells. Scripts and agent commands are unaffected.
# Disable any alias with: unalias <cmd>
if [[ $- == *i* ]]; then
  command -v eza    >/dev/null 2>&1 && alias ls='eza --group-directories-first --icons'
  command -v bat    >/dev/null 2>&1 && alias cat='bat --paging=never --style=plain'
  command -v btop   >/dev/null 2>&1 && alias top='btop'
  command -v dust   >/dev/null 2>&1 && alias du='dust'
  command -v duf    >/dev/null 2>&1 && alias df='duf'
  command -v procs  >/dev/null 2>&1 && alias ps='procs'
  command -v delta  >/dev/null 2>&1 && alias diff='delta'
  # fd and sd are NOT aliased — incompatible syntax with find/sed
fi

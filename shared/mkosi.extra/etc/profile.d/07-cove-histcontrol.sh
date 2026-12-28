# shellcheck shell=sh
# Keep leading-space commands (e.g. ` export SECRET=...`) out of bash
# history AND atuin's store (atuin honours the shell's history suppression).
# ignoreboth = ignorespace (drop leading-space commands) + ignoredups (dedup).
export HISTCONTROL=ignoreboth

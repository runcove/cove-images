# shellcheck disable=SC2148 # This drop-in is sourced by zsh, not executed.
# Cove interactive zsh integrations. The sentinel prevents duplicate prompt,
# widget, and directory-hook registration if this system hook is sourced twice.
if [[ -o interactive && -z ${COVE_ZSH_TOOLS_INITIALIZED:-} ]]; then
  typeset -g COVE_ZSH_TOOLS_INITIALIZED=1
  # Prepend mise shims so the binaries resolve regardless of rc-file ordering.
  export PATH="/usr/local/share/mise/shims:$PATH"
  # mise first: it puts the real tools on PATH before the shims, so each prompt starts
  # starship directly and not mise and then starship.
  command -v mise >/dev/null 2>&1 && eval "$(mise activate zsh)"
  if command -v starship >/dev/null 2>&1; then
    export STARSHIP_CONFIG=/etc/starship.toml
    eval "$(starship init zsh)"
  fi
  command -v zoxide >/dev/null 2>&1 && eval "$(zoxide init zsh)"
  # shellcheck disable=SC1090 # fzf emits shell-specific code on stdout.
  command -v fzf    >/dev/null 2>&1 && source <(fzf --zsh)
fi

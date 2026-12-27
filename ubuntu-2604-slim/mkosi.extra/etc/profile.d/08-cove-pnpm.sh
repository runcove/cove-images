# shellcheck shell=sh
# Put pnpm's global package bin dir on PATH. mise provides the pnpm
# binary but not its global bin dir, so `pnpm add -g` / `pnpm root -g` refuse
# with "the configured global bin directory ~/.local/share/pnpm/bin is not in
# PATH". pnpm v10+ uses $PNPM_HOME/bin.
# This image has no pnpm; the entry is for a VM whose user installs it.
export PNPM_HOME="${PNPM_HOME:-$HOME/.local/share/pnpm}"
case ":$PATH:" in
  *":$PNPM_HOME/bin:"*) ;;
  *) export PATH="$PNPM_HOME/bin:$PATH" ;;
esac

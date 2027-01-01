#!/bin/bash
# Claude Code refuses `--dangerously-skip-permissions` for root unless IS_SANDBOX is 1. It asks as before without that option.
# Claude Code itself is not in the small images.
# The line IS_SANDBOX=1 in /etc/environment decides, for every shell: take it out, and Claude Code refuses again. Most logins have
# the variable from there already. This is for a login shell that has not, as tmux started by a service. No program is started.
if [ -z "${IS_SANDBOX:-}" ] && [ -r /etc/environment ]; then
	while IFS= read -r cove_line; do
		[ "$cove_line" != IS_SANDBOX=1 ] || export IS_SANDBOX=1
	done < /etc/environment
	unset cove_line
fi

# A gateway for language models: when cove hands this login both a GATEWAY_KEY and an
# ANTHROPIC_BASE_URL, the key is also the token for that address. With no base URL the key is
# not used, or it would be sent to Anthropic's own API. A token the user has set wins.
if [ -n "${GATEWAY_KEY:-}" ] && [ -n "${ANTHROPIC_BASE_URL:-}" ]; then
	export ANTHROPIC_AUTH_TOKEN="${ANTHROPIC_AUTH_TOKEN:-$GATEWAY_KEY}"
fi

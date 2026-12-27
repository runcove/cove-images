#!/bin/bash
# Claude Code refuses `--dangerously-skip-permissions` for root unless this variable is set.
# Claude Code itself is not in this image.
export IS_SANDBOX=1

# A gateway for language models: when cove hands this login both a GATEWAY_KEY and an
# ANTHROPIC_BASE_URL, the key is also the token for that address. With no base URL the key is
# not used, or it would be sent to Anthropic's own API. A token the user has set wins.
if [ -n "${GATEWAY_KEY:-}" ] && [ -n "${ANTHROPIC_BASE_URL:-}" ]; then
	export ANTHROPIC_AUTH_TOKEN="${ANTHROPIC_AUTH_TOKEN:-$GATEWAY_KEY}"
fi

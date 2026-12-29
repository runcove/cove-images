# Coding agents and browsers in the large images

## In the image

Codex 0.180.0, Gemini CLI 0.74.1, Goose 1.61.1, Aider 0.86.2, agent-browser 0.41.1 and agent-desktop 1.2.0 (Apache-2.0);
OpenCode 1.19.6 and pi 1.12.0 (MIT). Their licence texts are in `/usr/share/doc/cove-agents/`. `parts.tsv` there lists the
npm and Python packages they bring, with each one's licence and where its text is. Not listed yet: the libraries
built into the ready-made programs (Codex, Goose, OpenCode, agent-browser, agent-desktop).

## Not in the image: fetched from the maker on the first call

The command is there. Its first call says what it fetches, from where and under which terms, fetches that one version and runs it.

| Command | Maker | Version and address | Checked by | Terms |
|---|---|---|---|---|
| `claude` | Anthropic | 2.1.352, `downloads.claude.ai` | SHA-256, Anthropic's signature | [Anthropic's terms](https://code.claude.com/docs/en/legal-and-compliance) |
| `junie` | JetBrains | 4171.6, `github.com/JetBrains/junie` | SHA-256 | [JetBrains' terms](https://github.com/JetBrains/junie/blob/main/LICENSE.md) |
| `crush` | Charmbracelet | 1.2.1, `github.com/charmbracelet/crush` | SHA-256 | [FSL-1.1-MIT](https://github.com/charmbracelet/crush/blob/v1.2.1/LICENSE.md) |
| `chromium`, `chromium-headless-shell` | Google, served by Playwright | 158.0.8127.18, `cdn.playwright.dev` | SHA-256 | [Google Chrome's terms](https://www.google.com/chrome/terms/) |
| `firefox`, also the desktop's Web Browser | Mozilla | 162.0, `archive.mozilla.org` | SHA-256, Mozilla's signature | [Firefox's terms](https://www.mozilla.org/about/legal/terms/firefox/) |

- **Who gets it:** what root fetches is in `/opt/cove/first-call`, for every user. What another user fetches is in that user's
  `~/.local/share/cove/first-call`, for that user alone: nobody can change what somebody else runs.
- **When something is wrong** (no internet, wrong checksum or signature) nothing is installed, the command says so and fails. The next call tries again.
- **Beforehand:** `systemctl enable --now cove-first-call` fetches all of them for every user, after the network is up. It is off by default.
- The addresses and checksums are in [stages/agents/first-call](stages/agents/first-call).

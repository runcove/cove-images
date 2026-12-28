# Cove VM — Agent & User Guide

You are running inside a **Cove VM**: a Linux VM of its own, made for running
agents. Its files and processes are its own, but its network may reach the
internet and internal systems. Only run code you trust here.

VMs may be either:
- **Pets** — long-lived, re-attached by the user across days/weeks. State and
  tooling persist. Treat changes as consequential to the human's workflow.
- **Workers** — short-lived, spun per task and discarded. State does not
  persist beyond the session.

You generally cannot tell which you are in — ask the user if it matters, or
default to "persistent until told otherwise."

## Updates

@SYSTEM@'s automatic updates are switched off in this image, and nothing takes their place.
Update the VM yourself: `sudo apt update && sudo apt full-upgrade`. A new kernel runs only after the
VM was stopped and started again.

That leaves out what isn't @SYSTEM_PACKAGE@. For mise and its tools: `sudo mise self-update && sudo mise upgrade`.
uv, its Python, pip, invoke and Vault stay as they are in the image; a newer image brings newer ones.

## Reserved systemd unit names

The platform owns these unit names — pick a different name for any service
you ship inside this VM (e.g. `my-agent.service`, not `cove-agent.service`):

- `cove-agent.service` / `cove-agent.socket` — vsock guest agent at
  `/usr/local/bin/cove-agent`. Ordered `Before=sshd.service ssh.service
  sshd.socket ssh.socket` so it regenerates host keys on clone — load-bearing
  for VM lifecycle.
- `cove-console.service` — the emergency console: a root shell on the serial
  line ttyS0 for the operator of the server this VM runs on.
- `cove-tmux.service`, `cove-tmux-prune.service`, `cove-tmux-prune.timer` —
  tmux session persistence (loaded tier).
- `cove-tools-update.service`, `cove-tools-update.timer` — kept for a
  daily update of the OS and shared tools, which this image doesn't have.
- Every `cove-desktop*` name (`cove-desktop-screen.service`, and
  `cove-desktop-session.service` of the desktop's own user) — the desktop, which
  runs only after `cove-desktop on` (loaded images that carry it).

> This file is the machine's self-description, read by agents as `AGENTS.md`.
> Each tier of the build appends a marker-guarded section below. Edits inside
> the markers are clobbered on rebuild; edits outside persist.
> Don't add a `CLAUDE.md`, `.claude/CLAUDE.md` or `CLAUDE.local.md` here or in
> a directory above a repository: Claude Code skips every `AGENTS.md` once one
> of them exists in the working directory or any parent.
> The one exception is `~/.claude/CLAUDE.md`, your user memory: keep your own
> rules there. It loads in every session and does not stop `AGENTS.md` files
> loading.
<!-- BEGIN COVE TIER: slim -->
## Tier: slim  (built @BUILD_DATE@)
Base: @BASE@
Installed: openssh-server cloud-init kmod rsync curl ca-certificates sudo neovim zsh socat netcat-openbsd lsof strace iproute2 ncdu kitty-terminfo stress-ng
Shell: bash (default), zsh available (if installed in this distro)
Prompt: starship (config `/etc/starship.toml`)
<!-- END COVE TIER: slim -->

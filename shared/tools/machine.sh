#!/bin/bash
# machine.sh <what uname -m prints>: what differs between the processor types. Sourced by build.sh and agent.sh.
#   ARCH          the type, as images and Debian's packages name it
#   AGENT_FILE    the guest agent's file in a release of cove; AGENT_SUM the name of its checksum in agent.env
#   CMDLINE       the kernel's command line
#   LAYER         more files that the package layer is made from; MKOSI more arguments for mkosi
#   LIBRARIES     arguments for licences/libraries.py
# shellcheck disable=SC2034 # read by those who source it
MACHINE_HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
case "$1" in
    x86_64) ARCH=amd64 AGENT_SUM=AGENT CMDLINE="$MACHINE_HERE/boot_cmdline" LAYER=() MKOSI=() LIBRARIES=() ;;
    aarch64) ARCH=arm64 AGENT_SUM=AGENT_ARM64 CMDLINE="$MACHINE_HERE/arm64/boot_cmdline" LAYER=(shared/arm64)
        MKOSI=(--sandbox-tree="$MACHINE_HERE/arm64/sandbox") LIBRARIES=(--arm64) ;;
    *) echo "machine: x86_64 and aarch64 only, not $1" >&2; exit 1 ;;
esac
AGENT_FILE="cove-agent-$1-unknown-linux-musl"

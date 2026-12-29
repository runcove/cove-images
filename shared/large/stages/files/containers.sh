#!/bin/bash
# Docker and Podman start when somebody first uses them, not with the VM.
# shellcheck source-path=SCRIPTDIR source=common.sh
. "$(dirname "$0")/common.sh"
systemctl disable --now docker.service containerd.service
systemctl enable docker.socket podman.socket
# A restart of dockerd keeps containers running.
[[ ! -e /etc/docker/daemon.json ]] || { echo "/etc/docker/daemon.json is there already" >&2; exit 1; }
mkdir -p /etc/docker
printf '{\n  "live-restore": true\n}\n' > /etc/docker/daemon.json
printf '%s\n' 'fs.inotify.max_user_instances = 8192' 'fs.inotify.max_user_watches   = 524288' > /etc/sysctl.d/30-cove-loaded-inotify.conf

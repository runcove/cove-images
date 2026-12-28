# Cove images

The recipe of the small ("slim") Ubuntu 26.04 image for [cove](https://runcove.dev) VMs.

An image is a disk with one ext4 partition, plus the kernel and initrd a VM is started with. It has
Ubuntu's base system, common command-line tools (git, a C compiler, Python, ripgrep, gh, HashiCorp Vault and others),
an SSH server that takes keys only, and cove's guest agent. It has **no** SSH key, password or login
besides root, which is locked: cove adds your key when it makes a VM.

## The images

### `cove-ubuntu-2604-slim`

Ubuntu 26.04, small. It is cove's own image based on Ubuntu, not one of Canonical's. Its public address has `cove-` in
front; inside, and in cove, its name is `ubuntu-2604-slim`. One program in it is
[not open source](LICENCES.md#hashicorp-vault-is-not-open-source).

**State:** the first image is out, for x86-64: `ghcr.io/runcove/cove-ubuntu-2604-slim:2026-12-28`, with the checksum
`sha256:cc7eddca6b525ea0f288c5b71c13c7c6dca8a84dca38084e3adb775eb767479a`. Anybody can fetch it without a login.
See also [What isn't there yet](#what-isnt-there-yet).

## Build it

On Linux x86_64, as an ordinary user with a range in `/etc/subuid` and `/etc/subgid`, with about
15 GB free. No VM, no KVM and no root is needed.

    shared/tools/agent.sh agent
    shared/build.sh ubuntu-2604-slim \
        --agent agent/cove-agent --agent-version <x.y.z> --agent-notices agent \
        --cove-version <x.y.z> --state <folder>

- **`--agent` is cove's guest agent, only from a published cove release.** `shared/tools/agent.sh` gets it, with that
  release's `NOTICE`, `LICENSE` and `THIRD-PARTY-NOTICES`, from the addresses or the folder in `agent.env`, and
  compares every checksum. The agent runs as root in every VM.
- [mkosi](https://github.com/systemd/mkosi) 27.1 (commit `ecf7f5702bb2052b7a69cab3fe7d37bc3b9ad77b`) must be on `PATH`.
- Other tools: apt, dpkg, Ubuntu's archive keyring (package `ubuntu-keyring`, on Debian too), systemd-repart, e2fsprogs, cpio, fdisk, python3-pefile,
  and Python 3.14 with numpy to pack the image (`--no-layout` leaves that out).
- **The machine's host name must have at least 8 letters.** The finished disk is searched for it, and refused if it is there.

The result is in `<state>/image`, and as an OCI layout in `<state>/layout`.

| Path | What it is |
|---|---|
| `ubuntu-2604-slim/` | what is this image's own: its archive and date (`mkosi.conf`), its packages (`mkosi.images/slim/`), its name |
| `shared/slim/` | the downloads, on top of the packages; both are kept between builds |
| `shared/mkosi.conf`, `mkosi.extra/`, `mkosi.postinst.chroot`, `mkosi.finalize` | configuration, on top of the packages |
| `shared/seal/` | the last steps: sshd's configuration, no keys, nothing of whoever built it |
| `shared/tools/image-check.py` | reads the finished disk and refuses one with a key, a password, a login besides root or a changed console |
| `ubuntu-2604-slim/apparmor-features` | what the image's kernel offers AppArmor, so its profiles are compiled during the build. After a kernel change, start a VM and copy `/var/cache/apparmor/*/.features` when it differs |
| `ubuntu-2604-slim/image.env` | what the shared scripts need to know about this image: its name, which is also the folder's, its system, its kernel package, and the description, licences and source that a registry shows |
| `shared/agent.env` | the guest agent to build with: version, and folder or address and checksum of each file |
| `cove-agent/` | that agent and its notices, unchanged from the cove release that `agent.env` names |
| `licences/sources.py` | downloads the source package of every Ubuntu package in an image, checked against the archive's signature |
| `licences/libraries.py` | collects the licence texts of the libraries inside the Go and Rust programs; run it after `update-pins.py` |
| `tests/` | the start test (`boot-test.sh`), and tests of the scripts |

## Where everything comes from

- **Ubuntu's packages:** `Snapshot=` in the image's `mkosi.conf` fixes the archive at one moment, and apt checks every package
  against Ubuntu's key.
- **Everything else** (mise and its tools, uv, Python, pip, Vault): `shared/slim/pins/` has one version and one
  sha256 each, and the build stops on any other bytes. `shared/tools/update-pins.py` moves them to the newest
  releases that are at least three days old.
- **Every image carries a list** of all of it with checksums, in its configuration under `sources`.

## Updates

**A VM made from this image does not update itself.** Ubuntu's automatic updates are switched off in this image, and nothing takes their place. Run
`sudo apt update && sudo apt full-upgrade` in it regularly.

That doesn't reach the programs that aren't Ubuntu packages:

- **mise and its tools:** `sudo mise self-update && sudo mise upgrade`. It takes only releases that are at least three
  days old.
- **uv, its Python, pip, invoke and Vault** stay as they are in the image. A newer image brings newer ones.

## Check an image

Each image is signed by this repository's `publish.yml` on `main`, with GitHub's identity and no stored key.
With [cosign](https://github.com/sigstore/cosign) 3:

    cosign verify ghcr.io/<owner>/<name>@sha256:<checksum> \
        --certificate-oidc-issuer https://token.actions.githubusercontent.com \
        --certificate-identity https://github.com/<owner>/<repository>/.github/workflows/publish.yml@refs/heads/main

Take the owner and repository from the address of this page, not from an image's description. `<name>` is `cove-`
and the name in [ubuntu-2604-slim/image.env](ubuntu-2604-slim/image.env). Always use the
checksum: a label can be moved.

## What isn't there yet

- A cove release that fetches this image from the registry.
- Images for ARM, the large images with coding agents and a desktop, and other distributions.
- A build that gives the same bytes on every machine.

## Licence

Apache License 2.0 for the recipe ([LICENSE](LICENSE), [NOTICE](NOTICE)). The software in an image has its own
licences: [LICENCES.md](LICENCES.md) names those with a condition to know.

**One program in the image is not open source: HashiCorp Vault** (the command `vault`), under the
[Business Source License 1.1](https://github.com/hashicorp/vault/blob/v2.2.3/LICENSE). You may use it, in production
too, and pass it on together with its licence text. You may not offer it to others in competition with the
vendor's paid versions. [LICENCES.md](LICENCES.md#hashicorp-vault-is-not-open-source) says more.

"Ubuntu" is a trademark of Canonical Ltd. This project is not made, approved or supported by Canonical.

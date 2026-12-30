# Cove images

The recipes of the Ubuntu 26.04 and Debian 13 images for [cove](https://runcove.dev) VMs: a small one ("slim") and
a large one of each. The small ones are out, [the large ones not yet](#the-large-images).

An image is a disk with one ext4 partition, plus the kernel and initrd a VM is started with. It has
the system's base, common command-line tools (git, a C compiler, Python, ripgrep, gh, HashiCorp Vault and others),
an SSH server that takes keys only, and cove's guest agent. It has **no** SSH key, password or login
besides root, which is locked: cove adds your key when it makes a VM.

## The images

### `cove-ubuntu-2604-slim`

Ubuntu 26.04, small. It is cove's own image based on Ubuntu, not one of Canonical's.

**State:** out, for x86-64: `ghcr.io/runcove/cove-ubuntu-2604-slim`. Anybody can fetch it without a login. All dates and
checksums are on [its package page](https://github.com/runcove/cove-images/pkgs/container/cove-ubuntu-2604-slim).

### `cove-debian-13-slim`

**Debian** 13, small, with Debian's normal kernel. It is cove's own image based on Debian. It is not part of Debian,
and not made or endorsed by the Debian project.

It contains Debian 13's packages as they were on the build date. **Known weaknesses that Debian has not repaired
stay in.** Debian's security team looks after these packages, the kernel among them. Each new image takes in what has been
repaired by then, and [a VM needs regular updates](#updates).

**State:** out, for x86-64: `ghcr.io/runcove/cove-debian-13-slim`. Anybody can fetch it without a login. All dates and
checksums are on [its package page](https://github.com/runcove/cove-images/pkgs/container/cove-debian-13-slim).

### Both small images

- The public address has `cove-` in front. Inside, and in cove, the name goes without it: `ubuntu-2604-slim`.
- They have the same tools and settings. Their packages differ where Ubuntu and Debian do.
- One program in them is [not open source](LICENCES.md#hashicorp-vault-is-not-open-source).
- **A VM asks Cloudflare's public name servers, `1.1.1.1` and `1.0.0.1`,** when the settings of its cove server name none.
  To use others for all VMs, set `dns_servers = ["<address>"]` under `[network]` in the server's `cove.toml`. For one VM, change
  its `/etc/resolv.conf`.
- A new image comes out when something in its recipe changes, not on fixed days.

See also [What isn't there yet](#what-isnt-there-yet).

## The large images

`cove-debian-13-large` and `cove-ubuntu-2604-large` are the small images with more on top. Like those, they are cove's own,
based on Debian and Ubuntu, and not made, approved or endorsed by either.

**State:** not out yet: they wait for the next version of the desktop's viewer, `cove.3`. They will be for x86-64 only.

| | Debian 13, large | Ubuntu 26.04, large |
|---|---|---|
| To download | about 2.6 GB | about 3.2 GB |
| The disk, of which in use | 9.2 GB, 7.5 GB | 10.7 GB, 8.8 GB |

The same in both, unless it says otherwise:

- **Languages:** Python 3.15, Node 26 with pnpm, Bun, Go, and Rust with clippy, rustfmt and rust-analyzer.
- **Containers:** `docker` with buildx, `podman`, `buildah`, `skopeo`; `docker compose` in Ubuntu's only. Docker starts when
  it is first called.
- **Command-line tools:** `kubectl`, `helm`, `k9s`, OpenTofu (`tofu`), `act`, `lazygit`, `just`, `hyperfine`, `watchexec`, `git-lfs`.
- **Media:** `ffmpeg` and ImageMagick.
- **A desktop,** Xfce, with a viewer for the browser on your own machine. It is off until somebody runs `cove-desktop on`.
- **Coding agents:** Codex, Gemini CLI, Goose and pi; agent-browser and agent-desktop, with which an agent uses a browser and the desktop.
- **The shell names the package of a command that isn't there,** also without a network (`command-not-found`). On Debian
  its data is as old as the image: `apt update` leaves out the 80 MB it is made from, unless you remove
  `/etc/apt/apt.conf.d/60cove-no-contents`.

### Not inside: fetched on the first call

**Claude Code, Junie, Crush, OpenCode, Playwright's Chromium and Firefox are not in the images.** Only their commands are. The
first call of one says what it fetches, from which address and under whose terms, fetches it from there, checks
it and runs it. [The list](shared/large/AGENTS-AND-BROWSERS.md#not-in-the-image-fetched-from-the-maker-on-the-first-call)
has each one's maker, address, check and terms.

### Not there at all

- **Aider:** its newest release (0.86.2, February 2026) pins Python libraries with known weaknesses. It comes back once a
  release no longer does.
- **dive,** which shows the layers of a container image.

### Known weaknesses

**Programs that come in packages of Debian or Ubuntu can have known weaknesses, some of them critical.** `docker`, `podman`
and the other container tools are among them. The scan before an image comes out leaves out what it finds inside such a program, if
the file belongs to a package and is unchanged: its repair comes from the distribution, not from here. Debian says that
packages written in Go get only limited security support. [Update a VM regularly](#updates) to get what has been repaired.

Everything else is scanned, and a serious weakness that has a repair stops the build. The exceptions, each with its reason, are in
[.grype.yaml](.grype.yaml) and [shared/large/grype.yaml](shared/large/grype.yaml).

### How they are built

`shared/large/fetch-base.sh` fetches the published small image and checks its signature. `shared/large/layer.sh` puts the stages in
`shared/large/stages/` on top, in a container and without root, and `shared/large/pack.sh` packs the result.
[build-large.yml](.github/workflows/build-large.yml) has the exact commands. Every download has its version and checksum in
`shared/large/pins/` or beside its stage.

## Build a small image

On Linux x86_64, as an ordinary user with a range in `/etc/subuid` and `/etc/subgid`, with about
15 GB free. No VM, no KVM and no root is needed.

    shared/tools/agent.sh agent
    shared/build.sh <image> \
        --agent agent/cove-agent --agent-version <x.y.z> --agent-notices agent \
        --cove-version <x.y.z> --state <folder>

- **`<image>`** is the name of a folder here: `ubuntu-2604-slim` or `debian-13-slim`.
- **`--agent` is cove's guest agent, only from a published cove release.** `shared/tools/agent.sh` gets it, with that
  release's `NOTICE`, `LICENSE` and `THIRD-PARTY-NOTICES`, from the addresses or the folder in `agent.env`, and
  compares every checksum. The agent runs as root in every VM.
- [mkosi](https://github.com/systemd/mkosi) 27.1 (commit `ecf7f5702bb2052b7a69cab3fe7d37bc3b9ad77b`) must be on `PATH`.
- Other tools: apt, dpkg, the archive's keyring (`ubuntu-keyring` or `debian-archive-keyring`; Ubuntu and Debian have both), systemd-repart, e2fsprogs, cpio, fdisk, python3-pefile,
  and Python 3.14 with numpy to pack the image (`--no-layout` leaves that out).
- **The machine's host name must have at least 8 letters.** The finished disk is searched for it, and refused if it is there.

The result is in `<state>/image`, and as an OCI layout in `<state>/layout`.

| Path | What it is |
|---|---|
| `<image>/` | what is the image's own: its archive and date (`mkosi.conf`), its packages (`mkosi.images/slim/`), its name |
| `shared/slim/` | the downloads, on top of the packages; both are kept between builds |
| `shared/mkosi.conf`, `mkosi.extra/`, `mkosi.postinst.chroot`, `mkosi.finalize` | configuration, on top of the packages |
| `shared/seal/` | the last steps: sshd's configuration, no keys, nothing of whoever built it |
| `shared/tools/image-check.py` | reads the finished disk and refuses one with a key, a password, a login besides root or a changed console |
| `<image>/apparmor-features` | what the image's kernel offers AppArmor, so its profiles are compiled during the build. After a kernel change, start a VM and copy `/var/cache/apparmor/*/.features` when it differs |
| `<image>/image.env` | what the shared scripts need to know about the image: its name, which is also the folder's, its system, its kernel package, and the description, licences and source that a registry shows |
| `shared/agent.env` | the guest agent to build with: version, and folder or address and checksum of each file |
| `cove-agent/` | that agent and its notices, unchanged from the cove release that `agent.env` names |
| `licences/sources.py` | downloads the source package of every package in an image, checked against the archive's signature |
| `licences/libraries.py` | collects the licence texts of the libraries inside the Go and Rust programs; run it after `update-pins.py` |
| `.github/changed.sh` | says which images a change is for; only those are built |
| `tests/` | the start test (`boot-test.sh`), and tests of the scripts |

## Where everything comes from

- **Ubuntu's or Debian's packages:** `Snapshot=` in the image's `mkosi.conf` fixes the archive at one moment, and apt checks every package
  against the archive's key.
- **Everything else** (mise and its tools, uv, Python, pip, Vault): `shared/slim/pins/` has one version and one
  sha256 each, and the build stops on any other bytes. `shared/tools/update-pins.py` moves them to the newest
  releases that are at least three days old.
- **Every image carries a list** of all of it with checksums, in its configuration under `sources`.

## Updates

**A VM made from one of these images does not update itself.** The system's automatic updates are switched off, and nothing
takes their place. Run `sudo apt update && sudo apt full-upgrade` in it regularly.

That doesn't reach the programs that aren't packages of Ubuntu or Debian:

- **mise and its tools:** `sudo mise self-update && sudo mise upgrade`. It takes only releases that are at least three
  days old.
- **uv, its Python, pip, invoke and Vault** stay as they are in the image. A newer image brings newer ones.

In the large images also:

- **Rust:** `sudo rustup update`.
- **The coding agents and the desktop's viewer** stay as they are in the image, and so do most programs fetched on the first call.
  [Which ones don't](shared/large/AGENTS-AND-BROWSERS.md), and what that means for the browsers, stands with their list.

## Check an image

Each image is signed by this repository's `publish.yml` on `main`, with GitHub's identity and no stored key.
With [cosign](https://github.com/sigstore/cosign) 3:

    cosign verify ghcr.io/<owner>/<name>@sha256:<checksum> \
        --certificate-oidc-issuer https://token.actions.githubusercontent.com \
        --certificate-identity https://github.com/<owner>/<repository>/.github/workflows/publish.yml@refs/heads/main

Take the owner and repository from the address of this page, not from an image's description. `<name>` is
`cove-ubuntu-2604-slim` or `cove-debian-13-slim`. Always use the checksum: a label can be moved.

The large images will be signed by another file: for them, `publish-large.yml` takes the place of `publish.yml` in the line above.

## What isn't there yet

- A cove release that fetches these images from the registry.
- The [large images](#the-large-images) in the registry. Their recipe is here.
- Images for ARM, and other distributions.
- A build that gives the same bytes on every machine.

## Licence

Apache License 2.0 for the recipe ([LICENSE](LICENSE), [NOTICE](NOTICE)). The software in an image has its own
licences: [LICENCES.md](LICENCES.md) names those with a condition to know, and
[shared/large/LICENCES.md](shared/large/LICENCES.md) those that the large images add.

**One program in all the images is not open source: HashiCorp Vault** (the command `vault`), under the
[Business Source License 1.1](https://github.com/hashicorp/vault/blob/v2.2.3/LICENSE). You may use it, in production
too, and pass it on together with its licence text. You may not offer it to others in competition with the
vendor's paid versions. [LICENCES.md](LICENCES.md#hashicorp-vault-is-not-open-source) says more.

"Ubuntu" is a trademark of Canonical Ltd. This project is not made, approved or supported by Canonical.

**Debian** is a registered trademark owned by Software in the Public Interest, Inc. This project is not affiliated with
Debian, and not made or endorsed by the Debian project.

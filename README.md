# Cove images

The recipes of the Ubuntu 26.04, Ubuntu 24.04, Debian 13, Debian 12, Fedora 44, Rocky Linux 10 and Rocky Linux 9 images
for [cove](https://runcove.dev) VMs: a small one ("slim") of each, and [a loaded one](#the-loaded-images) of each except Rocky Linux.

An image is a disk with one ext4 partition, plus the kernel and initrd a VM is started with. It has
the system's base, common command-line tools (git, a C compiler, Python, ripgrep, gh, HashiCorp Vault and others),
an SSH server that takes keys only, and cove's guest agent. It has **no** SSH key, password or login
besides root, which is locked: cove adds your key when it makes a VM.

## The images

All are for x86-64. The slim ones are also for ARM (arm64), under the same address; [what that is for](#arm64).

### `cove-ubuntu-2604-slim`

Ubuntu 26.04, small. It is cove's own image based on Ubuntu, not one of Canonical's.

**State:** out, for x86-64: `ghcr.io/runcove/cove-ubuntu-2604-slim`. Anybody can fetch it without a login. All dates and
checksums are on [its package page](https://github.com/runcove/cove-images/pkgs/container/cove-ubuntu-2604-slim).

### `cove-ubuntu-2404-slim`

Ubuntu 24.04, small, for those who need this older release: its own kernel (6.8), Python 3.12 and OpenSSH 9.6. It is cove's
own image based on Ubuntu, not one of Canonical's. Ubuntu repairs the release until spring 2029. That promise is for its
packages from *main*. Those from *universe*, such as neovim, are repaired less reliably.

**State:** out, for x86-64: `ghcr.io/runcove/cove-ubuntu-2404-slim`. Anybody can fetch it without a login. All dates and
checksums are on [its package page](https://github.com/runcove/cove-images/pkgs/container/cove-ubuntu-2404-slim).

### `cove-debian-13-slim`

**Debian** 13, small, with Debian's normal kernel. It is cove's own image based on Debian. It is not part of Debian,
and not made or endorsed by the Debian project.

It contains Debian 13's packages as they were on the build date. **Known weaknesses that Debian has not repaired
stay in.** Debian's security team looks after these packages, the kernel among them. Each new image takes in what has been
repaired by then, and [a VM needs regular updates](#updates).

**State:** out, for x86-64: `ghcr.io/runcove/cove-debian-13-slim`. Anybody can fetch it without a login. All dates and
checksums are on [its package page](https://github.com/runcove/cove-images/pkgs/container/cove-debian-13-slim).

### `cove-debian-12-slim`

**Debian** 12, small, for those who need this older release: its own kernel (6.1), Python 3.11 and OpenSSH 9.2. It is cove's
own image based on Debian. It is not part of Debian, and not made or endorsed by the Debian project.

**Debian's security team no longer looks after this release.** Since June 2026 another group does,
[Debian LTS](https://wiki.debian.org/LTS), until 30 June 2028. Its repairs come through the same address as before, which the
image has. It leaves minor weaknesses open, and it has given up on some packages, none of which is in this image. Debian
brings out no more collected updates (12.15 of July 2026 was the last). So more known weaknesses stay in than in Debian 13.
Take Debian 13 unless something of yours needs Debian 12.

**State:** out, for x86-64: `ghcr.io/runcove/cove-debian-12-slim`. Anybody can fetch it without a login. All dates and
checksums are on [its package page](https://github.com/runcove/cove-images/pkgs/container/cove-debian-12-slim).

### `cove-fedora-44-slim`

**Fedora Linux** 44, small, with Fedora's normal kernel and SELinux switched on ("enforcing"). It is based on Fedora, not made or
endorsed by the Fedora Project.

It contains the newest packages of the day its list, `fedora-44-slim/packages.lock`, was made. Each new image has a newer list,
and [a VM needs regular updates](#updates).

**State:** out, for x86-64: `ghcr.io/runcove/cove-fedora-44-slim`. Anybody can fetch it without a login. All dates and
checksums are on [its package page](https://github.com/runcove/cove-images/pkgs/container/cove-fedora-44-slim).

### `cove-rocky-10-slim`

**Rocky Linux** 10, small, with Rocky's normal kernel and SELinux switched on ("enforcing"). It is based on Rocky Linux, not made or
endorsed by the Rocky Enterprise Software Foundation.

It contains the newest packages of the day its list, `rocky-10-slim/packages.lock`, was made. Each new image has a newer list,
and [a VM needs regular updates](#updates). Rocky's own repositories don't have `gdisk`, `htop`, `lsb_release`, `ncdu`, `neovim`,
`screen` and the terminal description of kitty, so they are not in this image. The clock is set by chrony, not systemd-timesyncd.

**State:** out, for x86-64: `ghcr.io/runcove/cove-rocky-10-slim`. Anybody can fetch it without a login. All dates and
checksums are on [its package page](https://github.com/runcove/cove-images/pkgs/container/cove-rocky-10-slim).

### `cove-rocky-9-slim`

**Rocky Linux** 9, small, for those who need this older release: its own kernel (5.14), Python 3.9 and OpenSSH 9.9, and SELinux switched
on ("enforcing"). It is based on Rocky Linux, not made or endorsed by the Rocky Enterprise Software Foundation, which brings out
updates for this release until 31 May 2032.

What is different from Rocky Linux 10:

- **`pip` is Rocky's own, version 21.3.** The newer one in the other images needs Python 3.10 or later. With it goes their rule that `pip`
  takes only releases that are at least three days old: here `pip` takes the newest at once.
- `gdisk` is there. The other programs that Rocky Linux 10 lacks are missing here too: `htop`, `lsb_release`, `ncdu`, `neovim`,
  `screen` and the terminal description of kitty.

Its list of packages is `rocky-9-slim/packages.lock`, and [a VM needs regular updates](#updates). The clock is set by chrony.

**State:** out, for x86-64: `ghcr.io/runcove/cove-rocky-9-slim`. Anybody can fetch it without a login. All dates and
checksums are on [its package page](https://github.com/runcove/cove-images/pkgs/container/cove-rocky-9-slim).

### All small images

- The public address has `cove-` in front. Inside, and in cove, the name goes without it: `ubuntu-2604-slim`.
- They have the same tools and settings. Their packages differ where the systems do.
- One program in them is [not open source](LICENCES.md#hashicorp-vault-is-not-open-source).
- **A VM asks Cloudflare's public name servers, `1.1.1.1` and `1.0.0.1`,** when the settings of its cove server name none.
  To use others for all VMs, set `dns_servers = ["<address>"]` under `[network]` in the server's `cove.toml`. For one VM, change
  its `/etc/resolv.conf`.
- They are built again [every night](#every-night).

See also [What isn't there yet](#what-isnt-there-yet).

## The loaded images

`cove-debian-13-loaded` and `cove-ubuntu-2604-loaded` are the small images with more on top. Like those, they are cove's own,
based on Debian and Ubuntu, and not made, approved or endorsed by either.

**State:** out, for x86-64: `ghcr.io/runcove/cove-debian-13-loaded` and `ghcr.io/runcove/cove-ubuntu-2604-loaded`. Anybody can fetch
them without a login. All dates and checksums are on their package pages
([Debian](https://github.com/runcove/cove-images/pkgs/container/cove-debian-13-loaded),
[Ubuntu](https://github.com/runcove/cove-images/pkgs/container/cove-ubuntu-2604-loaded)).

| | Debian 13, loaded | Ubuntu 26.04, loaded |
|---|---|---|
| To download | about 2.6 GB | about 3.2 GB |
| The disk, of which in use | 9.2 GB, 7.5 GB | 10.7 GB, 8.8 GB |

The same in both, unless it says otherwise:

- **Languages:** Python 3.15, Node 26 with pnpm, Bun, Go, and Rust with clippy, rustfmt and rust-analyzer.
- **Containers:** `docker` with buildx, `podman`, `buildah`, `skopeo`; `docker compose` in Ubuntu's only. Docker starts when
  it is first called.
- **Command-line tools:** `kubectl`, `helm`, `k9s`, OpenTofu (`tofu`), `act`, `lazygit`, `just`, `hyperfine`, `watchexec`, `git-lfs`.
- **Media:** `ffmpeg` and ImageMagick.
- **Temporary files** go to `/var/tmp`, on the disk and not in memory (`TMPDIR`). So what a program puts there survives a
  restart, and is in copies of the VM.
- **A desktop,** Xfce, with a viewer for the browser on your own machine. It is off until somebody runs `cove-desktop on`.
- **Coding agents:** Claude Code, Codex, Gemini CLI, Goose and pi; agent-browser and agent-desktop, with which an agent uses a browser and the desktop.
- **The shell names the package of a command that isn't there,** also without a network (`command-not-found`). On Debian
  its data is as old as the image: `apt update` leaves out the 80 MB it is made from, unless you remove
  `/etc/apt/apt.conf.d/60cove-no-contents`.

### Ubuntu 24.04, Debian 12 and Fedora 44

**State:** out, for x86-64: `ghcr.io/runcove/cove-ubuntu-2404-loaded`, `ghcr.io/runcove/cove-debian-12-loaded` and
`ghcr.io/runcove/cove-fedora-44-loaded`. Anybody can fetch them without a login. All dates and checksums are on their package pages
([Ubuntu 24.04](https://github.com/runcove/cove-images/pkgs/container/cove-ubuntu-2404-loaded),
[Debian 12](https://github.com/runcove/cove-images/pkgs/container/cove-debian-12-loaded),
[Fedora 44](https://github.com/runcove/cove-images/pkgs/container/cove-fedora-44-loaded)).

They hold the same as the other two, with these differences:

| System | Tool | What instead |
|---|---|---|
| Ubuntu 24.04 | Podman, Buildah, Skopeo | the release's own older versions: 4.9, 1.33 and 1.13 |
| Ubuntu 24.04 | Xfce, PipeWire | the release's own older versions: 4.18 and 1.0 |
| Debian 12 | Docker | the release's own older version, 20.10 |
| Debian 12 | buildx, `docker compose` | not there: Debian 12 has no package of either |
| Debian 12 | Podman, Buildah, Skopeo | the release's own older versions: 4.3, 1.28 and 1.9 |
| Debian 12 | Xfce, PipeWire | the release's own older versions: 4.18 and 0.3 |
| Fedora 44 | `ffmpeg` | Fedora's own `ffmpeg-free`: it lacks the formats that Fedora leaves out over patents, such as H.264 with x264 |
| Fedora 44 | the package of a command that isn't there | not there: Fedora's `command-not-found` needs PackageKit, a service that looks it up over the network. `dnf provides '*/bin/<command>'` finds it |
| Fedora 44 | AppArmor | SELinux, enforcing |

**One library in the Fedora image is not Fedora's:** x264, with which the desktop's viewer makes its video. It is the package
`x264-libs` of [RPM Fusion](https://rpmfusion.org)'s free archive, because Fedora leaves x264 out over patents. The recipe pins
that one file by version and checksum and checks RPM Fusion's signature. Neither the archive nor its key is in the image, so
`dnf upgrade` brings **no update for this library**; a newer image does. Its source, `x264-fedora-44-source.tar.gz`, is in
[the viewer's release](https://github.com/runcove/voxl/releases/tag/v0.4.1-cove.4-build.1). Without it only the viewer stops
working: `sudo dnf remove x264-libs`.

### Not inside: fetched on the first call

**Junie, Crush, OpenCode, Playwright's Chromium and Firefox are not in the images.** Only their commands are. The
first call of one says what it fetches, from which address and under whose terms, fetches it from there, checks
it and runs it. [The list](shared/large/AGENTS-AND-BROWSERS.md#not-in-the-image-fetched-from-the-maker-on-the-first-call)
has each one's maker, address, check and terms.

### Claude Code

**Claude Code is preinstalled, and it is not open source.** It is the unchanged program as Anthropic publishes it. Whoever uses it
does so under [Anthropic's terms](https://code.claude.com/docs/en/legal-and-compliance), with an account or key of their own. These
images are cove's; Anthropic did not make them and does not endorse them.

It doesn't update itself. In a VM that you keep, `sudo first-call --renew claude` fetches Anthropic's current stable version for every
user. [More about that](shared/large/AGENTS-AND-BROWSERS.md#in-the-image).

**Root may use it without its questions, if you ask for that.** As published, Claude Code refuses `--dangerously-skip-permissions` for
root, unless `IS_SANDBOX=1` says that the machine is a sandbox. These images set that in `/etc/environment`, for every login, command
over SSH and `cove exec`. Without the option it asks as always. With it, Claude Code can do and read everything in the VM, keys
too. To switch this off, take the line `IS_SANDBOX=1` out of `/etc/environment`: from the next login on, Claude Code refuses again.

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

`shared/large/fetch-base.sh` fetches the published small image and checks its signature. For an image of your own on
top of a loaded one, `BASE_WORKFLOW=publish-large.yml` in its `image.env` names the workflow that signs those. `shared/large/layer.sh` puts the stages in
`shared/large/stages/` on top, in a container and without root (for Fedora with the packages that `fedora-44-loaded/packages.lock` names;
`shared/large/lock-rpm.sh` renews it), and `shared/large/pack.sh` packs the result.
[build-large.yml](.github/workflows/build-large.yml) has the exact commands. Every download has its version and checksum in
`shared/large/pins/` or beside its stage.

## Build a small image

On Linux x86_64 (or on arm64, for an image that has `ARM64=yes` in its `image.env`), as an ordinary user with a range in `/etc/subuid` and `/etc/subgid`, with about
15 GB free. No VM, no KVM and no root is needed.

    shared/tools/agent.sh agent
    shared/build.sh <image> \
        --agent agent/cove-agent --agent-version <x.y.z> --agent-notices agent \
        --cove-version <x.y.z> --state <folder>

- **`<image>`** is the name of a folder here: `ubuntu-2604-slim`, `ubuntu-2404-slim`, `debian-13-slim`, `debian-12-slim`,
  `fedora-44-slim`, `rocky-10-slim` or `rocky-9-slim`.
- **`--agent` is cove's guest agent, only from a published cove release.** `shared/tools/agent.sh` gets it, with that
  release's `NOTICE`, `LICENSE` and `THIRD-PARTY-NOTICES`, from the addresses or the folder in `agent.env`, and
  compares every checksum. The agent runs as root in every VM.
- [mkosi](https://github.com/systemd/mkosi) 27.1 (commit `ecf7f5702bb2052b7a69cab3fe7d37bc3b9ad77b`) must be on `PATH`.
- Other tools: apt, dpkg, the archive's keyring (`ubuntu-keyring` or `debian-archive-keyring`; Ubuntu and Debian have both), systemd-repart, e2fsprogs, cpio, fdisk, python3-pefile,
  and Python 3.14 with numpy to pack the image (`--no-layout` leaves that out). For Fedora and Rocky, instead of the first three: curl, dnf5,
  rpm, gpg and createrepo-c.
- **The machine's host name must have at least 8 letters.** The finished disk is searched for it, and refused if it is there.

The result is in `<state>/image`, and as an OCI layout in `<state>/layout`.

| Path | What it is |
|---|---|
| `<image>/` | what is the image's own: its archive and date (`mkosi.conf`), its packages (`mkosi.images/slim/`), its name |
| `fedora-44-slim/packages.lock` | every package of Fedora's image, with its version and checksum. `shared/rpm/lock.sh fedora-44-slim` writes it anew, with the newest versions |
| `rocky-10-slim/packages.lock`, `rocky-9-slim/packages.lock` | the same for Rocky's images |
| `shared/rpm/` | what is different for a system with RPM packages |
| `shared/slim/` | the downloads, on top of the packages; both are kept between builds |
| `shared/arm64/` | what an arm64 build has of its own; its pins come from `update-pins.py --arm64` and `libraries.py --arm64`, in the versions of `shared/slim/pins/` |
| `shared/mkosi.conf`, `mkosi.extra/`, `mkosi.postinst.chroot`, `mkosi.finalize` | configuration, on top of the packages |
| `shared/seal/` | the last steps: sshd's configuration, no keys, nothing of whoever built it |
| `shared/tools/image-check.py` | reads the finished disk and refuses one with a key, a password, a login besides root or a changed console |
| `shared/tools/file-times.py` | gives what a build made a time from its content, so the same file looks the same in every image, and a changed one doesn't. What comes out of a package keeps the package's time |
| `shared/tools/disk-check.py` | searches the finished disk of every image, block by block, for keys, traces of the build, what each VM must have of its own, and files that differ from their packages. The builds stop at a find that `shared/disk-check.tsv` or, for the loaded images, `shared/large/disk-check.tsv` doesn't name with its reason. It also runs by hand on a published disk: `shared/tools/disk-check.py --image <image> golden.raw` |
| `<image>/apparmor-features` | what the image's kernel offers AppArmor, so its profiles are compiled during the build. After a kernel change, start a VM and copy `/var/cache/apparmor/*/.features` when it differs |
| `<image>/image.env` | what the shared scripts need to know about the image: its name, which is also the folder's, its system, its kernel package, and the description, licences and source that a registry shows |
| `shared/agent.env` | the guest agent to build with: version, and folder or address and checksum of each file |
| `cove-agent/` | that agent and its notices, unchanged from the cove release that `agent.env` names |
| `licences/sources.py` | downloads the source package of every package in an image, checked against the archive's signature; `licences/rpm-sources.py` does it for Fedora and Rocky |
| `licences/libraries.py` | collects the licence texts of the libraries inside the Go and Rust programs; run it after `update-pins.py` |
| `shared/night/` | works out a night's versions, says what a night may change, and lets exceptions for weaknesses end on their day. Its README says what doesn't move at night and how a bad night is taken back |
| `.github/changed.sh` | says which images a change is for; only those are built |
| `tests/` | the start test (`boot-test.sh`), and tests of the scripts |

## Where everything comes from

- **Ubuntu's or Debian's packages:** `Snapshot=` in the image's `mkosi.conf` fixes the archive at one moment, and apt checks every package
  against the archive's key.
- **Fedora's packages:** Fedora has no archive with dates, so `packages.lock` names every package with its sha256. The build takes
  exactly those, from Fedora's servers, and checks each against Fedora's key.
- **Rocky's packages:** the same way, with Rocky's servers and key. They keep every update of a point release, first in `pub` and
  after the next point release in `vault`.
- **Everything else** (mise and its tools, uv, Python, pip, Vault): `shared/slim/pins/` has one version and one
  sha256 each, and the build stops on any other bytes. `shared/tools/update-pins.py` moves them to the newest
  releases that are at least three days old.
- **Every image carries a list** of all of it with checksums, in its configuration under `sources`.

## Every night

All images, small and loaded, are built again every night with that day's versions, checked, and published if something in them is new.

- **Packages of the system** are those the distribution has that night. **Everything else** (mise's tools, uv, Python, Vault, Go,
  Node, Rust and so on) is the newest release that is at least three days old. The coding agents, the desktop's viewer and cove's
  guest agent don't move at night: a change to this recipe brings newer ones.
- **How old an image can be:** normally its newest date is last night's, or the last night on which something in it was new.
  It is older when its build didn't pass a check: then the image of the night before stays the newest, and the others still come
  out. GitHub starts the nightly run at about 01:17 UTC, often later. It leaves one out now and then, so there are two more
  times, 02:47 and 04:17 UTC; the night is built only once, and a red one is tried again once.
- **A single tool can stay behind** when a check refuses its new version, for instance because a library in it has no licence
  text, or because the new version has a serious weakness that the old one doesn't have. The rest of the image goes on without it.
  In Fedora and Rocky so does the whole list of packages when an update brings a new package along, until a person has looked.
- **Nobody reads the difference before a nightly image comes out.** The checks decide: the checksum of every download and
  its maker's signature where there is one, a start in a VM, and the searches for weaknesses, secrets and licences.
- **An existing VM doesn't change.** A new image is for new VMs; see [Updates](#updates).

**What went into an image** stands in its configuration under `sources`: every package and download with its version, the commit
of this repository, and `versions_sha256`, the checksum of that night's file of versions. The file is beside the image, under the
label `versions-<date>`. It is a tar file of the pins and package lists that differ from the commit, and `night.json` in it names the tools
that stayed behind, with the reason. To have the recipe of an image again, check out the commit and put the file in:

    oras pull ghcr.io/runcove/<name>:versions-<date>
    python3 shared/night/bundle.py take versions.tar

**Labels:** a date label never moves. The loaded images also have `latest`, which moves to the newest one once its signature was
checked. Whoever follows it should still check the signature, and use the checksum. **An image that turned out to be bad keeps its label
and its good signature:** [taken-back.tsv](shared/night/taken-back.tsv) names it, and `latest` goes back to the one before.

## Updates

**A VM made from one of these images does not update itself.** The system's automatic updates are switched off, and nothing
takes their place. Run `sudo apt update && sudo apt full-upgrade` in it regularly, or in Fedora and Rocky `sudo dnf upgrade`.

**In Ubuntu 24.04, one more command after each new kernel,** before the VM is stopped. Its normal kernel keeps the module for
compressed swap in a package of its own, which no update brings. Without it the VM has no swap after its next start:

    sudo apt install "linux-modules-extra-$(ls -v /usr/lib/modules | tail -n 1)"

That doesn't reach the programs that aren't packages of Ubuntu, Debian, Fedora or Rocky:

- **mise and its tools:** `sudo mise self-update && sudo mise upgrade`. It takes only releases that are at least three
  days old.
- **uv, its Python, pip, invoke and Vault** stay as they are in the image. A newer image brings newer ones.

In the loaded images also:

- **Rust:** `sudo rustup update`. Each user's `cargo install` goes to their own `~/.cargo/bin`, which a login shell looks in first.
- **The coding agents and the desktop's viewer** stay as they are in the image, and so do most programs fetched on the first call.
  [Which ones don't](shared/large/AGENTS-AND-BROWSERS.md), and what that means for the browsers, stands with their list.

## arm64

Every slim image is also built for arm64, with the same recipe. That build is for cove on a Mac with Apple's processors, and
only for that: cove can't start VMs on ARM servers yet. What differs is in `shared/arm64/`: the kernel's command line, the console
(hvc0) and the pins of what comes from outside the distribution's archive. Fedora's and Rocky's packages for arm64 are in a list of
their own, `packages.arm64.lock` (`shared/rpm/lock.sh <image> --arm64` renews it). The kernel is the distribution's, unpacked, as a
Mac starts nothing else. Debian 12's has the console's driver as a module, so its initrd brings that along.

The loaded images are prepared for it, and none is built yet: that needs arm64 files of the desktop's viewer. What their stages
fetch for arm64 stands in `shared/large/pins/arm64/`, `shared/large/pins/agents/arm64/` and, beside x86-64's, in
`shared/large/pins/agents/pins.json`, in the same versions as for x86-64.

**Its start test is emulated.** GitHub's ARM machines may offer no virtualization, so the image is started on a processor that
qemu imitates, on Linux. The log says so, and says it too if the machine had the real one. No build starts the image on a Mac.

One address has both types, with one signature that names both, and a Mac finds its own by itself.

## Check an image

Each image is signed by this repository's `publish.yml` on `main`, with GitHub's identity and no stored key.
With [cosign](https://github.com/sigstore/cosign) 3:

    cosign verify ghcr.io/<owner>/<name>@sha256:<checksum> \
        --certificate-oidc-issuer https://token.actions.githubusercontent.com \
        --certificate-identity https://github.com/<owner>/<repository>/.github/workflows/publish.yml@refs/heads/main

Take the owner and repository from the address of this page, not from an image's description. `<name>` is the image's name
above, for instance `cove-ubuntu-2604-slim`. Always use the checksum: a label can be moved.

The loaded images are signed by another file: for them, `publish-large.yml` takes the place of `publish.yml` in the line above.

## What isn't there yet

- A cove release that fetches these images from the registry.
- Loaded images for ARM, and other distributions.
- A build that gives the same bytes on every machine.

## Licence

Apache License 2.0 for the recipe ([LICENSE](LICENSE), [NOTICE](NOTICE)). The software in an image has its own
licences: [LICENCES.md](LICENCES.md) names those with a condition to know, and
[shared/large/LICENCES.md](shared/large/LICENCES.md) those that the loaded images add.

**One program in all the images is not open source: HashiCorp Vault** (the command `vault`), under the
[Business Source License 1.1](https://github.com/hashicorp/vault/blob/v2.2.3/LICENSE). You may use it, in production
too, and pass it on together with its licence text. You may not offer it to others in competition with the
vendor's paid versions. [LICENCES.md](LICENCES.md#hashicorp-vault-is-not-open-source) says more.

**The loaded images also hold Claude Code, which is not open source either:** [its own section](#claude-code) says under whose terms
it is used.

"Ubuntu" is a trademark of Canonical Ltd. This project is not made, approved or supported by Canonical.

**Debian** is a registered trademark owned by Software in the Public Interest, Inc. This project is not affiliated with
Debian, and not made or endorsed by the Debian project.

**Fedora** is a trademark of Red Hat, Inc. The Fedora image is based on Fedora, not made or endorsed by the Fedora Project.

**Rocky Linux** is a trademark of The Rocky Enterprise Software Foundation. The Rocky images are based on Rocky Linux, not made or
endorsed by the Foundation.

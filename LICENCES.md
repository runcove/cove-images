# Licences of what is in the images

The recipe in this repository is under the Apache License 2.0. An image holds software of others.
Each text is in the image itself. What follows holds for every image, unless it names one:

| Where in the image | What |
|---|---|
| `/usr/share/doc/<package>/copyright` | every Ubuntu or Debian package |
| `/usr/share/licenses/<package>/` | the licence texts of Fedora's and Rocky's packages |
| `/usr/share/doc/cove-tools/` | every program that is not a package, with its source's address |
| `/usr/share/doc/cove-tools/libraries.txt.xz` | the libraries built into the 19 Go and Rust programs: a line for each, and every text once (read it with `xzless`) |
| `/usr/share/doc/cove-box/` | the guest agent's notices, the source offer (`SOURCES`), and every package with its exact version and source (`packages.tsv`) |

The complete lists are [licences/ubuntu-2604-slim/packages.tsv](licences/ubuntu-2604-slim/packages.tsv) (592 packages),
[licences/ubuntu-2404-slim/packages.tsv](licences/ubuntu-2404-slim/packages.tsv) (596 packages),
[licences/debian-13-slim/packages.tsv](licences/debian-13-slim/packages.tsv) (532 packages),
[licences/debian-12-slim/packages.tsv](licences/debian-12-slim/packages.tsv) (540 packages),
[licences/fedora-44-slim/packages.tsv](licences/fedora-44-slim/packages.tsv) (479 packages),
[licences/rocky-10-slim/packages.tsv](licences/rocky-10-slim/packages.tsv) (404 packages) and
[licences/rocky-9-slim/packages.tsv](licences/rocky-9-slim/packages.tsv) (413 packages). Debian's and Rocky Linux 9's are from
31 December 2026, the others from 30 December. [licences/downloads.tsv](licences/downloads.tsv) has the 25 programs from
elsewhere, the same in all images, but for `pip` in Rocky Linux 9, which is Rocky's package there. `licences/list.py` makes the
others from an image.

[licences/program-sources.tsv](licences/program-sources.tsv) has the source of the programs under or with a
copyleft licence (`bat`, `delta`, `eza`, `mise`); `licences/sources.py` keeps a copy of it beside those of the packages,
and `licences/rpm-sources.py` does so for Fedora and Rocky.

## Libraries inside the Go and Rust programs

`licences/libraries.py` writes `libraries.txt.xz` into the pins: 19 programs, 2,676 libraries with their
versions, 1,205 different texts. The build stops when the file does not fit the pinned programs or a
library has no text, and an image without exactly this file is refused.

- **Which libraries:** for Go the module list inside the program; for Rust `cargo tree` with the project's
  lock file, for the target and features of its release, without what only a build or a test needs. The standard
  libraries of Go and Rust, and musl where it is built in, are in it. The list may name more than a program
  really holds: for Rust's standard library it has the parts for other systems too.
- **Which texts:** every licence and notice file in the library's package, which also has those of C code
  that a package brings along. 88 packages have none, but their repository has, at the commit they were made from.
- **By hand:** [licences/library-exceptions.tsv](licences/library-exceptions.tsv) says what upstream states for
  28 more. For five of them, `cache_control`, `clx`, `config-file`, `cx448` and `sigchld`, there is no
  text at all: their authors name only the licence (MIT or BSD), and the file repeats that and adds nothing.

## HashiCorp Vault is not open source

It is the one program in the image that isn't. The command `vault`, version 2.2.3, is under the Business Source
License 1.1. The licence text is in the image as `/usr/share/doc/cove-tools/vault/LICENSE` and at
[its source](https://github.com/hashicorp/vault/blob/v2.2.3/LICENSE). In short, and the text itself is what counts:

- **Allowed:** to copy it, change it and pass it on, each copy with the licence text; and to use it, in
  production too, also inside a company and its affiliates.
- **Not allowed:** to offer it to others, hosted or built into a product, in order to compete with the
  vendor's paid versions of it. The licence calls a paid product that overlaps much with those a competing one.
- **Later:** four years after a version came out, that version is under the Mozilla Public License 2.0.

The licensor is IBM, which HashiCorp belongs to. Whoever doesn't want it can delete `/usr/local/bin/vault`:
nothing in the image needs it.

## With a condition to know

| Program | Licence | What it means | Source |
|---|---|---|---|
| **Ubuntu as a whole** | Canonical's policy for its trademarks | Packages are unchanged except for the two deleted ZFS modules (below), but the selection and configuration are not Ubuntu's own image. The policy asks for Canonical's approval when a modified version is passed on under the name Ubuntu | [the policy](https://canonical.com/legal/intellectual-property-policy) |
| **Debian as a whole** | Debian's policy for its trademarks | Packages are unchanged, but the selection and configuration are cove's own. The policy allows true statements about Debian and asks for a clear word that this is not Debian's own. It also has rules for the name of a product | [the policy](https://www.debian.org/trademark) |
| **Fedora as a whole** | Fedora's guidelines for its trademarks | Packages are unchanged, but the selection and configuration are cove's own. The image's description says that it is based on Fedora, and not made or endorsed by the Fedora Project | [the guidelines](https://docs.fedoraproject.org/en-US/legal/trademarks/) |
| **Rocky Linux as a whole** | The Rocky Enterprise Software Foundation's policy for its trademarks | Packages are unchanged, but the selection and configuration are cove's own. The policy says that most uses of the name need the Foundation's written permission. The image's description says that it is based on Rocky Linux, and not made or endorsed by the Foundation | [the policy](https://rockylinux.org/legal/trademarks) |
| **eza** | EUPL 1.2 | Copyleft: whoever passes it on says where its source is. `/usr/share/doc/cove-tools/licences.tsv` does | its licence text |
| **`ansi_colours` in bat and delta, a shell script in mise** | LGPL 3.0 | Copyleft for that part: whoever passes it on says where its source is, and a user may change it and build the program again. The source of all three programs is open; `licences.tsv` and `libraries.txt.xz` give the addresses | their licence texts |
| **HashiCorp Vault** | Business Source License 1.1 | Not open source, see above | its licence text |
| **Libraries under MPL 2.0** in several programs | MPL 2.0 | Whoever passes them on says where their source is. `libraries.txt.xz` does | their licence texts |
| **GPL and LGPL packages**, the kernel among them | GPL, LGPL | Whoever passes them on offers the source. `SOURCES` in the image is that offer, for the packages and for other source that is built into them; `built-in-sources.tsv`, beside each image's `packages.tsv`, lists the latter, and `licences/sources.py` downloads it too | their copyright files |

**Firmware:** none, but for Debian 12: its kernel brings the package `firmware-linux-free`, small free firmware with its
source. No microcode package is installed. **Proprietary drivers:** none.
Of Ubuntu's archive the components *restricted* and *multiverse* are switched off for the build. The two that
are on, *main* and *universe*, hold software that is free and may be passed on
([Ubuntu's definition](https://wiki.ubuntu.com/Repositories)). Of Debian's archive only *main* is on: free software
([Debian's definition](https://www.debian.org/social_contract#guidelines)). Fedora's own repositories hold only software under
[licences that Fedora allows](https://docs.fedoraproject.org/en-US/legal/allowed-licenses/). A coding agent or a browser is in none of the images.

**The ZFS kernel module** is not included. It is open source (CDDL 1.0), but whether it may be passed on together
with the GPL kernel is disputed. Debian's, Fedora's and Rocky's kernels come without it. Ubuntu's kernel needs its package (`linux-main-modules-zfs` in
26.04, `linux-modules-<version>` with many other modules in 24.04), so that package is listed as installed, and the build
deletes its two modules, `zfs` and `spl`. A kernel update inside a VM brings
Ubuntu's own copy back.

## What the lists do not cover

- **`systemd-zram-generator` in Ubuntu 24.04 and Debian 12** is a Rust program, and these releases name only two of the
  sources built into it. `built-in-sources.tsv` has those two; the package's copyright file is what there is for the rest.
- **btop and fastfetch** (C and C++), **the Python that uv installs**, **pip** and **invoke** have libraries built
  in. The image carries the licence of each program, not of every library inside it.
- **Vault's web interface** is built into the program, and its JavaScript libraries are not in `libraries.txt.xz`: the program
  doesn't say which ones it holds. The notices that Vault's own build kept are inside the program, beside that code.
- C code inside a Rust library is covered by the licence files in that library's package, not checked file by
  file. The same goes for a notice that stands only in a source file.
- The syntax definitions and themes inside bat and delta: `bat --acknowledgements` shows theirs.
- **Software built into Fedora's and Rocky's packages from other packages** (static libraries, those of Rust and Go for example): RPM keeps
  no list of it. The License field of a package covers it too, and that is what `packages.tsv` has.
- `packages.tsv` gives the licences that a copyright file names (for Fedora and Rocky, the License field). The file itself is what counts:
  "refers to" and "see its copyright file" mean that it is free text and was not sorted by the script.

# Licences of what is in the image

The recipe in this repository is under the Apache License 2.0. An image holds software of others.
Each text is in the image itself:

| Where in the image | What |
|---|---|
| `/usr/share/doc/<package>/copyright` | every Ubuntu package |
| `/usr/share/doc/cove-tools/` | every program that is not a package, with its source's address |
| `/usr/share/doc/cove-tools/libraries.txt.xz` | the libraries built into the 18 Go and Rust programs: a line for each, and every text once (read it with `xzless`) |
| `/usr/share/doc/cove-box/` | the guest agent's notices, the source offer (`SOURCES`), and every package with its exact version and source (`packages.tsv`) |

The complete lists are [licences/ubuntu-2604-slim/packages.tsv](licences/ubuntu-2604-slim/packages.tsv) (592 Ubuntu packages, read from
an image with the archive of 26 December 2026) and [licences/downloads.tsv](licences/downloads.tsv)
(24 programs from elsewhere). `licences/list.py` makes the first one from an image.

[licences/program-sources.tsv](licences/program-sources.tsv) has the source of the programs under or with a
copyleft licence (`bat`, `delta`, `eza`, `mise`); `licences/sources.py` keeps a copy of it beside Ubuntu's.

## Libraries inside the Go and Rust programs

`licences/libraries.py` writes `libraries.txt.xz` into the pins: 18 programs, 2,242 libraries with their
versions, 1,014 different texts. The build stops when the file does not fit the pinned programs or a
library has no text, and an image without exactly this file is refused.

- **Which libraries:** for Go the module list inside the program; for Rust `cargo tree` with the project's
  lock file, for the target and features of its release, without what only a build or a test needs. The standard
  libraries of Go and Rust, and musl where it is built in, are in it. The list may name more than a program
  really holds: for Rust's standard library it has the parts for other systems too.
- **Which texts:** every licence and notice file in the library's package, which also has those of C code
  that a package brings along. 88 packages have none, but their repository has, at the commit they were made from.
- **By hand:** [licences/library-exceptions.tsv](licences/library-exceptions.tsv) says what upstream states for
  26 more. For five of them, `cache_control`, `clx`, `config-file`, `cx448` and `sigchld`, there is no
  text at all: their authors name only the licence (MIT or BSD), and the file repeats that and adds nothing.

## With a condition to know

| Program | Licence | What it means | Source |
|---|---|---|---|
| **Ubuntu as a whole** | Canonical's policy for its trademarks | Packages are unchanged except for the two deleted ZFS modules (below), but the selection and configuration are not Ubuntu's own image. The policy asks for Canonical's approval when a modified version is passed on under the name Ubuntu | [the policy](https://canonical.com/legal/intellectual-property-policy) |
| **eza** | EUPL 1.2 | Copyleft: whoever passes it on says where its source is. `/usr/share/doc/cove-tools/licences.tsv` does | its licence text |
| **`ansi_colours` in bat and delta, a shell script in mise** | LGPL 3.0 | Copyleft for that part: whoever passes it on says where its source is, and a user may change it and build the program again. The source of all three programs is open; `licences.tsv` and `libraries.txt.xz` give the addresses | their licence texts |
| **Libraries under MPL 2.0** in several programs | MPL 2.0 | Whoever passes them on says where their source is. `libraries.txt.xz` does | their licence texts |
| **GPL and LGPL packages**, the kernel among them | GPL, LGPL | Whoever passes them on offers the source. `SOURCES` in the image is that offer, for the packages and for other source that is built into them; [licences/ubuntu-2604-slim/built-in-sources.tsv](licences/ubuntu-2604-slim/built-in-sources.tsv) lists the latter, and `licences/sources.py` downloads it too | their copyright files |

**Firmware:** none. No firmware or microcode package is installed. **Proprietary drivers:** none.
The archive's components *restricted* and *multiverse* are switched off for the build. The two that
are on, *main* and *universe*, hold software that is free and may be passed on
([Ubuntu's definition](https://wiki.ubuntu.com/Repositories)). A coding agent or a browser is not in this image.

**HashiCorp Vault** is not included, because its licence (Business Source License 1.1) is not open source.

**The ZFS kernel module** is not included. It is open source (CDDL 1.0), but whether it may be passed on together
with the GPL kernel is disputed. Ubuntu's kernel needs its package (`linux-main-modules-zfs`), so that package is
listed as installed, and the build deletes its two modules, `zfs` and `spl`. A kernel update inside a VM brings
Ubuntu's own copy back.

## What the lists do not cover

- **btop and fastfetch** (C and C++), **the Python that uv installs**, **pip** and **invoke** have libraries built
  in. The image carries the licence of each program, not of every library inside it.
- C code inside a Rust library is covered by the licence files in that library's package, not checked file by
  file. The same goes for a notice that stands only in a source file.
- The syntax definitions and themes inside bat and delta: `bat --acknowledgements` shows theirs.
- `packages.tsv` gives the licences that a copyright file names. The file itself is what counts:
  "refers to" and "see its copyright file" mean that it is free text and was not sorted by the script.

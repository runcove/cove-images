# Licences of what is in the image

The recipe in this repository is under the Apache License 2.0. An image holds software of others.
Each text is in the image itself:

| Where in the image | What |
|---|---|
| `/usr/share/doc/<package>/copyright` | every Ubuntu package |
| `/usr/share/doc/cove-tools/` | every program that is not a package, with its source's address |
| `/usr/share/doc/cove-box/` | the guest agent's notices, the source offer (`SOURCES`), and every package with its exact version and source (`packages.tsv`) |

The complete lists are [licences/packages.tsv](licences/packages.tsv) (592 Ubuntu packages, read from
an image with the archive of 26 December 2026) and [licences/downloads.tsv](licences/downloads.tsv)
(24 programs from elsewhere). `licences/list.py` makes the first one from an image.

## With a condition to know

| Program | Licence | What it means | Source |
|---|---|---|---|
| **Ubuntu as a whole** | Canonical's policy for its trademarks | Packages are unchanged except for the two deleted ZFS modules (below), but the selection and configuration are not Ubuntu's own image. The policy asks for Canonical's approval when a modified version is passed on under the name Ubuntu | [the policy](https://canonical.com/legal/intellectual-property-policy) |
| **eza** | EUPL 1.2 | Copyleft: whoever passes it on says where its source is. `/usr/share/doc/cove-tools/licences.tsv` does | its licence text |
| **GPL and LGPL packages**, the kernel among them | GPL, LGPL | Whoever passes them on offers the source. `SOURCES` in the image is that offer | their copyright files |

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

- Programs written in Go or Rust, and the Python that uv installs, have libraries built in. The
  image carries the licence of each program, not of every library inside it.
- `packages.tsv` gives the licences that a copyright file names. The file itself is what counts:
  "refers to" and "see its copyright file" mean that it is free text and was not sorted by the script.

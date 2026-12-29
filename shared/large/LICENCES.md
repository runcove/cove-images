# Licences of what the large images add

[LICENCES.md](../../LICENCES.md) says what holds for the base. The stages here add, the same in both systems:

| What | Licence | Where its text is in the image |
|---|---|---|
| act, bun, Helm, hyperfine, just, k9s, kubectl, lazygit, OpenTofu, pnpm, watchexec, and the 1,571 libraries in them | each in the file | `/usr/share/doc/cove-tools/large-libraries.txt.xz` |
| Go, Node, Python (`pins/mise.lock` has the versions) | BSD-3-Clause; MIT; PSF-2.0 | in the program's folder under `/usr/local/share/mise/installs/` |
| Rust 1.101.0 | MIT or Apache-2.0 | in Rust's own folder |
| keyring and what it needs, pip (`pins/keyring.txt`, `pins/pip.txt`) | each in the package | the `.dist-info` folders beside them |
| the desktop's viewer and screen server | GPL-2 and later for the viewer, MIT for the screen server | `/usr/share/doc/cove-desktop/`, with the address of the source |
| packages of the distribution | each its own | `/usr/share/doc/<package>/copyright` |

`libraries.py` writes `pins/libraries.txt.xz`: 11 programs, 1,185 different texts. The build stops when it does not fit
the pins. Two programs are under licences that ask for their source: OpenTofu (MPL-2.0) and the libraries bun links
(LGPL-2); the file has the address of each source.

Not listed one by one: the JavaScript packages inside pnpm, the libraries built into Python, and those inside Rust's
own programs.

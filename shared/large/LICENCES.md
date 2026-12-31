# Licences of what the large images add

[LICENCES.md](../../LICENCES.md) says what holds for the base. The stages here add, the same in every system:

| What | Licence | Where its text is in the image |
|---|---|---|
| act, bun, Helm, hyperfine, just, k9s, kubectl, lazygit, OpenTofu, pnpm, rustup, watchexec, and the libraries in them; the npm packages beside pnpm | each in the file | `/usr/share/doc/cove-tools/large-libraries.txt.xz` |
| Go, Node (`pins/mise.lock` has the versions) | BSD-3-Clause; MIT | in the program's folder under `/usr/local/share/mise/installs/` |
| Python, and the libraries built into it | PSF-2.0; each in the file | the same file |
| Rust 1.101.0, and the libraries in its programs | MIT or Apache-2.0; each in the list | its makers' own texts and list: `/usr/share/doc/cove-tools/rust/`; what that list leaves out, such as OpenSSL in cargo: the same file |
| keyring and what it needs, pip (`pins/keyring.txt`, `pins/pip.txt`) | each in the package | the `.dist-info` folders beside them |
| the desktop's viewer and screen server | GPL-2 and later for the viewer, MIT for the screen server | `/usr/share/doc/cove-desktop/`, with the address of the source |
| packages of the distribution | each its own | `/usr/share/doc/<package>/copyright`, in Fedora `/usr/share/licenses/<package>/` |
| in Fedora only: `x264-libs`, a package of RPM Fusion | GPL-2.0-or-later | `/usr/share/doc/x264/COPYING`, and `/usr/share/doc/cove-desktop/voxl/SOURCES` with the address of the source |

`libraries.py` writes `pins/libraries.txt.xz`: 14 programs, 2,064 different libraries, 1,502 different texts. The build stops when it does not fit
the pins. Some licences ask for the source, or for word of where it is: OpenTofu (MPL-2.0), the libraries bun links
(LGPL-2) and Berkeley DB in Python (Sleepycat). The file has the address of each source; for every library in Python
also its checksum. An npm package's source is `https://registry.npmjs.org/<package>/<version>`.

# Licences of the coding agents in the large images

**Claude Code is not open source.** It is in the image unchanged, as [Anthropic's terms for products](https://code.claude.com/docs/en/legal-and-compliance)
allow, and whoever uses it does so under Anthropic's terms. No licence of the others forbids passing a program on. In the image, `/usr/share/doc/cove-agents/` has a folder with each
agent's own licence, `parts.tsv` for the npm packages, and `libraries.txt.xz` (read it with `xzless`)
for the libraries that are built into the ready-made programs: a line for each, and every text once. `versions.txt` names the agents' versions.

| Program | Licence | Built-in libraries | Texts |
|---|---|---|---|
| Codex | Apache-2.0 | Rust's, also those in the ripgrep that it brings | its folder, `libraries.txt.xz` |
| Goose | Apache-2.0 | Rust's | its folder, `libraries.txt.xz` |
| agent-browser | Apache-2.0 | Rust's | its folder, `libraries.txt.xz` |
| agent-desktop | Apache-2.0 | Rust's | its folder, `libraries.txt.xz` |
| Gemini CLI | Apache-2.0 | npm packages | `parts.tsv`; for packages without a text, `libraries.txt.xz` |
| pi | MIT | npm packages | the same |
| Claude Code | Anthropic's terms, not open source | not listed here | its folder |

## With a condition to know

| Part | Licence | What it means | Where |
|---|---|---|---|
| Bubblewrap in Codex, a program of its own (`bwrap`) | LGPL-2.0-or-later | Whoever passes it on offers its source | [Codex's source](https://github.com/openai/codex), tag `rust-v<version>`, `codex-rs/vendor/bubblewrap`; its text is in `libraries.txt.xz` |
| GLib, GStreamer and libintl for Codex's voice mode, as separate shared libraries | LGPL-2.1-or-later | The same, and a user may put a changed library in their place | `NOTICE.md`, `licenses` and `sources.json` (addresses and checksums of the source) in `codex-resources/voice` of Codex's package |
| `ansi_colours` in Goose | LGPL-3.0-or-later | Whoever passes it on says where its source is, and a user may change it and build Goose again; all of Goose's source is open | `libraries.txt.xz`: the text, and how a library's source address is made |
| `symphonia` and its parts in Codex and Goose; `option-ext` in Codex, Goose and agent-browser; `colored` in Goose; `nucleo` in Codex; Rust's `fortanix-sgx-abi`, which is for another system | MPL-2.0 | Whoever passes them on says where their source is | the same; `nucleo` is from [its repository](https://github.com/helix-editor/nucleo) |
| axe-core in agent-browser (`axe.min.js`) | MPL-2.0 | The same | [its repository](https://github.com/dequelabs/axe-core); the text is in `libraries.txt.xz` |

Where a library gives a choice, the freer licence is used here: BSD-3-Clause for libcap in `bwrap` and for zstd,
Apache-2.0 for `self_cell`, the Academic Free License 2.1 for D-Bus in Goose. The GPL-3.0 text in Codex's
`rust-stemmers` is for a word list of that library's tests, which is not in the program.

## How the list is made

[agent-libraries.py](../../agent-libraries.py) reads the lock file of exactly the released version. What no lock file
names is in [agent-library-parts.tsv](../../agent-library-parts.tsv): V8, which is in Codex's `codex-code-mode-host`,
with what is built into it. For a library without a text,
[agent-library-exceptions.tsv](../../agent-library-exceptions.tsv) says what upstream states. The list may name more
than a program holds. C code inside a Rust library is covered by the licence files in that library's package, not
checked file by file.

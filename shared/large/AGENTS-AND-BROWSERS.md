# Coding agents and browsers in the large images

## In the image

Codex, Gemini CLI, Goose, agent-browser and agent-desktop (Apache-2.0); pi (MIT). Their versions, and all others on this page, are in
[pins/agents](pins/agents): `pins.json`, and `package.json` for the three from npm. In the image's `/usr/share/doc/cove-agents/` are:

- `versions.txt`: the version of each agent in this image;
- their own licence texts, a folder for each;
- `parts.tsv`: the npm packages they bring, with each one's licence and where its text is;
- `libraries.txt.xz` (read it with `xzless`): the libraries built into the ready-made programs Codex, Goose, agent-browser and
  agent-desktop, a line for each and every text once, and the texts of the six packages that bring none.
  [agent-libraries.py](agent-libraries.py) writes it from the lock files of exactly these versions.

**How they are checked when an image is built:** each file by its checksum. Goose, agent-browser and agent-desktop also by the
statement that their maker's release workflow signed about the files it built ([pins/agents/signed](pins/agents/signed)); agent-browser is three npm packages (the program for x86-64, the one for arm64, and the skills), each with a statement
of its own. For the npm packages npm's
signature on the name, the version and the checksum in our lock file, with npm's public key from [pins.py](stages/agents/pins.py).
The lock file may name only npm's own address of each version, and what npm then installed is compared with it. npm's own command
(`npm audit signatures`) is asked too; it checks that version in the registry, not the file that was installed. The signature says that
npm published the version, not who wrote it.

**Newer versions of the agents and of the programs below** come by a pull request. [update-agents.py](update-agents.py) writes it: every program, or only
those named, to its newest version that is out for three days. It checks each maker's signature as the build does, leaves out
what doesn't pass, and says what a person should look at. A new major version has to be asked for (`update-agents.py opencode=<version>`).

**Back to an older version,** after a bad release: the command never does that, and it takes nothing that is younger than three days. It is an ordinary
change to the pins. `git checkout <commit before> -- shared/large/pins/agents` brings back all of them as they were, with checksums, signatures and
licence texts. (agent-browser before 0.45 was one package: back to that, `stages/agents` has to go back too, and the build says so.) To keep the others, run `update-agents.py <those>` afterwards. And name the bad version in
[not-these.tsv](../night/not-these.tsv), so that the command passes over it.

**Claude Code** is in the image too, and it isn't open source: whoever uses it accepts
[Anthropic's terms](https://code.claude.com/docs/en/legal-and-compliance). It is the unchanged file from `downloads.claude.ai`, checked by its
SHA-256 and Anthropic's signature when the image is built, in `/opt/cove/first-call/claude` for every user. Everybody signs in with an account or key of
their own. Anthropic did not make these images and does not endorse them.

**A newer Claude Code:** it does not update itself. A new image brings a newer one, and in a VM that you keep, root fetches it for every user:

    sudo first-call --renew claude

- It takes the version that Anthropic calls "stable", as soon as Anthropic does. The version and the checksum come from Anthropic's
  manifest of that release, whose signature must be by the key with the fingerprint in [claude.env](stages/agents/first-call/claude.env).
- A version older than the one in the VM is refused, also when it is rightly signed.
- The new version has to start and say its version before it takes the old one's place. If anything goes wrong, the old one stays.
- Sessions that are open go on with the old version, which stays until the next `--renew`. New ones start the new version.

Codex also brings its own copies of Bubblewrap (LGPL-2.0-or-later) and, for its voice mode, of GLib, GStreamer and libintl (LGPL-2.1-or-later) as
separate files. Their texts and the addresses of their sources are in its folder under `/opt/cove/agents/npm`, in `codex-resources/voice`;
Bubblewrap's source is in [Codex's own](https://github.com/openai/codex), under the tag `rust-v<version>` in `codex-rs/vendor/bubblewrap`.

## Not in the image: fetched from the maker on the first call

The command is there. Its first call says what it fetches, from where and under which terms, fetches it and runs it.

| Command | Maker | Address | Checked by | Terms |
|---|---|---|---|---|
| `junie` | JetBrains | `github.com/JetBrains/junie` | SHA-256; JetBrains signs nothing for it | [JetBrains' terms](https://www.jetbrains.com/legal/docs/terms/jetbrains-ai-service/) |
| `crush` | Charmbracelet | `github.com/charmbracelet/crush` | SHA-256, on the list that Charmbracelet's release workflow signed (checked when the image is built) | [FSL-1.1-MIT](https://github.com/charmbracelet/crush/blob/main/LICENSE.md) |
| `opencode` | Anomaly | `github.com/anomalyco/opencode` | SHA-256; Anomaly signs nothing for it | [MIT](https://github.com/anomalyco/opencode/blob/HEAD/LICENSE) |
| `chromium`, `chromium-headless-shell` | Google, served by Playwright | `cdn.playwright.dev` | SHA-256 | [Google Chrome's terms](https://www.google.com/chrome/terms/) |
| `firefox`, also the desktop's Web Browser | Mozilla | the current one, at least the one in `pins.json`, `archive.mozilla.org` | Mozilla's signature on its list of SHA-256 checksums | [Firefox's terms](https://www.mozilla.org/about/legal/terms/firefox/) |

- **Who gets it:** what root fetches is in `/opt/cove/first-call`, for every user. What another user fetches is in that user's
  `~/.local/share/cove/first-call`, for that user alone: nobody can change what somebody else runs.
- **On Ubuntu the three browsers are always root's.** AppArmor there limits user namespaces, which a browser's sandbox is made of. A
  profile gives them to the browsers in `/opt/cove/first-call` alone. A profile for a place in somebody's home would give
  them to whatever that user puts there, and so end the limit for everybody. So a user's first call has root fetch the
  browser, for every user, through a sudo rule for exactly these three commands. Where sudo is refused, it says what root has to run.
- **Newer versions:** Firefox updates itself in a user's own copy; root's shared copy doesn't, and root renews it with `first-call --renew firefox`.
  The others in the table stay at the version there, Chromium without any security updates, until a new image brings newer ones or
  somebody installs one in its maker's own way. For a browser that is, as root, `apt install ./google-chrome-stable_current_amd64.deb` with
  [Google's package](https://www.google.com/chrome/), or [Mozilla's archive](https://www.mozilla.org/firefox/all/) unpacked to `/opt/firefox`.
  Ubuntu's own profiles know both places.
  Every new image takes the Chromium of the newest Playwright release that is at least three days old.
- **Root** runs only what is in `/opt/cove/first-call`, also when its `HOME` is a user's (after `sudo -E`, for example).
- **When something is wrong** (no internet, wrong checksum or signature) nothing is installed, the command says so and fails. The next call tries again.
- **Beforehand:** `systemctl enable --now cove-first-call` fetches all of them for every user, after the network is up. It is off by default.
- The versions and checksums are in [pins.json](pins/agents/pins.json), and each maker's address is fixed in [pins.py](stages/agents/pins.py), the rest of what the command knows in [stages/agents/first-call](stages/agents/first-call).

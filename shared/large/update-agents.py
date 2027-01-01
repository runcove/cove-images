#!/usr/bin/env python3
"""update-agents.py: newer coding agents and first-call programs, for a pull request.

Usage: update-agents.py                       every program to its newest version
       update-agents.py goose claude          only these
       update-agents.py opencode=2.0.3        exactly this version: for a new major one, or not the newest
       with --without-texts: leave out the licence texts at the end (they need cargo and several minutes)

Linux, needs the network, npm and gpg. It writes pins/agents: pins.json, package.json and its lock file, the makers' signed
statements (signed/) and the licence texts. The newest version is the highest one that is out for COOLDOWN_HOURS, without
a change of the major number: such a one is only named, since somebody should read first what changes. It never takes a younger or an
older version, also not when asked: the signed statements say who built a file, not that it is the one to have today. How a program goes
back: AGENTS-AND-BROWSERS.md.

Each program goes alone. Where a file, a checksum or the maker's signature is missing or wrong, or the licence is another one, that one
stays as it is, is named at the end, and the exit code is 1. The signatures are checked by the same lines as in the build (stages/agents).
Firefox isn't here: its first call takes the current one. Nothing of what is fetched is run.
"""
import base64
import concurrent.futures
import datetime
import gzip
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

sys.dont_write_bytecode = True  # a folder __pycache__ in the stage would go into the image
HERE = pathlib.Path(__file__).resolve().parent
PINS, STAGE = HERE / "pins/agents", HERE / "stages/agents"
_spec = importlib.util.spec_from_file_location("agent_pins", STAGE / "pins.py")
agent_pins = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agent_pins)
_spec = importlib.util.spec_from_file_location("libraries", HERE.parent.parent / "licences/libraries.py")
libraries = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(libraries)
COOLDOWN_HOURS = 72
NPM = "https://registry.npmjs.org/"
CLAUDE = "https://downloads.claude.ai/claude-code-releases"
TOKEN = os.environ.get("VERSIONS_TOKEN", "")  # as in update-pins.py: only for GitHub's limit of questions an hour
GITHUB = ("goose", "agent-desktop", "crush", "opencode", "junie")
CHROMIUM = ("chromium", "chromium-headless-shell")
# What install.sh takes out of each archive
HOLDS = {"goose": ["./goose"], "agent-desktop": ["agent-desktop", "agent-desktop-linux-clipboard-owner"],
         "agent-browser": ["package/bin/agent-browser"]}
# and out of the package with agent-browser's skills and licences
SKILLS = ["package/LICENSE", "package/README.md", "package/package.json", "package/skill-data/core/SKILL.md", "package/skills/agent-browser/SKILL.md",
          "package/cli/src/native/a11y/LICENSE-axe-core.txt"]
# Each one's own licence in its source: repository, tag, file. Claude Code's is in its npm package; Chromium has Google's terms on
# a web page, which no version names.
LICENCES = {"goose": ("aaif-goose/goose", "v{}", "LICENSE"), "agent-desktop": ("vercel-labs/agent-desktop", "v{}", "LICENSE"),
            "agent-browser": ("vercel-labs/agent-browser", "v{}", "LICENSE"), "crush": ("charmbracelet/crush", "v{}", "LICENSE.md"),
            "opencode": ("anomalyco/opencode", "v{}", "LICENSE"), "junie": ("JetBrains/junie", "{}", "LICENSE.md"),
            "codex": ("openai/codex", "rust-v{}", "LICENSE"), "gemini": ("google-gemini/gemini-cli", "v{}", "LICENSE"), "pi": ("earendil-works/pi", "v{}", "LICENSE")}
PROGRAMS = (*agent_pins.NPM, *GITHUB, "agent-browser", "claude", *CHROMIUM)


class Stays(Exception):
    """Why a program stays at its version."""


def get(url):
    headers = {"User-Agent": "cove-pins", "Accept-Encoding": "gzip"}
    request = urllib.request.Request(url, headers=headers)
    if url.startswith("https://api.github.com/") and TOKEN:
        request.add_unredirected_header("Authorization", f"Bearer {TOKEN}")  # For this server only.
    with urllib.request.urlopen(request, timeout=60) as r:
        data = r.read()
        return gzip.decompress(data) if r.headers.get("Content-Encoding") == "gzip" else data


def ask(url):
    return json.loads(get(url))


def number(version):
    return tuple(int(n) for n in version.split("."))


def when(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def limit():
    return datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=COOLDOWN_HOURS)


def choose(name, old, offered, asked, say, majors=True):
    """The version to take out of {version: when it came out}: the one asked for, or the highest that is old enough.
    Without majors the first number has no meaning of its own."""
    bad = not_these()
    offered = {v: t for v, t in offered.items() if re.fullmatch(agent_pins.VERSION, v)}
    if why := bad.get((name, asked)):
        raise Stays(f"not-these.tsv names {asked}: {why}")
    if asked:
        if asked not in offered:
            raise Stays(f"its maker offers no {asked}")
        if number(asked) < number(old):
            raise Stays(f"{asked} is older. It never goes back by this command: see AGENTS-AND-BROWSERS.md")
        if when(offered[asked]) > limit():
            raise Stays(f"{asked} is not out for {COOLDOWN_HOURS} hours yet")
        return asked
    if (name, "*") in bad:
        return old
    ready = [v for v, t in offered.items() if (name, v) not in bad and when(t) <= limit() and number(v) >= number(old)]
    if more := [v for v in ready if majors and number(v)[0] != number(old)[0]]:
        v = max(more, key=number)
        say(f"{v} is a new major version: read what changes, then ask for it by name and version")
    return max([v for v in ready if v not in more], key=number, default=old)


def address(name, processor, version):
    return agent_pins.ADDRESSES[name][agent_pins.FILES.index(processor)].replace("{}", version)


def not_these():
    """{(program, version or *): reason}: shared/night/not-these.tsv counts for a person's pull request too."""
    lines = (HERE.parent / "night/not-these.tsv").read_text().splitlines()
    return {tuple(row[:2]): row[2] for row in (line.split("\t") for line in lines if line and not line.startswith("#"))}


def licence(name, version):
    if name == "claude":
        with tarfile.open(fileobj=io.BytesIO(get(f"{NPM}@anthropic-ai/claude-code/-/claude-code-{version}.tgz"))) as tar:
            return tar.extractfile("package/LICENSE.md").read()
    repo, tag, file = LICENCES[name]
    return get(f"https://raw.githubusercontent.com/{repo}/{tag.format(version)}/{file}")


def same_licence(name, old, new, asked, say):
    """Another kind of licence, or other words where the kind isn't known, holds a version until somebody asks for it by name."""
    if name in CHROMIUM:
        return
    try:
        was, now = licence(name, old), licence(name, new)
    except (OSError, LookupError, tarfile.TarError) as e:
        raise Stays(f"{new}: its licence is not where it was: {e}") from e
    # A new year, or a new version in an address, is no change.
    words = [re.sub(r"[\d\W_]+", " ", text.decode(errors="replace")).strip() for text in (was, now)]
    if words[0] == words[1]:
        return
    a, b = libraries.kinds(was), libraries.kinds(now)
    if (a != b or not a) and not asked:
        raise Stays(f"{new} has another licence: {' and '.join(sorted(a)) or 'its own'} before, {' and '.join(sorted(b)) or 'its own'} now. Read it, then ask for this version by name")
    say(f"LOOK: {new} has other words in its licence. stages/agents/licences may need the new text")


def megabytes(size):
    return f"{round(size / 1e6)} MB"


def repository(name):
    return "/".join(agent_pins.ADDRESSES[name][0].split("/")[3:5])


def from_github(name, pin, asked, say):
    """A release that has the two files at their fixed addresses."""
    old, repo = pin["version"], repository(name)
    offered, files = {}, {}
    for r in ask(f"https://api.github.com/repos/{repo}/releases?per_page=100"):
        version = re.sub(r"^v", "", r["tag_name"])
        assets = {a["browser_download_url"]: a for a in r["assets"]}
        mine = {p: assets.get(address(name, p, version)) for p in agent_pins.PROCESSORS}
        if not r["draft"] and not r["prerelease"] and all(mine.values()):
            # A file can be put there after the release, or changed.
            offered[version], files[version] = max([r["published_at"]] + [a["updated_at"] for a in mine.values()]), mine
    if old not in offered and not offered:
        raise Stays(f"no release of {repo} has its two files")
    version = choose(name, old, offered, asked, say, majors=repo != "JetBrains/junie") # whose numbers are 4171.6: a build
    if version == old:
        return pin
    new = pin | {"version": version, "size": megabytes(files[version]["x86_64"]["size"])}
    for p, a in files[version].items():
        sha = re.fullmatch("sha256:([0-9a-f]{64})", a.get("digest") or "")
        if not sha:
            raise Stays(f"GitHub names no SHA-256 for {a['name']}")
        new[p] = {"url": a["browser_download_url"], "sha256": sha[1]}
    return new


def npm_versions(name):
    """({version: when it came out}, {version: its entry}); what its maker has withdrawn or tagged as older than "latest" aside."""
    about = ask(NPM + name.replace("/", "%2f"))
    latest = about["dist-tags"]["latest"]
    return {v: about["time"][v] for v, e in about["versions"].items() if "deprecated" not in e
            and re.fullmatch(agent_pins.VERSION, v) and number(v) <= number(latest)}, about["versions"]


def agent_browser(pin, asked, say):
    """Three packages of one version. One that isn't there for all of them yet, or that one of them has withdrawn, doesn't count."""
    of = {package: npm_versions(package) for package in agent_pins.npm_files(pin)}
    everywhere = set.intersection(*(set(times) for times, _ in of.values()))
    version = choose("agent-browser", pin["version"], {v: max((times[v] for times, _ in of.values()), key=when) for v in everywhere}, asked, say)
    if version == pin["version"]:
        return pin
    return {"version": version} | {part: {"url": address("agent-browser", part, version), "sha512": entries[version]["dist"]["integrity"].removeprefix("sha512-")}
                                   for part, (_, entries) in zip(agent_pins.FILES, of.values(), strict=True)}


def claude(pin, asked, say, work):
    """npm says when a version came out; the files and the signed list of them are at Anthropic's."""
    offered, _ = npm_versions("@anthropic-ai/claude-code")
    version = choose("claude", pin["version"], offered, asked, say)
    if version == pin["version"]:
        return pin
    env = (STAGE / "first-call/claude.env").read_text()
    finger = re.search(r"FINGERPRINT=(\w+)", env)[1]
    for f in ("manifest.json", "manifest.json.sig"):
        (work / f).write_bytes(get(f"{CLAUDE}/{version}/{f}"))
    signed_by(work, STAGE / "first-call/claude.asc", finger, work / "manifest.json.sig", work / "manifest.json")
    manifest = json.loads((work / "manifest.json").read_text())
    if manifest["version"] != version:
        raise Stays(f"the signed list of {version} is that of {manifest['version']}")
    if when(manifest["buildDate"]) > limit():
        raise Stays(f"{version} was built on {manifest['buildDate']}, not {COOLDOWN_HOURS} hours ago")
    new = pin | {"version": version}
    for p, platform in zip(agent_pins.PROCESSORS, ("linux-x64", "linux-arm64"), strict=True):
        new[p] = {"url": address("claude", p, version), "sha256": manifest["platforms"][platform]["checksum"]}
    if size := manifest["platforms"]["linux-x64"].get("size"):
        new["size"] = "about " + megabytes(size)
    return new


def signed_by(work, key, finger, signature, file):
    home = work / "gpg"
    home.mkdir(mode=0o700, exist_ok=True)
    gpg = ["gpg", "--homedir", home, "--batch", "-q"]
    try:
        subprocess.run([*gpg, "--import", key], check=True, capture_output=True)
        done = subprocess.run([*gpg, "--status-fd", "1", "--verify", signature, file], check=False, capture_output=True, text=True)
    finally:
        subprocess.run(["gpgconf", "--homedir", home, "--kill", "all"], check=False, capture_output=True)
    if done.returncode or not re.search(rf"(?m)^\[GNUPG:\] VALIDSIG .* {finger}$", done.stdout):
        raise Stays(f"{file.name} is not signed by {finger}")


def chromium(pins, asked, say):
    """Both browsers, in the version that the newest Playwright names. Nobody signs them: their checksum is that of what comes now."""
    offered, entries = npm_versions("playwright-core")
    newest = max((v for v, t in offered.items() if when(t) <= limit()), key=number)
    dist = entries[newest]["dist"]
    data = get(f"{NPM}playwright-core/-/playwright-core-{newest}.tgz")
    if "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode() != dist["integrity"]:
        raise Stays(f"playwright-core {newest} does not have npm's checksum")
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        named = {b["name"]: b.get("browserVersion") for b in json.load(tar.extractfile("package/browsers.json"))["browsers"]}
    out = {}
    for name in CHROMIUM:
        pin, version = pins[name], named[name]
        if asked and asked != version:
            raise Stays(f"Playwright {newest} names {version}, not {asked}")
        if version == pin["version"] or not asked and (name, "*") in not_these():
            continue
        if why := not_these().get((name, version)):
            raise Stays(f"not-these.tsv names {version}: {why}")
        if number(version) < number(pin["version"]):
            raise Stays(f"Playwright {newest} names the older {version}")
        day = when(offered[newest])
        new = pin | {"version": version, "date": f"{day.day} {day:%B %Y}"}
        for p in agent_pins.PROCESSORS:
            url = address(name, p, version)
            data = get(url)
            new[p] = {"url": url, "sha256": hashlib.sha256(data).hexdigest()}
            if p == "x86_64":
                new["size"] = megabytes(len(data))
        out[name] = new
    if out:
        say(f"Playwright {newest} names {named['chromium']}")
    return out


def npm_lock(dependencies, before, work):
    """A lock file from nothing: these versions, and the newest of everything they need that was there at that time."""
    folder = pathlib.Path(tempfile.mkdtemp(dir=work))
    package = json.loads((PINS / "package.json").read_text()) | {"dependencies": dependencies}
    (folder / "package.json").write_text(json.dumps(package, separators=(",", ":")))
    done = subprocess.run(["npm", "install", "--package-lock-only", "--ignore-scripts", "--no-fund", "--no-audit", "--registry", NPM, f"--before={before.isoformat()}"],
                          cwd=folder, check=False, capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(work)})
    if done.returncode:
        raise Stays(f"npm: {' '.join(done.stderr.split())[-300:]}")
    return folder


def from_npm(names, asked, staged, work, say):
    """Codex, Gemini CLI and pi share a lock file: together, and if that doesn't go, one after the other."""
    have = agent_pins.versions(PINS)
    wanted, held = {}, {}
    for name in names:
        try:
            v = choose(name, have[name], npm_versions(agent_pins.NPM[name])[0], asked.get(name), lambda text, name=name: say(f"{name}: {text}"))
            if v != have[name]:
                same_licence(name, have[name], v, asked.get(name), lambda text, name=name: say(f"{name}: {text}"))
                wanted[name] = v
        except (Stays, OSError, ValueError, LookupError) as e:
            held[name] = reason(e)
    def take(some):
        folder = npm_lock({agent_pins.NPM[n]: (have | some)[n] for n in agent_pins.NPM}, limit(), work)
        npm_signed(folder, staged)
        for f in ("package.json", "package-lock.json", "signed/npm.json"):
            shutil.copyfile(folder / f, staged / f)
    try:
        if wanted:
            take(wanted)
    except Stays as together:
        good = {}
        for name, v in wanted.items():
            try:
                take(good | {name: v})
                good[name] = v
            except Stays as e:
                held[name] = f"{v}: {e}"
        if len(wanted) > 1 and len(good) == len(wanted):
            say(f"npm's three went only one after the other: {together}")
    return held


def npm_signed(folder, staged):
    """Write signed/npm.json for the lock file in folder and the other pins of staged, and check all of it as the build does."""
    try:
        agent_pins.lock(folder)
        shutil.copyfile(staged / "pins.json", folder / "pins.json")
        shutil.copytree(staged / "signed", folder / "signed", dirs_exist_ok=True)
        have, want = json.loads((staged / "signed/npm.json").read_text()), agent_pins.published(folder)
        def ask_npm(package):
            name, _, version = package.rpartition("@")
            offered = {s["keyid"]: s["sig"] for s in ask(f"{NPM}{name.replace('/', '%2f')}/{version}")["dist"].get("signatures", [])}
            # The key in use now first: it is the last one in pins.py.
            keyid = next((k for k in reversed(agent_pins.KEYS) if k in offered), None)
            if not keyid:
                raise Stays(f"npm signed no {package} with a key that is in pins.py")
            return keyid, offered[keyid]
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            new = dict(zip(missing := [p for p in want if p not in have], pool.map(ask_npm, missing), strict=True))
        lines = [f" {json.dumps(p)}: {json.dumps(list(new.get(p) or have[p]))}" for p in sorted(want)]
        (folder / "signed/npm.json").write_text("{\n" + ",\n".join(lines) + "\n}\n")
        agent_pins.signed(folder)
    except SystemExit as e:
        raise Stays(str(e)) from e


def scripts_and_new(before, after):
    """What a person should look at in npm's lock file: packages that were not there, and those that newly have an install script."""
    old, new = ({(p.get("name") or k.rpartition("node_modules/")[2]): p for k, p in json.loads(f.read_text())["packages"].items() if k} for f in (before, after))
    return sorted(set(new) - set(old)), sorted(n for n, p in new.items() if p.get("hasInstallScript") and not old.get(n, {}).get("hasInstallScript"))


def built_by():
    """{program: {its statement in signed/: its line in install.sh}}: who has to have signed it stands there, once. $X64 in the
    statement's name is npm's word for the processor type."""
    found = {}
    for m in re.finditer(r'(?m)^built_by "\$tmp/\w+" "?([^ "]+)"? [\w-]+/([\w-]+) .*$', (STAGE / "install.sh").read_text()):
        found.setdefault(m[2], {})[m[1]] = m[0]
    return found


def statement(name, pin, staged):
    """Fetch the release workflow's signed statements about these files. Whether they are signed, the shell lines ask."""
    if npm := agent_pins.npm_files(pin):
        where = [f"{NPM}-/npm/v1/attestations/{package.replace('/', '%2f')}@{pin['version']}" for package in npm]
    else:
        where = [f"https://api.github.com/repos/{repository(name)}/attestations/sha256:{pin['x86_64']['sha256']}"]
    for file, url in zip(agent_pins.statements(name, pin), where, strict=True):
        bundles = [a["bundle"] for a in ask(url)["attestations"]
                   if json.loads(base64.b64decode(a["bundle"]["dsseEnvelope"]["payload"]))["predicateType"] == "https://slsa.dev/provenance/v1"]
        if not bundles:
            raise Stays(f"its maker's release workflow signed no statement about it ({file})")
        (staged / "signed" / file).write_text(json.dumps(bundles[0], indent=1, sort_keys=True) + "\n")


def signed(name, pin, staged, work):
    """The build's own check, for the files of both processor types, and the one that is for both."""
    crush = name == "crush"
    for p in (p for p in agent_pins.FILES if p in pin):
        if crush:
            (work / "crush.env").write_text(f"VERSION={pin['version']}\nURL={pin[p]['url']}\nSHA256={pin[p]['sha256']}\n")
            call = 'crush_signed "$tmp/crush.env"'
        else:
            data, x64 = get(pin[p]["url"]), {"x86_64": "x64", "aarch64": "arm64"}.get(p, "")
            file = pin[p]["url"].split("/")[-3] if "sha512" in pin[p] else name # npm's name of the package, as in its statement's
            line = next((line for says, line in built_by()[name].items() if says.replace("$X64", x64) == file), None)
            if not line:
                raise Stays(f"install.sh has no line that checks who built {file}")
            want = pin[p].get("sha256") or base64.b64decode(pin[p]["sha512"]).hex()
            if hashlib.new("sha256" if "sha256" in pin[p] else "sha512", data).hexdigest() != want:
                raise Stays(f"{pin[p]['url']} does not have its checksum")
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                if missing := set(SKILLS if p == agent_pins.BOTH else HOLDS[name]) - {m.name for m in tar if m.isfile()}:
                    raise Stays(f"{pin['version']} has no {' and no '.join(sorted(missing))} in its archive any more: install.sh has to change first")
            (work / re.search(r'"\$tmp/(\w+)"', line)[1]).write_bytes(data)
            call = f"version={pin['version']}; X64={x64}; {line}"
        # common.sh has retry and fetch; its own folder for what it fetches is not this one.
        code = f'. "{STAGE.parent}/files/common.sh"; rm -rf "$tmp"; trap - EXIT; tmp="$1" PINS="$2" OWN="$2/arm64"; . "{STAGE}/signatures.sh"; {call}'
        done = subprocess.run(["bash", "-c", code, "-", work, staged.parent], check=False, capture_output=True, text=True)
        if done.returncode:
            raise Stays(f"{pin['version']}: {' '.join((done.stderr.strip().splitlines() or ['no reason given'])[-1].split())[:300]}")


def reason(e):
    return str(e) if isinstance(e, Stays) else f"{type(e).__name__}: {str(e)[:200]}"


def update(asked, staged, work, say):
    """Put what is new into the folder staged. Returns {program: why it stays}."""
    pins, held = json.loads((PINS / "pins.json").read_text()), from_npm([n for n in agent_pins.NPM if n in asked], asked, staged, work, say)
    def write():
        (staged / "pins.json").write_text(json.dumps(pins, indent=1) + "\n")
    for name in (n for n in pins if n in asked):
        was, tell = pins[name], lambda text, name=name: say(f"{name}: {text}")
        kept = {f: f.read_bytes() for f in (staged / "signed").iterdir()}
        try:
            if name in CHROMIUM:
                new = chromium({n: pins[n] for n in CHROMIUM}, asked[name], tell).get(name, was)
            elif name == "claude":
                new = claude(was, asked[name], tell, work)
            else:
                new = agent_browser(was, asked[name], tell) if name == "agent-browser" else from_github(name, was, asked[name], tell)
            if new == was:
                continue
            same_licence(name, was["version"], new["version"], asked[name], tell)
            if name in built_by():
                statement(name, new, staged)
            if name in built_by() or name == "crush":
                signed(name, new, staged, work)
            pins[name] = new
            write()
            if name in built_by():
                both = pathlib.Path(tempfile.mkdtemp(dir=work))
                for f in ("package.json", "package-lock.json"):
                    shutil.copyfile(staged / f, both / f)
                npm_signed(both, staged)
                shutil.copyfile(both / "signed/npm.json", staged / "signed/npm.json")
            agent_pins.read(staged)
        except (Stays, OSError, ValueError, LookupError, SystemExit) as e:
            held[name], pins[name] = reason(e), was
            for f, data in kept.items():
                f.write_bytes(data)
            write()
    return held


def main():
    words = sys.argv[1:]
    texts = "--without-texts" not in words
    asked = {w.partition("=")[0]: w.partition("=")[2] for w in words if w != "--without-texts"}
    if set(asked) - set(PROGRAMS) or any("=" in w and not re.fullmatch(agent_pins.VERSION, w.partition("=")[2]) for w in words):
        sys.exit(__doc__)
    asked = asked or dict.fromkeys(PROGRAMS, "")
    def say(text):
        print(text, file=sys.stderr)
    with tempfile.TemporaryDirectory() as t:
        work = pathlib.Path(t) / "work"
        work.mkdir()
        staged = pathlib.Path(t) / "pins/agents"
        shutil.copytree(PINS, staged)
        for f in ("cosign.env", "arm64/cosign.env"):
            (staged.parent / f).parent.mkdir(exist_ok=True)
            shutil.copyfile(PINS.parent / f, staged.parent / f)
        before = agent_pins.versions(PINS) | {n: p["version"] for n, p in agent_pins.read(PINS).items()}
        held = update(asked, staged, work, say)
        after = agent_pins.versions(staged) | {n: p["version"] for n, p in agent_pins.read(staged).items()}
        added, scripts = scripts_and_new(PINS / "package-lock.json", staged / "package-lock.json")
        for f in sorted(staged.rglob("*")):
            if f.is_file():
                shutil.copyfile(f, PINS / f.relative_to(staged))
    moved = {n: (before[n], v) for n, v in after.items() if v != before[n]}
    for name, (a, b) in moved.items():
        print(f"{name} {a} -> {b}")
    if added:
        print(f"new npm packages: {', '.join(added)}")
    if scripts:
        print(f"LOOK: these npm packages have an install script now. It doesn't run, so do they work without it? {', '.join(scripts)}")
    if {"agent-browser", "agent-desktop"} & set(moved):
        print("LOOK: stages/agents/browser-run knows this tool's settings by heart. The image's build stops only at an option with a value that desktop-step-in doesn't know.")
    if not moved:
        print("nothing moves")
    if texts and set(moved) & {"codex", "gemini", "pi", "goose", "agent-browser", "agent-desktop"}:
        for more in ([], ["--arm64"]):
            with tempfile.TemporaryDirectory() as t:
                subprocess.run([sys.executable, HERE / "agent-libraries.py", "--work", t, *more], check=True)
    for name, why in held.items():
        print(f"STAYS: {name} {before[name]}: {why}")
    sys.exit(1 if held else 0)


if __name__ == "__main__":
    main()

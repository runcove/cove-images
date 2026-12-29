#!/usr/bin/env python3
"""agent-libraries.py: the licence texts of the libraries built into the ready-made agents, and those that an npm or
Python package of the others lacks.

Usage: agent-libraries.py --work <folder>     write pins/agents/libraries.txt.xz (needs the network and cargo)
       agent-libraries.py --check             does that file fit the pins? The build runs this first

licences/libraries.py does the work, as for the base's programs, and says how. Here are the agents' differences: some
come from npm and have a sha512, Codex holds libraries straight from git, and OpenCode is JavaScript packed into Bun.
For OpenCode the list is what its bun.lock names for the command, more than is packed. An npm package without a text
gets the one of its repository at the commit, or else the tag, it was made from. agent-library-parts.tsv has what no
lock file names (V8's parts, Bun, libcap), agent-library-exceptions.tsv what upstream states where there is no text.
Nothing of what is downloaded is run or compiled.
"""
import base64
import hashlib
import importlib.util
import json
import pathlib
import re
import csv
import io
import tarfile

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("base_libraries", HERE.parent.parent / "licences/libraries.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)
PINS = HERE / "pins/agents"
NPM = "https://registry.npmjs.org/"
# Where the source is, the folder of its lock file, its target and the options of the release's build.
RUST = {
    "codex": ("openai/codex", "rust-v{}", "codex-rs", base.MUSL, ["-p", "codex-cli", "-p", "codex-code-mode-host", "-p", "codex-voice-host", "-p", "codex-bwrap"]),
    "ripgrep in codex": ("BurntSushi/ripgrep", "{}", ".", base.MUSL, ["--features", "pcre2"]),
    "goose": ("aaif-goose/goose", "v{}", ".", base.GNU, ["-p", "goose-cli"]),
    "agent-browser": ("vercel-labs/agent-browser", "v{}", "cli", base.GNU, []),
    "agent-desktop": ("vercel-labs/agent-desktop", "v{}", ".", base.GNU, ["-p", "agent-desktop", "-p", "agent-desktop-linux"]),
}
OPENCODE = "anomalyco/opencode"
PACKED = "opencode-linux-x64-baseline"
# Texts for packages whose own are missing: the name in parts.tsv. Those of a program above are in its own folder.
LACKING = ("@aws-sdk/credential-provider-http", "@aws-sdk/credential-provider-login", "@aws-sdk/nested-clients",
           "@lydell/node-pty-linux-x64", "data-uri-to-buffer", "proxy-agent-negotiate")


def lock():
    return json.loads((PINS / "package-lock.json").read_text())["packages"]


def pinned():
    """{program: (version, address, checksum)}: from the lock file and from the stage's script."""
    found, packages = {}, lock()
    for name, key in (("codex", "@openai/codex-linux-x64"), ("opencode", PACKED)):
        p = packages[f"node_modules/{key}"]
        found[name] = (p["version"].removesuffix("-linux-x64"), p["resolved"], p["integrity"])
    found["ripgrep in codex"] = (RIPGREP, *found["codex"][1:])
    script = (HERE / "stages/agents/install.sh").read_text()
    for name in ("goose", "agent-desktop"):
        m = re.search(rf"fetch (https://\S+/releases/download/v([\d.]+)/{name}\S+) \\\n\s+([0-9a-f]{{64}})", script)
        found[name] = (m[2], m[1], m[3])
    m = re.search(r'(https://registry\.npmjs\.org/agent-browser/-/agent-browser-([\d.]+)\.tgz)[\s\S]*?= "([\w+/=]+)"', script)
    found["agent-browser"] = (m[2], m[1], f"sha512-{m[3]}")
    found["packages without a text"] = ("", "", hashlib.sha256("\n".join(f"{n} {v}" for n, v in lacking()).encode()).hexdigest())
    return found


def lacking():
    """[(npm package, version)] and tokenizers from Aider's list."""
    packages = lock()
    pairs = {(n, p["version"]) for n in LACKING for k, p in packages.items() if k.endswith(f"node_modules/{n}")}
    return sorted(pairs) + [("tokenizers", re.search(r"^tokenizers==(\S+)", (PINS / "aider.txt").read_text(), re.M)[1])]


def checked(get, url, integrity):
    """A file with npm's checksum, or a plain sha256."""
    if not integrity.startswith("sha512-"):
        return get(url, integrity)
    data = get(url)
    if base64.b64encode(hashlib.sha512(data).digest()).decode() != integrity.removeprefix("sha512-"):
        raise base.Gap(f"{url} does not have its checksum")
    return data


def repository(get, name, version):
    """(repository, [commit or tag, ...], folder) that an npm package says it was made from."""
    about = json.loads(get(f"{NPM}{name.replace('/', '%2f')}/{version}"))
    repo = about.get("repository") or {}
    repo = {"url": repo} if isinstance(repo, str) else repo
    m = re.search(r"(?:github\.com[/:]|^github:|^)([\w.-]+/[\w.-]+?)(?:\.git)?(?:[/#].*)?$", repo.get("url", ""))
    if not m:
        return None
    short = name.rpartition("/")[2]
    refs = [about.get("gitHead"), f"v{version}", version, f"{name}@{version}", f"{short}@{version}", f"{short}-v{version}"]
    return m[1], [r for r in refs if r], repo.get("directory", "")


def npm_library(get, name, version, integrity):
    data = checked(get, f"{NPM}{name}/-/{name.rpartition('/')[2]}-{version}.tgz", integrity) if integrity else None
    files, licence = {}, ""
    if data:
        files = base.tar_files(data, lambda p: p == "package.json" or base.wanted(p) and "node_modules" not in p)
        about = json.loads(files.pop("package.json"))
        licence = about.get("license") or about.get("licenses") or ""
    else:
        licence = json.loads(get(f"{NPM}{name.replace('/', '%2f')}/{version}")).get("license") or ""
    if isinstance(licence, list):
        licence = " OR ".join(x["type"] if isinstance(x, dict) else x for x in licence)
    if isinstance(licence, dict):
        licence = licence["type"]
    licence = {"Apache 2.0": "Apache-2.0", "Apache License, Version 2.0": "Apache-2.0"}.get(licence, licence)
    if licence.upper().startswith("SEE LICENSE"):
        licence = "see its text"
    have = set().union(*map(base.kinds, files.values()))
    if have and (licence in ("", "see its text") or base.enough(licence, have)):
        return licence, files, None
    if found := repository(get, name, version):
        repo, refs, folder = found
        for ref in refs:
            if base.upstream(get, (repo, ref, folder)):
                return licence, files, (repo, ref, folder)
    return licence, files, None


def bun_packages(lockfile):
    """[(name, version, integrity)] that the workspace packages/opencode needs, for Linux on x86-64."""
    # bun.lock is JSON with commas at the ends.
    lock = json.loads(re.sub(r",(\s*[}\]])", r"\1", lockfile))
    spaces = {w["name"]: (key, w) for key, w in lock["workspaces"].items()}
    packages, todo, seen, found = lock["packages"], [], set(), {}

    def needs(about, path):
        optional = set(about.get("optionalPeers", []))
        names = [*about.get("dependencies", {}), *about.get("optionalDependencies", {}), *(p for p in about.get("peerDependencies", {}) if p not in optional)]
        todo.extend((n, path) for n in names)

    # What is packed is a development dependency for some of its own packages.
    top = spaces["opencode"][1]
    needs(top, "opencode")
    todo += [(n, "opencode") for n in top.get("devDependencies", {}) if not n.startswith("@types/")]
    while todo:
        name, path = todo.pop()
        # The nearest copy: a/b/name, a/name, name.
        parts, key = path, None
        while key is None:
            key = f"{parts}/{name}" if parts and f"{parts}/{name}" in packages else None
            if key is None and not parts:
                key = name
                break
            parts = parts.rpartition("/")[0]
        if key in seen or key not in packages:
            continue
        seen.add(key)
        entry = packages[key]
        ident = entry[0]
        real, _, version = ident.rpartition("@")
        if "@workspace:" in ident:
            real = ident.split("@workspace:")[0]
            needs(spaces[real][1], key)
            continue
        about = next((e for e in entry if isinstance(e, dict)), {})
        system, cpu = about.get("os"), about.get("cpu")
        if system not in (None, "none", "linux") and "linux" not in system or cpu not in (None, "none", "x64") and "x64" not in cpu:
            continue
        found[real, version] = entry[-1] if isinstance(entry[-1], str) and entry[-1].startswith("sha512-") else None
        needs(about, key)
    return [(n, v, i) for (n, v), i in sorted(found.items())]


def plain(url, data):
    return base64.b64decode(data) if url.endswith("?format=TEXT") else data # Google's server gives base64


def parts_of(program, get):
    with open(HERE / "agent-library-parts.tsv", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            if r["program"] == program:
                yield r["part"], r["version"], lambda _get, r=r: (r["licence"], {u: plain(u, get(u, s)) for u, s in zip(r["texts"].split(), r["sha256"].split(), strict=True)}, None)


def unpacked(archive, folder):
    if not folder.exists():
        folder.mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(folder, filter="data")
    return next(folder.iterdir())


def own_folders(name, version, archive):
    """The texts in the project's own source: its own at the top, and those of code it keeps from others."""
    folders = {}
    for path, data in base.tar_files(archive, base.wanted).items():
        if base.kinds(data) or "/" not in path:
            folders.setdefault(path.rpartition("/")[0], {})[path] = data
    return [(f"{name}'s source: {f or 'itself'}", version, lambda _get, files=files: ("see its text", files, None)) for f, files in folders.items()]


def libraries_of(name, url, sha, get, work):
    version = pinned()[name][0]
    if name == "packages without a text":
        rows = []
        for package, number in lacking():
            if package == "tokenizers":
                rows.append((package, number, lambda _get, v=number: ("Apache-2.0", {}, ("huggingface/tokenizers", f"v{v}", ""))))
            else:
                rows.append((package, number, lambda g, a=(package, number, None): npm_library(g, *a)))
        return "npm and Python", rows
    download = checked(get, url, sha)
    if name == "opencode":
        archive = get(f"https://codeload.github.com/{OPENCODE}/tar.gz/refs/tags/v{version}")
        packages = bun_packages(base.tar_files(archive, lambda p: p == "bun.lock")["bun.lock"].decode())
        return version, own_folders(name, version, archive) + [(n, v, lambda g, a=(n, v, i): npm_library(g, *a)) for n, v, i in packages] + list(parts_of(name, get))
    repo, tag, folder, target, options = RUST[name]
    archive = get(f"https://codeload.github.com/{repo}/tar.gz/refs/tags/{tag.format(version)}")
    top = unpacked(archive, work / "source" / f"{name.replace(' ', '-')}-{version}") / folder
    found = own_folders(name, version, archive) + list(parts_of(name, get))
    text = (top / "Cargo.lock").read_text()
    crates = base.lock_crates(text)
    source = {(p["name"], p["version"]): p.get("source", "") for p in base.tomllib.loads(text)["package"]}
    inside = base.cargo_tree(top, work, target, options)
    for n, v in sorted(inside):
        if source[n, v].startswith("git+"):
            place = re.match(r"git\+https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?(?:\?.*)?#([0-9a-f]{40})$", source[n, v])
            if not place:
                raise base.Gap(f"{n} {v} comes from {source[n, v]}")
            found.append((n, v, lambda _get, p=(place[1], place[2], ""): ("see its text", {}, p)))
    programs = [p for p in base.programs_of(download) if is_ripgrep(p) == (name == "ripgrep in codex") and b"/rustc/" in p]
    rust, files, std = base.rust_source(get, programs)
    found += [("Rust's standard library", rust, lambda _get: ("MIT OR Apache-2.0", files, None))]
    if target == base.MUSL:
        found.append(("musl", "in Rust's target", lambda _get: ("MIT", {}, None)))
    sums = {c: crates[c][0] for c in inside if crates[c][0]} | {c: std[c][0] for c in base.closure(std, "std")}
    for program in programs:
        if more := base.linked(program) - set(sums):
            raise base.Gap(f"{name} holds crates that cargo does not name: {sorted(more)[:9]}")
    return version, found + [(n, v, lambda g, a=(n, v, s): base.crate_library(g, *a)) for (n, v), s in sums.items()]


def is_ripgrep(program):
    return b"crates/core/main.rs" in program or b"ripgrep " + RIPGREP.encode() in program


RIPGREP = "16.0.0"
base.PINS, base.HERE, base.OTHER = PINS, HERE, ()
base.RUST = dict.fromkeys(RUST, ()) | {"opencode": (), "packages without a text": ()}
base.GO = ()
_exceptions = base.read_exceptions
base.read_exceptions = lambda _path: _exceptions(HERE / "agent-library-exceptions.tsv")


def as_base(pins):
    return {n: (url, sha) for n, (_, url, sha) in pins.items()}


base.pinned, base.libraries_of = lambda: as_base(pinned()), libraries_of
if __name__ == "__main__":
    base.main()

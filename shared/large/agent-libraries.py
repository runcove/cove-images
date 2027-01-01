#!/usr/bin/env python3
"""agent-libraries.py: the licence texts of the libraries built into the ready-made agents, and those that an npm
package of the others lacks.

Usage: agent-libraries.py --work <folder>     write pins/agents/libraries.txt.xz (needs the network and cargo)
       agent-libraries.py --check             does that file fit the pins? The build runs this first
       with --work and --all: also the agents that have not changed
       with --arm64: the same for pins/agents/arm64/libraries.txt.xz, the file of the arm64 images

licences/libraries.py does the work, as for the base's programs, and says how. Here are the agents' differences: some
come from npm and have a sha512, and Codex holds libraries straight from git. An npm package without a text gets the
one of its repository at the commit, or else the tag, it was made from. agent-library-parts.tsv has what no lock file
names (V8's parts, libcap), agent-library-exceptions.tsv what upstream states where there is no text.
Nothing of what is downloaded is run or compiled.

An agent of the same version and download, so with the same lock file, keeps its texts as they are in the file, unless an
exception for one of its libraries is another now; the run names each one it keeps. For all of them again: --all, which is
needed after a change to this script, licences/libraries.py or agent-library-parts.tsv.
"""
import base64
import hashlib
import importlib.util
import json
import pathlib
import re
import csv
import io
import sys
import tarfile

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("base_libraries", HERE.parent.parent / "licences/libraries.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)
_spec = importlib.util.spec_from_file_location("agent_pins", HERE / "stages/agents/pins.py")
sys.dont_write_bytecode = True  # a folder __pycache__ beside pins.py would go into the image's stage
agent_pins = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agent_pins)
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
# Texts for packages whose own are missing: the name in parts.tsv. Those of a program above are in its own folder.
LACKING = ("@aws-sdk/credential-provider-http", "@aws-sdk/credential-provider-login", "@aws-sdk/nested-clients",
           "@lydell/node-pty-linux-x64", "data-uri-to-buffer", "proxy-agent-negotiate")


X64, CPU = "x64", "x86_64"  # npm's name of the processor type, and Rust's


def for_arm64():
    global X64, CPU, RUST, LACKING
    X64, CPU, base.PINS = "arm64", "aarch64", PINS / "arm64"
    RUST = {n: (*r[:3], r[3].replace("x86_64", CPU), r[4]) for n, r in RUST.items()}
    LACKING = tuple(n.replace("-x64", "-arm64") for n in LACKING)


def lock():
    return json.loads((PINS / "package-lock.json").read_text())["packages"]


def pinned():
    """{program: (version, address, checksum)}: from the lock file and from pins.json."""
    found, packages = {}, lock()
    p = packages[f"node_modules/@openai/codex-linux-{X64}"]
    found["codex"] = (p["version"].removesuffix(f"-linux-{X64}"), p["resolved"], p["integrity"])
    found["ripgrep in codex"] = (RIPGREP, *found["codex"][1:])
    for name in ("goose", "agent-desktop", "agent-browser"):
        version, url, checksum = agent_pins.file(PINS, name, CPU)
        found[name] = (version, url, checksum if re.fullmatch("[0-9a-f]{64}", checksum) else f"sha512-{checksum}")
    found["packages without a text"] = ("", "", hashlib.sha256("\n".join(f"{n} {v}" for n, v in lacking()).encode()).hexdigest())
    return found


def lacking():
    """[(npm package, version)]"""
    packages = lock()
    pairs = {(n, p["version"]) for n in LACKING for k, p in packages.items() if k.endswith(f"node_modules/{n}")}
    return sorted(pairs)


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
    licence = {"Apache 2.0": "Apache-2.0", "Apache License, Version 2.0": "Apache-2.0", "apache-2.0": "Apache-2.0"}.get(licence, licence)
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
        return "npm", [(n, v, lambda g, a=(n, v, None): npm_library(g, *a)) for n, v in lacking()]
    download = checked(get, url, sha)
    repo, tag, folder, target, options = RUST[name]
    archive = get(f"https://codeload.github.com/{repo}/tar.gz/refs/tags/{tag.format(version)}")
    top = unpacked(archive, work / "source" / f"{name.replace(' ', '-')}-{version}") / folder
    found = own_folders(name, version, archive) + list(parts_of(name, get))
    if name == "codex":
        # The release writes its version into Cargo.toml but not into Cargo.lock, where Codex's own crates stay 0.0.0;
        # with that put back, --locked holds and every library is the one the lock file names.
        settings = top / "Cargo.toml"
        settings.write_text(settings.read_text().replace(f'[workspace.package]\nversion = "{version}"', '[workspace.package]\nversion = "0.0.0"'))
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
    if target.endswith("-musl"):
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
base.RUST = dict.fromkeys(RUST, ()) | {"packages without a text": ()}
base.GO = ()
_exceptions = base.read_exceptions
base.read_exceptions = lambda _path: _exceptions(HERE / "agent-library-exceptions.tsv")


def as_base(pins):
    return {n: (url, sha) for n, (_, url, sha) in pins.items()}


base.for_arm64 = for_arm64
base.VERSION_OF = lambda name: "npm" if name == "packages without a text" else pinned()[name][0]
base.pinned, base.libraries_of = lambda: as_base(pinned()), libraries_of
if __name__ == "__main__":
    base.main()

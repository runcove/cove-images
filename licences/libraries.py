#!/usr/bin/env python3
"""libraries.py: the licence texts of the libraries built into the image's Go and Rust programs.

Usage: libraries.py --work <folder>     write pins/libraries.txt.xz (needs the network, cargo and go)
       libraries.py --check             does that file fit the pins? The build runs this first

Run it after update-pins.py. Which libraries a program holds: for Go, the list inside the program;
for Rust, `cargo tree` over the program's source with its lock file, for the target and features
of the release and without what only a build or a test needs. The parts of Go's and Rust's standard
libraries come on top. A crate must have the checksum in the lock file, a Go module the one in the
program or in go.sum. A library whose package has no licence text gets the one in its repository
at the commit it was packed from; what is left needs a line in library-exceptions.tsv, which says
what upstream really states. Nothing of what is downloaded is run or compiled.

The file is plain text packed with xz: the programs, a line for each library, then every distinct
text once. <folder> keeps the downloads, about 3 GB, so a run that broke off can be repeated.
Exit 0: complete. 1: a library without a text, a wrong checksum, or a file that does not fit.
"""
import argparse
import base64
import collections
import concurrent.futures
import csv
import hashlib
import io
import json
import lzma
import os
import pathlib
import re
import subprocess
import sys
import tarfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
PINS = HERE.parent / "shared/slim/pins"
NAME = "libraries.txt.xz"
# Set by shared/large/agent-libraries.py, which doesn't work out again what hasn't changed (`unchanged`): the version of a program.
VERSION_OF = None
KEY = "platforms.linux-x64"
GNU, MUSL = "x86_64-unknown-linux-gnu", "x86_64-unknown-linux-musl"
# The target and options each project's own release job builds with.
RUST = {
    "bat": (GNU, []), "delta": (GNU, []), "dust": (GNU, []), "eza": (GNU, []), "fd": (GNU, []),
    "mise": (GNU, ["-p", "mise", "--no-default-features", "--features", "rustls-native-roots,self_update,vfox/vendored-lua"]),
    "procs": (MUSL, []), "ripgrep": (GNU, ["--features", "pcre2"]), "sd": (GNU, []), "starship": (GNU, []),
    "tokei": (GNU, ["--all-features"]), "uv": (GNU, ["-p", "uv", "--features", "self-update"]), "zoxide": (MUSL, []),
}
# The compiler and its commit, where neither the program nor the compiler's source says which it is.
RUST_VERSION = {"tokei": ("1.48.0", b"7eac88abb2e57e752f3302f02be5f3ce3d7adfb4")}
GO = ("duf", "fzf", "gh", "glab", "vault", "yq")
# Neither Go nor Rust: LICENCES.md says what is not covered.
OTHER = ("btop", "fastfetch", "invoke", "pip", "python")

FILE = re.compile(r"(.*[-_.])?(un)?licen[cs]es?([-_.].*)?|copying.*|copyright.*|notice.*|patents.*|authors.*|third.?party.*", re.I)
CODE = re.compile(r".*\.(rs|go|c|h|cc|cpp|hpp|py|js|ts|json|ya?ml|toml|lock|sh|pl|lua|in|png|svg|snap|html|css|tmpl|tpl|bin|gz|cmake|csv|asm|s)", re.I)
ASIDE = {"test", "tests", "testdata", "testing", "fixtures", "examples", "example", "benches", "bench", "fuzz", "docs", "doc", "website", "ecosystem", "node_modules", ".github"}
UPSTREAM = ("LICENSE", "LICENSE-MIT", "LICENSE-APACHE", "LICENSE.md", "LICENSE.txt", "LICENSE.TXT", "LICENSE-MIT.txt", "LICENSE-APACHE.txt", "LICENSE-MIT.md",
            "LICENSE-APACHE.md", "LICENSE_MIT", "LICENSE_APACHE", "LICENSE.MIT", "LICENSE.APACHE", "LICENSE-Apache", "LICENCE", "License", "license",
            "LICENSE-APACHE-2.0", "MIT-LICENSE", "COPYING", "COPYRIGHT", "NOTICE", "UNLICENSE", "license-mit", "license-apache")
KNOWN = {
    "Apache-2.0": r"Apache License[,\s=_]*Version 2\.0.*TERMS AND CONDITIONS FOR USE", "MIT": r"Permission is hereby granted, free of charge",
    "BSD": r"Redistribution and use in source and binary forms", "ISC": r"Permission to use, copy, modify, and(/or)? distribute",
    "MPL-2.0": r"Mozilla Public License,? (Version|v\.) ?2\.0.*Definitions", "Unlicense": r"This is free and unencumbered software",
    "Zlib": r"provided .as-is., without any express or implied warranty", "BSL-1.0": r"Boost Software License - Version 1\.0.*Permission",
    "CC0-1.0": r"CC0 1\.0 Universal.*Statement of Purpose", "GPL": r"GNU (LESSER |AFFERO )?GENERAL PUBLIC LICENSE.*TERMS AND CONDITIONS",
    "CDLA-Permissive-2.0": r"Community Data License Agreement.*Permissive", "EUPL": r"European Union Public Licen[cs]e.*Definitions",
    "Unicode": r"UNICODE, INC\. LICENSE AGREEMENT|UNICODE LICENSE V3|COPYRIGHT AND PERMISSION NOTICE.*Unicode",
    "WTFPL": r"DO WHAT THE FUCK YOU WANT TO PUBLIC LICENSE.*TERMS AND CONDITIONS",
    # Terms that are not open source. Some have the words of MIT or Apache in them too, for a later day.
    "not open source": r"Functional Source License|Business Source License|Server Side Public License|Elastic License|Commons Clause|PolyForm [A-Z]|Sustainable Use License",
}
KNOWN = {name: re.compile(pattern.replace(" ", r"\s+"), re.I | re.S) for name, pattern in KNOWN.items()}


# What a licence's name in a package's description means here, by its beginning.
FAMILY = {"MIT-0": "MIT", "BSD-": "BSD", "0BSD": "ISC", "LGPL-": "GPL", "AGPL-": "GPL", "GPL-": "GPL", "Unicode-": "Unicode", "bzip2-": "BSD", "EUPL-": "EUPL"}


class Gap(Exception):
    pass


def kinds(text):
    """The licences whose words are in a text; a mere pointer to a licence has none."""
    words = re.sub(r"^[ \t]*(//|#|\*)[ \t]?", "", text.decode(errors="replace"), flags=re.M)
    return {name for name, pattern in KNOWN.items() if pattern.search(words)}


def enough(declared, have):
    """Do the texts cover what the package declares: every part of an AND, one of an OR?"""
    words = re.findall(r"[()]|[\w.+-]+", re.sub(r"\s+WITH\s+[\w.-]+", "", declared.replace("/", " OR ")))

    def either():
        value = both()
        while words[:1] == ["OR"]:
            words.pop(0)
            value |= both()
        return value

    def both():
        value = part()
        while words[:1] == ["AND"]:
            words.pop(0)
            value &= part()
        return value

    def part():
        word = words.pop(0)
        if word == "(":
            value = either()
            words.pop(0)
            return value
        return next((v for k, v in FAMILY.items() if word.startswith(k)), word) in have

    return either()


def wanted(path):
    """Is this file of a package a licence or notice of something that ends up in a program?"""
    *folders, name = path.split("/")
    if {f.lower() for f in folders} & ASIDE or CODE.fullmatch(name):
        return False
    # The text library "spdx" holds every licence there is as data, in src.
    return bool(FILE.fullmatch(name)) or bool(folders) and "src" not in folders and folders[-1].lower().strip(".") in ("licenses", "licences")


def tidy(data):
    return data.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n").strip(b"\n") + b"\n"


class Downloads:
    """Files by address, kept in a folder; one with a known sha256 is checked each time."""

    def __init__(self, folder):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def get(self, url, sha=None, missing_ok=False):
        path = self.folder / hashlib.sha256(url.encode()).hexdigest()
        if not path.exists():
            data = self.fetch(url, missing_ok)
            if data is None:
                return None
            part = path.with_suffix(f".{os.getpid()}")
            part.write_bytes(data)
            part.replace(path)
        data = path.read_bytes()
        if sha and hashlib.sha256(data).hexdigest() != sha:
            path.unlink()
            raise Gap(f"{url} does not have its checksum")
        return data

    @staticmethod
    def fetch(url, missing_ok):
        for attempt in range(1, 5):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "licence-texts"}), timeout=120) as r:
                    return r.read()
            except OSError as e:
                gone = isinstance(e, urllib.error.HTTPError) and e.code in (404, 410)
                if gone and missing_ok:
                    return None
                if gone or attempt == 4:
                    raise Gap(f"{url}: {e}") from e
                time.sleep(attempt * 5)
        return None


def tar_files(data, keep):
    """{path below the top folder: content} of a tar file, read in memory."""
    found = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for member in tar:
            path = member.name.removeprefix("./").partition("/")[2]
            if member.isfile() and keep(path):
                found[path] = tar.extractfile(member).read()
    return found


def programs_of(data):
    """The ELF programs in a release's download, which is an archive or the program itself."""
    if data[:4] == b"\x7fELF":
        return [data]
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files = [z.read(n) for n in z.namelist()]
    else:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            files = [tar.extractfile(m).read() for m in tar if m.isfile()]
    return [f for f in files if f[:4] == b"\x7fELF"]


# Go

def go_modules(listing, sums):
    """Go's version and [(module, version, h1 checksum)] from `go version -m`; sums is go.sum."""
    known = {tuple(line.split()[:2]): line.split()[2] for line in sums.splitlines() if line.strip()}
    modules, own = [], None
    for line in listing.splitlines()[1:]:
        field = line.split("\t")[1:]
        if field[0] == "mod":
            own = field[1]
        # A part of the program's own source, which it is built from.
        if field[0] == "dep" and field[2] == "(devel)" and own and field[1].startswith(f"{own}/"):
            continue
        if field[0] == "=>":
            modules.pop()
        if field[0] in ("dep", "=>"):
            name, version, given = (field + ["", ""])[1:4]
            modules.append((name, version, given or known.get((name, version))))
    # Only now: a module that another one replaces has none.
    if missing := [m for m in modules if not m[2]]:
        raise Gap(f"{missing[0][0]} {missing[0][1]} has no checksum")
    return re.search(r": (go[0-9.]+)", listing.splitlines()[0])[1], modules


def go_zip(data, name, version, checksum):
    """The files of a module's zip, if it has the checksum (Go's h1: a hash of the files' hashes)."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        lines = "".join(f"{hashlib.sha256(z.read(n)).hexdigest()}  {n}\n" for n in sorted(z.namelist(), key=str.encode))
        if "h1:" + base64.b64encode(hashlib.sha256(lines.encode()).digest()).decode() != checksum:
            raise Gap(f"{name} {version} does not have its checksum")
        top = f"{name}@{version}/"
        return {n.removeprefix(top): z.read(n) for n in z.namelist() if n.startswith(top) and wanted(n.removeprefix(top))}


def go_escape(text):
    return urllib.parse.quote(re.sub(r"[A-Z]", lambda m: "!" + m[0].lower(), text), safe="/!@")


def go_library(get, name, version, checksum):
    data = get(f"https://proxy.golang.org/{go_escape(name)}/@v/{go_escape(version)}.zip")
    return "", go_zip(data, name, version, checksum), None


# Rust

def lock_crates(text):
    """{(name, version): (sha256, [the lock file's names of what it needs])}"""
    lock = tomllib.loads(text)
    old = {k.split()[1:3] and tuple(k.split()[1:3]): v for k, v in lock.get("metadata", {}).items() if k.startswith("checksum ")}
    return {(p["name"], p["version"]): (p.get("checksum") or old.get((p["name"], p["version"])), p.get("dependencies", []))
            for p in lock["package"]}


def closure(crates, root):
    """Everything a package of a lock file needs, by the lock file alone; more than is linked."""
    versions = collections.defaultdict(list)
    for name, version in crates:
        versions[name].append(version)
    todo, seen = [(root, versions[root][0])], set()
    while todo:
        crate = todo.pop()
        if crate not in seen:
            seen.add(crate)
            for need in crates[crate][1]:
                name, *version = need.split()[:2]
                todo.append((name, version[0] if version else versions[name][0]))
    return {c for c in seen if crates[c][0]}


def crate_files(data):
    """A crate's licence files, the licence it declares, and the place in a repository it came from."""
    files = tar_files(data, lambda p: wanted(p) or p in ("Cargo.toml", ".cargo_vcs_info.json"))
    package = tomllib.loads(files.pop("Cargo.toml").decode())["package"]
    info = json.loads(files.pop(".cargo_vcs_info.json", b"{}"))
    if (named := package.get("license-file")) and named not in files:
        files |= tar_files(data, lambda p: p == named)
    place = None
    repo = re.match(r"https?://(?:www\.)?github\.com/([\w.-]+/[\w.-]+?)(\.git)?(/|$)", str(package.get("repository", "")))
    if repo and "git" in info:
        place = (repo[1], info["git"]["sha1"], info.get("path_in_vcs", ""))
    return package.get("license") or "see its text", files, place


def crate_library(get, name, version, sha):
    return crate_files(get(f"https://static.crates.io/crates/{name}/{name}-{version}.crate", sha))


def linked(program):
    """The crates whose source paths are in a program's messages: a part of what it holds."""
    paths = re.findall(rb"registry/src/[^/\0]+/([A-Za-z0-9_-]+?)-(\d+\.\d+\.\d+[A-Za-z0-9.+-]*)/", program)
    return {(n.decode(), v.decode()) for n, v in paths}


def newer_options(name, manifest):
    """What a project's release job builds with only since some version."""
    # Since 2026.12.16 mise's scripts/build-tarball.sh adds "nix" on Linux.
    return ["--features", "nix"] if name == "mise" and re.search(r"(?m)^nix = \[", manifest) else []


def cargo_tree(source, work, target, options):
    (work / "empty").mkdir(exist_ok=True)
    # From an empty folder: cargo reads its settings from where it stands, so not the source's.
    done = subprocess.run(["cargo", "tree", "--locked", "--manifest-path", source / "Cargo.toml", "--target", target, "--edges", "normal",
                           "--prefix", "none", "--format", "{p}", *options], cwd=work / "empty", capture_output=True, text=True, check=False,
                          env=os.environ | {"CARGO_HOME": str(work / "cargo"), "RUSTC_WRAPPER": "", "CARGO_HTTP_MULTIPLEXING": "false"})
    if done.returncode:
        raise Gap(f"cargo tree: {done.stderr[-600:]}")
    return {(name, version.removeprefix("v")) for name, version in (line.split()[:2] for line in done.stdout.splitlines() if line.strip())}


def rust_source(get, programs, version=None, commit=None):
    """The source of the standard library, which must be of the compiler the program names."""
    commits = set(re.findall(rb"/rustc/([0-9a-f]{40})/", b"".join(programs)))
    said = re.search(rb"rustc version (\d[\w.-]*) \(\w+ (\d{4})-(\d\d)-(\d\d)\)", b"".join(programs))
    if said and b"nightly" in said[1]:
        # A nightly carries the day after its last commit.
        day = time.strftime("%Y-%m-%d", time.gmtime(time.mktime((int(said[2]), int(said[3]), int(said[4]), 12, 0, 0, 0, 0, 0)) + 86400))
        version, base = f"{said[1].decode()} of {day}", f"https://static.rust-lang.org/dist/{day}/rust-src-nightly.tar.xz"
    else:
        version = said[1].decode() if said else version
        base = f"https://static.rust-lang.org/dist/rust-src-{version}.tar.xz"
    if not version:
        raise Gap("the program does not name its compiler; give it in RUST_VERSION")
    data = get(base, get(base + ".sha256").split()[0].decode())
    files = tar_files(data, lambda p: wanted(p) or p == "git-commit-hash" or p.endswith("rust/Cargo.lock") or p.endswith("library/Cargo.lock"))
    if commits != {files.pop("git-commit-hash", commit or b"").strip()}:
        raise Gap(f"the program was not made by Rust {version}")
    lock = next(files.pop(n) for n in sorted(files, key=len, reverse=True) if n.endswith("Cargo.lock"))
    files = {n: d for n, d in files.items() if "/vendor/" not in n and "Cargo.lock" not in n}
    return version, files, lock_crates(lock.decode())


# Texts

def upstream(get, place):
    """The licence files of a repository at one commit: beside the crate, else at the top."""
    repo, commit, folder = place
    for base in dict.fromkeys((f"{folder}/" if folder else "", "")):
        found = {n: get(f"https://raw.githubusercontent.com/{repo}/{commit}/{urllib.parse.quote(base + n)}", missing_ok=True) for n in UPSTREAM}
        found = {n: d for n, d in found.items() if d}
        if any(kinds(d) for d in found.values()):
            return found
    return {}


def read_exceptions(path):
    """{(library, version): (url, sha256, what upstream states)}"""
    with open(path, newline="") as f:
        return {(r["library"], r["version"]): (r["text"], r["sha256"], r["what upstream states"])
                for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)}


def texts_of(get, name, version, declared, files, place, exceptions, used):
    """(where the texts are from, [texts]) of one library, or a Gap."""
    if (name, version) in exceptions:
        used.add((name, version))
        url, sha, stated = exceptions[name, version]
        url, _, lines = url.partition("#L1-L")
        given = [get(url, sha)] if url else []
        if lines:
            given = [b"".join(given[0].splitlines(keepends=True)[:int(lines)])]
        return "exception", [*map(tidy, [*files.values(), *given]), tidy(f"{name} {version}: {stated}".encode())]

    def covered(files):
        have = set().union(*map(kinds, files.values()))
        return enough(declared, have) if declared not in ("", "see its text") else bool(have)

    if covered(files):
        return "package", [tidy(d) for d in files.values() if d.strip()]
    if place and covered(files | (found := upstream(get, place))):
        return "repository", [tidy(d) for d in [*files.values(), *found.values()] if d.strip()]
    raise Gap(f"{name} {version} has no text for {declared or 'its licence'}; its repository: {'/'.join(place) if place else 'not known'}")


def for_arm64():
    """From here on everything is about arm64: its pins, its file, and the targets its programs are built for."""
    global PINS, KEY, RUST
    PINS, KEY = HERE.parent / "shared/arm64/pins", "platforms.linux-arm64"
    lock = tomllib.loads((PINS / "mise.lock").read_text())["tools"]
    env = (PINS / "downloads.env").read_text()
    urls = {n.rpartition("/")[2].rpartition(":")[2]: e[0][KEY]["url"] for n, e in lock.items()}
    urls |= {n.lower(): re.search(rf"^{n}_URL=(.*)$", env, re.M)[1] for n in ("MISE", "UV")}
    # The name of a download says which of the two it is; mise's own says nothing, and is the GNU one.
    RUST = {n: (f"aarch64-unknown-linux-{'musl' if 'musl' in urls[n] else 'gnu'}", o) for n, (_, o) in RUST.items()}


def pinned():
    """{program: (version or tag, url, sha256)} of every program that is not a package."""
    env = dict(line.split("=", 1) for line in (PINS / "downloads.env").read_text().splitlines() if "=" in line)
    found = {n.lower(): (env[f"{n}_URL"], env[f"{n}_SHA256"]) for n in ("MISE", "UV", "VAULT")}
    for name, entries in tomllib.loads((PINS / "mise.lock").read_text())["tools"].items():
        entry = entries[0][KEY]
        found[name.rpartition("/")[2]] = (entry["url"], entry["checksum"].removeprefix("sha256:"))
    return found


def source_of(url):
    """The version and the address of the source of a release's download."""
    if m := re.match(r"https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/", url):
        return m[2], f"https://codeload.github.com/{m[1]}/tar.gz/refs/tags/{m[2]}"
    if m := re.match(r"https://gitlab\.com/([^/]+/([^/]+))/-/releases/([^/]+)/", url):
        return m[3], f"https://gitlab.com/{m[1]}/-/archive/{m[3]}/{m[2]}-{m[3]}.tar.gz"
    if m := re.match(r"https://releases\.hashicorp\.com/([a-z]+)/([0-9.]+)/", url):
        return f"v{m[2]}", f"https://codeload.github.com/hashicorp/{m[1]}/tar.gz/refs/tags/v{m[2]}"
    raise Gap(f"no source known for {url}")


def libraries_of(name, url, sha, get, work):
    """The version of a program and its libraries: [(library, version, how to get it)]."""
    version, source = source_of(url)
    binaries, archive = programs_of(get(url, sha)), get(source)
    own = tar_files(archive, lambda p: wanted(p) or p == "go.sum")
    sums = own.pop("go.sum", b"").decode()
    # Code of others that a project keeps in its own source; the files at the top are its own.
    folders = collections.defaultdict(dict)
    for path, data in own.items():
        if "/" in path:
            folders[path.rpartition("/")[0]][path] = data
    found = [(f"{name}'s source: {folder}", version, lambda _get, files=files: ("see its text", files, None))
             for folder, files in folders.items() if any(kinds(d) for d in files.values())]
    if name in GO:
        for program in binaries:
            path = work / "program"
            path.write_bytes(program)
            listing = subprocess.run(["go", "version", "-m", path], check=True, capture_output=True, text=True, cwd=work,
                                     env=os.environ | {"GOTOOLCHAIN": "local"}).stdout
            go, modules = go_modules(listing, sums)
            found += [(m, v, lambda g, a=(m, v, h): go_library(g, *a)) for m, v, h in modules]
            text = {n: get(f"https://raw.githubusercontent.com/golang/go/{go}/{n}") for n in ("LICENSE", "PATENTS")}
            found.append(("Go's standard library", go, lambda _get, text=text: ("BSD-3-Clause", text, None)))
        return version, found
    folder = work / "source" / f"{name}-{version}"
    if not folder.exists():
        folder.mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(folder, filter="data")
    folder = next(folder.iterdir())
    target, options = RUST[name]
    options = [*options, *newer_options(name, (folder / "Cargo.toml").read_text())]
    crates = lock_crates((folder / "Cargo.lock").read_text())
    inside = {c for c in cargo_tree(folder, work, target, options) if crates[c][0]}
    rust, files, std = rust_source(get, binaries, *RUST_VERSION.get(name, ()))
    found.append(("Rust's standard library", rust, lambda _get: ("MIT OR Apache-2.0", files, None)))
    if target.endswith("-musl"):
        found.append(("musl", "in Rust's target", lambda _get: ("MIT", {}, None)))
    checksums = {c: crates[c][0] for c in inside} | {c: std[c][0] for c in closure(std, "std")}
    for program in binaries:
        if more := linked(program) - set(checksums):
            raise Gap(f"{name} holds crates that cargo does not name: {sorted(more)[:5]}")
    return version, found + [(n, v, lambda g, a=(n, v, s): crate_library(g, *a)) for (n, v), s in checksums.items()]


# The file

def identity(text):
    return hashlib.sha256(text).hexdigest()[:16]


def pack(programs, rows, texts):
    """programs: [(name, version, sha256)]; rows: [(program, library, version, licence, from, ids)]."""
    head = ["Licence texts of the libraries built into the Go and Rust programs of this image, and what", "upstream states for a library without a text. Written by licences/libraries.py.", "",
            "The source of a crate: https://static.crates.io/crates/<library>/<library>-<version>.crate",
            "The source of a Go module: https://proxy.golang.org/<library>/@v/<version>.zip, a capital X written !x", "",
            "PROGRAMS: program, version, sha256 of its download, number of libraries"]
    count = collections.Counter(r[0] for r in rows)
    head += ["\t".join((*p, str(count[p[0]]))) for p in sorted(programs)]
    head += ["", "LIBRARIES: program, library, version, licence it declares, where the texts are from, texts"]
    head += ["\t".join((*r[:5], " ".join(r[5]))) for r in sorted(rows)]
    out = ["\n".join([*head, "", "TEXTS: each after a line with its name and its length in bytes", ""]).encode()]
    for name in sorted(texts):
        out += [f"\n=== {name} {len(texts[name])}\n".encode(), texts[name]]
    return lzma.compress(b"".join(out), preset=9 | lzma.PRESET_EXTREME)


def unpack(data):
    """(programs, rows, texts) of a packed file; a Gap when a line has no text or a text is not its own."""
    try:
        head, _, rest = lzma.decompress(data).partition(b"\nTEXTS: ")
        _, programs, rows = re.split(r"\n(?:PROGRAMS|LIBRARIES): .*\n", head.decode())
    except (lzma.LZMAError, ValueError) as e:
        raise Gap(f"it cannot be read: {e}") from e
    texts, at = {}, rest.find(b"\n") + 1
    while at < len(rest):
        line = re.compile(rb"\n=== ([0-9a-f]{16}) (\d+)\n").match(rest, at)
        if not line:
            raise Gap("a text is broken off")
        at = line.end() + int(line[2])
        texts[line[1].decode()] = rest[line.end():at]
    programs = [tuple(line.split("\t")) for line in programs.splitlines() if line]
    rows = [(*line.split("\t")[:5], line.split("\t")[5].split()) for line in rows.splitlines() if line]
    if wrong := [n for n, t in texts.items() if identity(t) != n]:
        raise Gap(f"the text {wrong[0]} was changed")
    if wrong := [r for r in rows if not r[5] or not set(r[5]) <= set(texts)]:
        raise Gap(f"{wrong[0][1]} {wrong[0][2]} in {wrong[0][0]} has no text")
    count = collections.Counter(r[0] for r in rows)
    if wrong := [p[0] for p in programs if count[p[0]] != int(p[3]) or not count[p[0]]] + sorted(set(count) - {p[0] for p in programs}):
        raise Gap(f"libraries of {wrong[0]} are missing")
    return programs, rows, texts


def check(data, pins):
    """The file must be whole and made from exactly the pinned programs."""
    programs, _, _ = unpack(data)
    if unknown := set(pins) - set(RUST) - set(GO) - set(OTHER):
        raise Gap(f"{min(unknown)} is a new program: say in libraries.py what it is written in")
    have, need = {p[0]: p[2] for p in programs}, {n: pin[1] for n, pin in pins.items() if n not in OTHER}
    if other := sorted(n for n in have.keys() | need.keys() if have.get(n) != need.get(n)):
        raise Gap(f"no licence texts for the pinned {', '.join(other)}")


def unchanged(path, pins, exceptions, get):
    """{program: (its line, its libraries, their texts)} of the file as it is, for each one that would come out the same: of the same
    version and download, so from the same lock file, and with the same exceptions."""
    if not path.exists():
        return {}
    programs, rows, texts = unpack(path.read_bytes())

    def stands(row):
        _, name, version, _, source, ids = row
        if (source == "exception") != ((name, version) in exceptions):
            return False
        return source != "exception" or {identity(t) for t in texts_of(get, name, version, "", {}, None, exceptions, set())[1]} <= set(ids)

    found = {}
    for name, version, sha, _ in programs:
        own = [r for r in rows if r[0] == name]
        if name in pins and pins[name][1] == sha and VERSION_OF(name) == version and all(map(stands, own)):
            found[name] = (name, version, sha), own, {i: texts[i] for r in own for i in r[5]}
    return found


def write(work, path, keep=False):
    downloads, exceptions = Downloads(work / "downloads"), read_exceptions(HERE / "library-exceptions.tsv")
    programs, rows, texts, used, gaps = [], [], {}, set(), []
    done = {}
    kept = unchanged(path, pinned(), exceptions, downloads.get) if keep else {}
    for name, (program, own, its) in sorted(kept.items()):
        programs.append(program)
        rows += own
        texts |= its
        used |= {r[1:3] for r in own if r[4] == "exception"}
        print(f"libraries: {name} {program[1]}: {len(own)}, kept as they are: the same version, download and exceptions", file=sys.stderr)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for name, (url, sha) in sorted(pinned().items()):
            if name in OTHER or name in kept:
                continue
            version, found = libraries_of(name, url, sha, downloads.get, work)
            programs.append((name, version, sha))

            def one(library, name=name):
                title, number, how = library
                licence, files, place = how(downloads.get)
                source, given = texts_of(downloads.get, title, number, licence, files, place, exceptions, used)
                return name, title, number, licence, source, given

            # A library that two programs share is one download, so ask for it once.
            jobs = {}
            for library in found:
                key = library[:2]
                jobs[key] = done.get(key) or done.setdefault(key, pool.submit(one, library))
            for job in jobs.values():
                try:
                    _, title, number, licence, source, given = job.result()
                except Gap as e:
                    gaps.append(f"{name}: {e}")
                    continue
                licence = licence if licence != "" else " AND ".join(sorted(set().union(*map(kinds, given))))
                texts |= {identity(t): t for t in given}
                rows.append((name, title, number, re.sub(r"\s+", " ", licence), source, sorted({identity(t) for t in given})))
            print(f"libraries: {name} {version}: {len(jobs)}", file=sys.stderr)
    gaps += [f"library-exceptions.tsv: {n} {v} is not needed" for n, v in sorted(set(exceptions) - used)]
    if gaps:
        raise Gap("\n  ".join([f"{len(gaps)} gaps, nothing written", *gaps]))
    data = pack(programs, rows, texts)
    check(data, pinned())
    path.write_bytes(data)
    libraries = {r[1:3]: r[4] for r in rows}
    print(f"libraries: {len(programs)} programs, {len(rows)} lines, {len(libraries)} libraries, {len(texts)} texts of "
          f"{sum(map(len, texts.values()))} bytes, packed {len(data)}; {dict(collections.Counter(libraries.values()))}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--work", type=pathlib.Path)
    what.add_argument("--check", action="store_true")
    ap.add_argument("--arm64", action="store_true", help="the file of the arm64 images, shared/arm64/pins/libraries.txt.xz")
    if VERSION_OF:
        ap.add_argument("--all", action="store_true", help="with --work: also the programs that have not changed")
    args = ap.parse_args()
    try:
        if args.arm64:
            for_arm64()
        if args.check:
            check((PINS / NAME).read_bytes(), pinned())
        else:
            args.work.mkdir(parents=True, exist_ok=True)
            write(args.work.resolve(), PINS / NAME, keep=bool(VERSION_OF) and not args.all)
    except (Gap, FileNotFoundError) as e:
        sys.exit(f"libraries: {e}\nlibraries: run licences/libraries.py --work <folder>, after a new pin too")


if __name__ == "__main__":
    main()

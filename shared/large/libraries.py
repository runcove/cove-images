#!/usr/bin/env python3
"""libraries.py: the licence texts of what the large images' stages bring that is no package, and of the libraries in it.

Usage: libraries.py --work <folder>     write pins/libraries.txt.xz (needs the network, cargo and go)
       libraries.py --check             does that file fit the pins? The build runs this first
       with --arm64: the same for pins/arm64/libraries.txt.xz, the file of the arm64 images

licences/libraries.py does the work, as for the base's programs, and says how. This adds the runtimes' own list of
programs. What is neither Go nor Rust has the licence files its makers keep: see OTHERS. The programs' own licences
are in the file too. library-exceptions.tsv beside this script has what upstream states where a library has no text.
Three have more than one source:
- pnpm is a Rust program with npm packages beside it, which bring their texts in its download.
- python: the makers of the ready-made Python put the texts of what they build in into a larger archive of the same
  release. The release's list of checksums must have the pinned download, and says the archive's checksum.
- rust: its makers' own list comes with the toolchain (stages/files/rust.sh keeps it under /usr/share/doc). Here is only
  what the lock files of the pinned release have and that list has not. rustup is a program of its own.
"""
import html
import importlib.util
import io
import json
import pathlib
import re
import tarfile
import tomllib

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("base_libraries", HERE.parent.parent / "licences/libraries.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

base.PINS, base.HERE = HERE / "pins", HERE
base.RUST = {"hyperfine": (base.GNU, []), "just": (base.MUSL, []), "watchexec": (base.GNU, ["-p", "watchexec-cli"]),
             "pnpm": (base.GNU, ["-p", "pnpm-cli"]),
             "rustup": (base.GNU, ["--no-default-features", "--features", "curl-backend,reqwest-native-tls,vendored-openssl,reqwest-rustls-tls"])}
base.RUST_VERSION = {}
base.GO = ("act", "helm", "k9s", "kubectl", "lazygit", "opentofu")
# Neither: the licence files of their source. Node's and Go's own are in their folders.
OTHERS = ("bun",)
base.GO += (*OTHERS, "python", "rust")  # so that check() asks for them too; libraries_of() below treats them apart
base.OTHER = ("go", "node")
# Licences of the parts of Python that the base's programs don't have.
base.KNOWN |= {name: re.compile(pattern.replace(" ", r"\s+"), re.S) for name, pattern in {
    "TCL": r"hereby grant permission to use, copy, modify, distribute", "FTL": r"The FreeType Project LICENSE.*Legal Terms",
    "X11": r"Permission to use, copy, modify, distribute, and sell this software",
    "SQLite": r"has been dedicated to the public domain", "PSF-2.0": r"PYTHON SOFTWARE FOUNDATION LICENSE VERSION 2 "}.items()}

_source_of, _go_modules, _libraries_of = base.source_of, base.go_modules, base.libraries_of


def pinned():
    found = {}
    for name, entries in tomllib.loads((base.PINS / "mise.lock").read_text())["tools"].items():
        entry = entries[0][base.KEY]
        found[name.rpartition("/")[2]] = (entry["url"], entry["checksum"].removeprefix("sha256:"))
    env = dict(line.split("=", 1) for line in (base.PINS / "rust.env").read_text().splitlines() if "=" in line)
    return found | {"rust": (env["RUST_MANIFEST_URL"], env["RUST_MANIFEST_SHA256"]), "rustup": (env["RUSTUP_URL"], env["RUSTUP_SHA256"])}


def source_of(url):
    if m := re.match(r"https://static\.rust-lang\.org/rustup/archive/([0-9.]+)/", url):
        return m[1], f"https://codeload.github.com/rust-lang/rustup/tar.gz/refs/tags/{m[1]}"
    for form, repo in ((r"https://dl\.k8s\.io/(v[0-9.]+)/", "kubernetes/kubernetes"), (r"https://get\.helm\.sh/helm-(v[0-9.]+)-", "helm/helm")):
        if m := re.match(form, url):
            return m[1], f"https://codeload.github.com/{repo}/tar.gz/refs/tags/{m[1]}"
    return _source_of(url)


def go_modules(listing, sums):
    """Without what the program's own source holds: the parts of Kubernetes, or a changed copy of a library (OpenTofu).

    The licence files of such a folder are taken from that source."""
    lines = []
    for line in listing.splitlines():
        if re.match(r"\t=>\t\./", line):
            lines.pop()
        else:
            lines.append(line)
    if any(line.split("\t")[1:3] == ["mod", "k8s.io/kubernetes"] for line in lines):
        lines = [line for line in lines if not re.match(r"\t(dep\tk8s\.io/[\w-]+\t(v0\.0\.0|\(devel\))\t*$)", line)]
    return _go_modules("\n".join(lines), sums)


def npm_packages(data):
    """The npm packages in a download: [(name, version, how to get it)]."""
    folders = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for member in tar:
            place = re.match(r"(?:.*/)?node_modules/((?:@[^/]+/)?[^/]+)/(.+)", member.name)
            # Equal files are links to each other in there.
            if place and (member.isfile() or member.islnk()) and (place[2] == "package.json" or base.wanted(place[2])):
                folders.setdefault(place[1], {})[place[2]] = tar.extractfile(member).read()
    found = []
    for files in folders.values():
        about = json.loads(files.pop("package.json"))
        found.append((about["name"], about["version"], lambda _get, a=about, f=files: (a["license"], f, None)))
    return found


def python_parts(url, sha, get):
    release, name = url.rsplit("/", 1)
    name = name.replace("%2B", "+")
    sums = dict(reversed(line.split()) for line in get(f"{release}/SHA256SUMS").decode().splitlines())
    if sums.get(name) != sha:
        raise base.Gap(f"the release's list of checksums does not have the pinned {name}")
    full = name.replace("install_only_stripped.tar.gz", "pgo+lto-full.tar.zst")
    files = base.tar_files(get(f"{release}/{full.replace('+', '%2B')}", sums[full]), lambda p: p == "PYTHON.json" or p.startswith("licenses/"))
    about, tag = json.loads(files["PYTHON.json"]), release.rsplit("/", 1)[1]
    parts = json.loads(get(f"https://raw.githubusercontent.com/astral-sh/python-build-standalone/{tag}/pythonbuild/downloads.json"))
    built = [part for variants in about["build_info"]["extensions"].values() for part in variants]
    if bare := [part["links"] for part in built if any("path_static" in x for x in part["links"]) and not part.get("license_paths")]:
        raise base.Gap(f"python does not say the licence of {bare[0]}")
    found = []
    for path in sorted({about["license_path"], *(p for part in built for p in part.get("license_paths") or ())}):
        # One text may be for several parts (Tcl and Tk); of Python itself the list has other versions too.
        for part, x in parts.items():
            if x.get("license_file") == path.rpartition("/")[2] and "windows" not in part and (not part.startswith("cpython") or x["version"] == about["python_version"]):
                texts = {path: files[path], "source": f"{part} {x['version']}: its source is {x['url']} (sha256 {x['sha256']})\n".encode()}
                found.append((part, x["version"], lambda _get, texts=texts: ("see its text", texts, None)))
    return f"{about['python_version']}+{tag}", found


def rust_parts(url, sha, get):
    """The crates in the release's lock files that its makers' list doesn't name, such as OpenSSL in cargo."""
    manifest = tomllib.loads(get(url, sha).decode())
    rustc = manifest["pkg"]["rustc"]["target"][base.RUST["rustup"][0]]
    said = base.tar_files(get(rustc["xz_url"], rustc["xz_hash"]), lambda p: re.search(r"/share/doc/rust/COPYRIGHT[^/]*\.html$", p))
    listed = set(re.findall(r"<h3>\W*([\w-]+?-\d+\.\d+\.\d[\w.+-]*)</h3>", html.unescape(b"".join(said.values()).decode())))
    source = next(x for x in manifest["artifacts"]["source-code"]["target"]["*"] if x["url"].endswith("-src.tar.xz"))
    locks = base.tar_files(get(source["url"], source["hash-sha256"]), lambda p: p in ("Cargo.lock", "library/Cargo.lock", "src/tools/cargo/Cargo.lock", "src/tools/rust-analyzer/Cargo.lock"))
    crates = {c: s for lock in locks.values() for c, (s, _) in base.lock_crates(lock.decode()).items() if s}
    if len(said) != 2 or len(locks) != 4 or len(crates) - 200 > len(listed):
        raise base.Gap("the makers' list of Rust's libraries was not found")
    version = manifest["pkg"]["rustc"]["version"].split()[0]
    return version, [(n, v, lambda g, a=(n, v, s): base.crate_library(g, *a)) for (n, v), s in crates.items() if f"{n}-{v}" not in listed]


def libraries_of(name, url, sha, get, work):
    if name in ("python", "rust"):
        return {"python": python_parts, "rust": rust_parts}[name](url, sha, get)
    version, source = source_of(url)
    top = base.tar_files(get(source), lambda p: "/" not in p and base.wanted(p))
    own = [(f"{name} itself", version, lambda _get: ("", top, None))]
    if name not in OTHERS:
        version, found = _libraries_of(name, url, sha, get, work)
        return version, own + found + (npm_packages(get(url, sha)) if name == "pnpm" else [])
    folders = {}
    for path, data in base.tar_files(get(source), base.wanted).items():
        if "/" in path and base.kinds(data):
            folders.setdefault(path.rpartition("/")[0], {})[path] = data
    return version, own + [(f"{name}'s source: {f}", version, lambda _get, files=files: ("see its text", files, None)) for f, files in folders.items()]


def for_arm64():
    base.PINS, base.KEY = HERE / "pins/arm64", "platforms.linux-arm64"
    base.RUST = {n: (target.replace("x86_64", "aarch64"), options) for n, (target, options) in base.RUST.items()}


base.for_arm64 = for_arm64
base.pinned, base.source_of, base.go_modules, base.libraries_of = pinned, source_of, go_modules, libraries_of
if __name__ == "__main__":
    base.main()

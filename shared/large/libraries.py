#!/usr/bin/env python3
"""libraries.py: the licence texts of what the large images' stages bring that is no package, and of the libraries in it.

Usage: libraries.py --work <folder>     write pins/libraries.txt.xz (needs the network, cargo and go)
       libraries.py --check             does that file fit the pins? The build runs this first

licences/libraries.py does the work, as for the base's programs, and says how. This adds the runtimes' own list of
programs. What is neither Go nor Rust has the licence files its makers keep: see OTHERS. The programs' own licences
are in the file too. library-exceptions.tsv beside this script has what upstream states where a library has no text.
"""
import importlib.util
import pathlib
import re
import tomllib

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("base_libraries", HERE.parent.parent / "licences/libraries.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

base.PINS, base.HERE = HERE / "pins", HERE
base.RUST = {"hyperfine": (base.GNU, []), "just": (base.MUSL, []), "watchexec": (base.GNU, ["-p", "watchexec-cli"])}
base.RUST_VERSION = {}
base.GO = ("act", "dive", "helm", "k9s", "kubectl", "lazygit", "opentofu")
# Neither: the licence files of their source. Node's, Go's and Python's own are also in their folders.
OTHERS = ("bun", "pnpm")
base.GO += OTHERS  # so that check() asks for them too; libraries_of() below treats them apart
base.OTHER = ("go", "node", "python")

_source_of, _go_modules, _libraries_of = base.source_of, base.go_modules, base.libraries_of


def pinned():
    found = {}
    for name, entries in tomllib.loads((base.PINS / "mise.lock").read_text())["tools"].items():
        entry = entries[0]["platforms.linux-x64"]
        found[name.rpartition("/")[2]] = (entry["url"], entry["checksum"].removeprefix("sha256:"))
    return found


def source_of(url):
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


def libraries_of(name, url, sha, get, work):
    version, source = source_of(url)
    top = base.tar_files(get(source), lambda p: "/" not in p and base.wanted(p))
    own = [(f"{name} itself", version, lambda _get: ("", top, None))]
    if name not in OTHERS:
        version, found = _libraries_of(name, url, sha, get, work)
        return version, own + found
    folders = {}
    for path, data in base.tar_files(get(source), base.wanted).items():
        if "/" in path and base.kinds(data):
            folders.setdefault(path.rpartition("/")[0], {})[path] = data
    return version, own + [(f"{name}'s source: {f}", version, lambda _get, files=files: ("see its text", files, None)) for f, files in folders.items()]


base.pinned, base.source_of, base.go_modules, base.libraries_of = pinned, source_of, go_modules, libraries_of
if __name__ == "__main__":
    base.main()

#!/usr/bin/env python3
"""scan-folder-real.py <folder with syft and grype>: does the scan stop at an old package of each kind that our images hold?

By hand, and whenever tools.sh gets another syft or grype: it needs the real programs and grype's data, and objcopy. One package for
each of syft's readers that finds something in an image. Each has to be found at its place, by its reader, with a serious weakness that has
a repair. Not here: syft's readers of Windows programs and snaps, and the kernel's modules, for which grype knows nothing.
"""
import importlib.util
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("test_rpm", ROOT / "tests/test-rpm.py")
test_rpm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(test_rpm)

TEXTS = {
    "npm, installed": ("usr/lib/node_modules/lodash/package.json", '{"name": "lodash", "version": "4.17.4"}'),
    "npm, lock file": ("opt/a/package-lock.json", '{"name": "a", "version": "1.0.0", "lockfileVersion": 3, "packages": {"": {"name": "a", "version": "1.0.0"}, '
                       '"node_modules/minimist": {"version": "0.0.8", "resolved": "https://registry.npmjs.org/minimist/-/minimist-0.0.8.tgz"}}}'),
    "python, installed": ("usr/lib/python3/dist-packages/Jinja2-2.10.dist-info/METADATA", "Metadata-Version: 2.1\nName: Jinja2\nVersion: 2.10\n"),
    "python, list": ("opt/a/requirements.txt", "django==2.0\n"),
    "go, go.mod": ("opt/a/go.mod", "module example.org/a\n\ngo 1.20\n\nrequire golang.org/x/net v0.1.0\n"),
    "rust, Cargo.lock": ("opt/a/Cargo.lock", 'version = 3\n\n[[package]]\nname = "smallvec"\nversion = "0.6.9"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\n'),
    "program by its text": ("usr/local/bin/node", "node.js/v12.0.0\n"),
    "github action": (".github/workflows/a.yml", "on: push\njobs:\n  a:\n    runs-on: x\n    steps:\n      - uses: tj-actions/changed-files@v44.0.0\n"),
}


def debian(tree, syft):
    """{kind: place} of everything but rpm."""
    (tree / "etc").mkdir()
    (tree / "etc/os-release").write_text('NAME="Debian GNU/Linux"\nID=debian\nVERSION_ID="13"\n')
    places = {}
    for kind, (path, text) in TEXTS.items():
        places[kind] = path
        (tree / path).parent.mkdir(parents=True, exist_ok=True)
        (tree / path).write_text(text)
    places["deb"] = "var/lib/dpkg/status"
    (tree / "var/lib/dpkg").mkdir(parents=True)
    (tree / places["deb"]).write_text("Package: openssl\nStatus: install ok installed\nArchitecture: amd64\nVersion: 3.0.0-1\nMaintainer: a\nDescription: a\n\n")
    places["java"] = "opt/a/log4j-core-2.14.1.jar"
    with zipfile.ZipFile(tree / places["java"], "w") as jar:
        jar.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\nImplementation-Title: log4j-core\nImplementation-Version: 2.14.1\n")
        jar.writestr("META-INF/maven/org.apache.logging.log4j/log4j-core/pom.properties", "groupId=org.apache.logging.log4j\nartifactId=log4j-core\nversion=2.14.1\n")
    # syft is a Go program: in this copy, its list of libraries names an old one.
    places["go, program"] = "usr/local/bin/a-go-program"
    program, name = syft.read_bytes(), b"dep\tgolang.org/x/net\tv"
    start = program.index(name) + len(name)
    length = program.index(b"\t", start) - start
    old = {5: b"0.1.0", 6: b"0.10.0"}[length]  # as long as the one it replaces
    (tree / places["go, program"]).write_bytes(program.replace(name + program[start:start + length], name + old))
    places["rust, program"] = "usr/local/bin/a-rust-program"
    part = tree.parent / "parts"
    part.write_bytes(zlib.compress(json.dumps({"packages": [{"name": "a", "version": "1.0.0", "source": "local", "dependencies": [1], "root": True},
                                                            {"name": "smallvec", "version": "0.6.9", "source": "crates.io"}]}).encode()))
    subprocess.run(["objcopy", "--add-section", f".dep-v0={part}", shutil.which("true"), tree / places["rust, program"]], check=True)
    return places


def fedora(tree, _syft):
    (tree / "etc").mkdir()
    (tree / "etc/os-release").write_text('NAME="Fedora Linux"\nID=fedora\nVERSION_ID=44\n')
    path = "usr/lib/sysimage/rpm/rpmdb.sqlite"
    (tree / path).parent.mkdir(parents=True)
    test_rpm.database(tree / path, test_rpm.blob("kernel", "1.0", "1.fc44"))
    return {"rpm": path}


def main():
    programs, bad = pathlib.Path(sys.argv[1]).resolve(), 0
    with tempfile.TemporaryDirectory() as folder:
        for make in (debian, fedora):
            tree = pathlib.Path(folder) / make.__name__ / "tree"
            tree.mkdir(parents=True)
            places = make(tree, programs / "syft")
            done = subprocess.run([ROOT / ".github/scan-folder.sh", programs, tree, "--only-fixed", "--fail-on", "high", "-o", "json"], capture_output=True, text=True, check=False)
            if done.returncode != 2:
                print(f"FAIL: {make.__name__}: the scan ended with {done.returncode}: {done.stderr[-500:]}")
                bad = 1
                continue
            serious = [m for m in json.loads(done.stdout)["matches"] if m["vulnerability"]["severity"] in ("High", "Critical") and m["vulnerability"]["fix"]["state"] == "fixed"]
            for kind, place in places.items():
                found = {f"{m['artifact']['type']} {m['artifact']['name']} {m['artifact']['version']}" for m in serious if f"/{place}" in {p["path"] for p in m["artifact"]["locations"]}}
                print(f"{'ok' if found else 'FAIL'}: {kind}: {', '.join(sorted(found)[:3]) or 'not found'}")
                bad |= not found
    return int(bad)


if __name__ == "__main__":
    sys.exit(main())

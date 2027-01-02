#!/usr/bin/env python3
"""The step of stages/agents/install.sh that installs npm's packages, with a real npm and small packages from a server in this process.
What a lock file can do to bring in a file from elsewhere must stop it: once in `pins.py signed`, which asks lock() first, and where npm
would do it, also in `pins.py installed`. Needs npm, no network. NPM_CLI=<npm-cli.js> takes another npm."""
import base64
import concurrent.futures
import copy
import hashlib
import http.server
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
import threading
import unittest

sys.dont_write_bytecode = True
STAGE = pathlib.Path(__file__).resolve().parent.parent / "shared/large/stages/agents"
PINS = STAGE.parent.parent / "pins/agents"
spec = importlib.util.spec_from_file_location("pins", STAGE / "pins.py")
pins = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pins)
PROCESSOR = {"arm64": "aarch64"}.get(os.uname().machine, os.uname().machine)
CODEX, GEMINI, PI = pins.NPM.values()
FOREIGN = "a file from elsewhere"


def packed(name, version, text="ours", **more):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        for file, content in {"package.json": json.dumps({"name": name, "version": version} | more), "index.js": f"// {text}\n"}.items():
            info = tarfile.TarInfo(f"package/{file}")
            info.size, info.mode = len(content), 0o755
            tar.addfile(info, io.BytesIO(content.encode()))
    return data.getvalue()


def integrity(data):
    return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()


@unittest.skipUnless(shutil.which("npm") or os.environ.get("NPM_CLI") or os.environ.get("CI"), "no npm here")  # on GitHub it has to be there
class NpmInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = {}
        cls.entries = {}
        def package(name, version, entry_name=None, **fields):
            data = packed(name, version, **fields)
            short = name.rpartition("/")[2]
            cls.files[f"/{name}/-/{short}-{version}.tgz"] = data
            cls.entries[f"node_modules/{entry_name or name}"] = {"version": version, "resolved": f"{pins.NPMS}{name}/-/{short}-{version}.tgz", "integrity": integrity(data)} | fields
        platforms = {"linux-x64": ("linux", "x64"), "linux-arm64": ("linux", "arm64"), "win32-x64": ("win32", "x64")}
        package(CODEX, "1.0.0", bin={"codex": "index.js"}, optionalDependencies={f"{CODEX}-{p}": f"npm:{CODEX}@1.0.0-{p}" for p in platforms})
        for p, (system, cpu) in platforms.items():
            package(CODEX, f"1.0.0-{p}", f"{CODEX}-{p}", os=[system], cpu=[cpu])
            cls.entries[f"node_modules/{CODEX}-{p}"] |= {"name": CODEX, "optional": True}
        package(GEMINI, "1.0.0", bin={"gemini": "index.js"}, dependencies={"small": "^2.0.0"})
        package(PI, "1.0.0", bin={"pi": "index.js"}, dependencies={"small": ">=2 <3", "other": "~1.0.0 || 3.x"})
        package("small", "2.0.0")
        package("other", "1.0.0")
        cls.files["/x.tgz"] = packed("small", "2.0.0", FOREIGN)
        cls.files["/fresh/-/fresh-1.0.0.tgz"] = packed("fresh", "1.0.0", FOREIGN)
        cls.signatures = {f"{e.get('name') or p.rpartition('node_modules/')[2]}@{e['version']}": e["integrity"] for p, e in cls.entries.items()}
        # Another file at npm's own address, with its right checksum: npm signed another one.
        cls.files["/small/-/small-2.0.1.tgz"] = packed("small", "2.0.1", FOREIGN)
        cls.signatures["small@2.0.1"] = integrity(b"another file")
        keys = pathlib.Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, keys)
        subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", keys / "key"], check=True, capture_output=True)
        public = subprocess.run(["openssl", "ec", "-in", keys / "key", "-pubout", "-outform", "DER"], check=True, capture_output=True).stdout
        cls.code = (STAGE / "pins.py").read_text().replace("\nKEYS = {\n", f'\nKEYS = {{\n    "SHA256:test": "{base64.b64encode(public).decode()}",\n')
        for package, checksum in cls.signatures.items():
            signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", keys / "key"], input=f"{package}:{checksum}".encode(), check=True, capture_output=True).stdout
            cls.signatures[package] = ["SHA256:test", base64.b64encode(signature).decode()]
        files = cls.files
        class Server(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                path = self.path.replace("%2f", "/")
                data = files.get(path)
                if data is None and any(f.startswith(f"{path}/-/") for f in files):
                    name, versions = path[1:], {}
                    for f, content in files.items():
                        if f.startswith(f"{path}/-/"):
                            version = f.removesuffix(".tgz").partition(f"/-/{name.rpartition('/')[2]}-")[2]
                            versions[version] = {"name": name, "version": version, "dist": {"tarball": f"http://{self.headers['Host']}{f}", "integrity": integrity(content)}}
                    data = json.dumps({"name": name, "dist-tags": {"latest": version}, "versions": versions}).encode()
                self.send_response(200 if data else 404)
                self.send_header("Content-Length", str(len(data or b"")))
                self.end_headers()
                self.wfile.write(data or b"")

            def log_message(self, *_):
                pass
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.address = f"http://127.0.0.1:{cls.server.server_port}"
        script = (STAGE / "install.sh").read_text()
        start = script.index("# Codex, Gemini CLI, pi\n")
        cls.step = script[start:script.index("\none() {", start)]

    def install(self, change=None, without=(), processor=PROCESSOR):
        """(exit code, what it said, whether the foreign file is there, whether it came to npm's own question)"""
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        for d in ("run", "pins/agents", "A/npm", "bin", "home"):
            (tmp / d).mkdir(parents=True)
        asked = {"name": "cove-agents", "private": True, "dependencies": {CODEX: "1.0.0", GEMINI: "1.0.0", PI: "1.0.0"}}
        packages = {"": {"name": "cove-agents", "dependencies": asked["dependencies"]}} | copy.deepcopy(self.entries)
        whole = {"name": "cove-agents", "lockfileVersion": 3, "requires": True, "packages": packages}
        if change:
            change(packages, asked, whole)
        # The foreign file lies also where npm could find it by a plain name.
        for d in (tmp / "A/npm", tmp):
            (d / "x.tgz").write_bytes(self.files["/x.tgz"])
        (tmp / "pins/agents/package.json").write_text(json.dumps(asked))
        (tmp / "pins/agents/package-lock.json").write_text(json.dumps(whole))
        # agent-browser, goose and agent-desktop as they are
        shutil.copy(PINS / "pins.json", tmp / "pins/agents")
        shutil.copytree(PINS / "signed", tmp / "pins/agents/signed")
        named = {f"{e.get('name') or p.rpartition('node_modules/')[2]}@{e.get('version')}" for p, e in packages.items() if p}
        browser = {k: v for k, v in json.loads((PINS / "signed/npm.json").read_text()).items() if k.startswith(("agent-browser@", "@agent-browser/"))}
        (tmp / "pins/agents/signed/npm.json").write_text(json.dumps(browser | {k: v for k, v in self.signatures.items() if k in named}))
        (tmp / "run/real.py").write_text(self.code)
        # Without one of the two checks the other one is alone.
        (tmp / "run/pins.py").write_text(f"import runpy, sys\nif sys.argv[1] in {tuple(without)!r}:\n    sys.exit()\n"
                                         f"runpy.run_path({str(tmp / 'run/real.py')!r}, run_name='__main__')\n")
        npm = f'node {os.environ["NPM_CLI"]}' if os.environ.get("NPM_CLI") else shutil.which("npm")
        (tmp / "bin/npm").write_text(f'#!/bin/sh\nif [ "$1" = audit ]; then echo asked; exit; fi\nexec {npm} "$@"\n')
        (tmp / "bin/npm").chmod(0o755)
        env = os.environ | {"PATH": f"{tmp}/bin:{os.environ['PATH']}", "RUN": str(tmp / "run"), "PINS": str(tmp / "pins"), "A": str(tmp / "A"), "CPU": processor,
                            "npm_config_registry": self.address, "npm_config_cache": str(tmp / "cache"), "npm_config_userconfig": "/dev/null",
                            "npm_config_update_notifier": "false", "npm_config_fetch_retries": "0", "PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run(["bash", "-c", 'set -euo pipefail\nretry() { "$@"; }\n' + self.step], env=env, cwd=tmp, check=False, capture_output=True, text=True, timeout=300)
        there = any(FOREIGN in f.read_text() for f in (tmp / "A/npm/node_modules").rglob("index.js")) if (tmp / "A/npm/node_modules").is_dir() else False
        return done.returncode, done.stdout + done.stderr, there, "asked" in done.stdout

    def test_as_it_should_be(self):
        code, said, there, asked = self.install()
        self.assertEqual((code, there, asked), (0, False, True), said)
        self.assertIn("npm installed 6 packages", said)

    def test_a_file_from_elsewhere(self):
        elsewhere, small, pi = self.address + "/x.tgz", "node_modules/small", f"node_modules/{PI}"
        foreign = {"version": "2.0.0", "resolved": elsewhere, "integrity": integrity(self.files["/x.tgz"])}
        fresh = {"version": "1.0.0", "resolved": self.address + "/fresh/-/fresh-1.0.0.tgz", "integrity": integrity(self.files["/fresh/-/fresh-1.0.0.tgz"])}
        def says(where, spec):
            """pi names small by an address; small's own entry stays as it was."""
            def change(packages, _asked, _whole):
                del packages[pi]["dependencies"]["small"]
                packages[pi].setdefault(where, {})["small"] = spec
            return change
        def overrides(packages, asked, whole):
            asked["overrides"] = {"small": elsewhere}
        def overrides_in_lock(packages, asked, whole):
            overrides(packages, asked, whole)
            packages[""]["overrides"] = asked["overrides"]
        def direct(packages, asked, _whole):
            asked["dependencies"][PI] = packages[""]["dependencies"][PI] = elsewhere
        def unnamed(packages, _asked, _whole):
            packages[pi]["dependencies"]["fresh"] = "1.0.0"
        def put(path, entry, **more):
            def change(packages, _asked, _whole):
                packages[path] = packages.get(path, {}) | entry | more
            return change
        # True: this npm brings the foreign file in when nobody looks. None: it depends on npm's version.
        cases = {
            "an address in dependencies": (says("dependencies", elsewhere), True), "in optionalDependencies": (says("optionalDependencies", elsewhere), True),
            "in peerDependencies": (says("peerDependencies", elsewhere), True), "another package's name": (says("dependencies", "npm:fresh@1.0.0"), None),
            "a file's name": (says("dependencies", "x.tgz"), None), "a file": (says("dependencies", "file:x.tgz"), None), "a label": (says("dependencies", "latest"), None),
            "overrides": (overrides, None), "overrides, in both files": (overrides_in_lock, None), "one of the three itself": (direct, None),
            "a package without an entry": (unnamed, None), "inside a bundle": (put("node_modules/fresh", fresh, inBundle=True), None),
            "its own entry": (put(small, foreign), None), "a second copy deeper down": (put(f"{pi}/node_modules/small", foreign), None),
            "a second copy, as if in a bundle": (put(f"{pi}/node_modules/small", foreign, inBundle=True), None),
            "a link": (put(small, {"resolved": "x.tgz", "link": True}), None),
        }
        runs = [(why, without) for why in cases for without in ((), ("installed",), ("signed",))]
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            results = dict(zip(runs, pool.map(lambda r: self.install(cases[r[0]][0], r[1]), runs), strict=True))
        open_to, second = [], []
        for why, (_, brings) in cases.items():
            with self.subTest(why):
                # The first check alone is enough for each, and npm doesn't even start. Only a package without an entry npm refuses itself.
                for without in ((), ("installed",)):
                    code, said, there, asked = results[why, without]
                    self.assertEqual((code != 0, there, asked), (True, False, False), said)
                    self.assertRegex(said, r"Missing: fresh@1\.0\.0 from lock file" if why == "a package without an entry" else r"package(-lock)?\.json: ")
                # Without it: does npm bring the file, and does the second check see that?
                code, said, there, asked = results[why, ("signed",)]
                if there and (code == 0 or "npm installed something else" in said):
                    open_to.append(why)
                    second += [why] if code else []
                if brings:
                    self.assertEqual((code != 0, there, asked), (True, True, False), said)
                    self.assertIn("npm installed something else", said)
        if os.environ.get("SHOW"):
            print(f"\nnpm lets in: {open_to}\nof these the second check stops: {second}")
            print("\n".join(f"{why}: {results[why, ('lock',)][1].strip()[-230:]!r}" for why in cases))
        # An entry that names the foreign file itself is the first check's alone: there npm does what the lock file says.
        self.assertLessEqual(set(open_to) - set(second), {"its own entry", "a second copy deeper down", "inside a bundle", "a second copy, as if in a bundle"})

    def test_the_whole_chain(self):
        """Installed = the lock file = what npm signed. Here the lock file and npm agree, and only the signature is on another file."""
        def other_file(packages, _asked, _whole):
            packages["node_modules/small"] |= {"version": "2.0.1", "resolved": f"{pins.NPMS}small/-/small-2.0.1.tgz", "integrity": integrity(self.files["/small/-/small-2.0.1.tgz"])}
        def two_checksums(packages, _asked, _whole):
            packages[f"node_modules/{PI}/node_modules/small"] = packages["node_modules/small"] | {"integrity": integrity(self.files["/x.tgz"])}
        for change, says in ((other_file, "npm did not sign small@2.0.1"), (two_checksums, "small@2.0.0 has two different checksums")):
            code, said, there, asked = self.install(change)
            self.assertEqual((code != 0, there, asked), (True, False, False), said)
            self.assertIn(says, said)
        code, said, there, _ = self.install(other_file, ("signed",))
        self.assertEqual((code, there), (0, True), said)

    def test_what_is_missing(self):
        # For another platform it may be missing. For the wrong processor the right one's package is.
        code, said, _, _ = self.install(processor={"x86_64": "aarch64"}.get(PROCESSOR, "x86_64"))
        self.assertNotEqual(code, 0)
        self.assertRegex(said, rf"{re.escape(CODEX)}-linux-\w+ is missing")


if __name__ == "__main__":
    unittest.main()

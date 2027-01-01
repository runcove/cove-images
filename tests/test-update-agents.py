#!/usr/bin/env python3
"""test-update-agents.py: shared/large/update-agents.py against makers that answer from a dictionary."""
import base64
import contextlib
import datetime
import hashlib
import importlib.util
import io
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("update_agents", ROOT / "shared/large/update-agents.py")
agents = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agents)
REAL = json.loads((agents.PINS / "pins.json").read_text())
API, NPM = "https://api.github.com/repos/", agents.NPM


def ago(days):
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def raised(version, part=-1, by=1):
    parts = version.split(".")
    parts[part] = str(int(parts[part]) + by)
    return ".".join(parts)


def sha(data):
    return hashlib.sha256(data).hexdigest()


class UpdateAgents(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = pathlib.Path(folder.name)
        self.pins, self.work = self.tmp / "pins/agents", self.tmp / "work"
        shutil.copytree(agents.PINS, self.pins)
        for f in ("cosign.env", "arm64/cosign.env"):
            (self.tmp / "pins" / f).parent.mkdir(exist_ok=True)
            shutil.copyfile(agents.PINS.parent / f, self.tmp / "pins" / f)
        self.work.mkdir()
        self.web, self.said, self.checked = {}, [], []
        self.refuse = None
        def signed(name, pin, _staged, _work):
            self.checked.append((name, pin["version"]))
            if name == self.refuse:
                raise agents.Stays("not its maker's")
        self.licences = {}
        def get(url):
            if url.startswith("https://raw.githubusercontent.com/"):
                return self.licences.get(url.split("/")[5].lstrip("rust-v"), b"Copyright 2026 Somebody\nApache License, Version 2.0 TERMS AND CONDITIONS FOR USE")
            if url not in self.web:
                raise OSError(f"404 {url}")
            return self.web[url] if isinstance(self.web[url], bytes) else json.dumps(self.web[url]).encode()
        self.real_signed = agents.signed
        for name, value in (("PINS", self.pins), ("get", get), ("signed", signed)):
            patch = mock.patch.object(agents, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def release(self, name, version, days=10, tag="v", digest=True, **more):
        pin, assets = REAL[name], []
        for p in agents.agent_pins.PROCESSORS:
            url = pin[p]["url"].replace(pin["version"], version)
            assets.append({"name": url.rpartition("/")[2], "browser_download_url": url, "size": 41_600_000, "updated_at": ago(days),
                           "digest": "sha256:" + sha(url.encode()) if digest else None})
        return {"tag_name": tag + version, "published_at": ago(days), "draft": False, "prerelease": False, "assets": assets} | more

    def releases(self, name, *some):
        self.web[API + "/".join(REAL[name]["x86_64"]["url"].split("/")[3:5]) + "/releases?per_page=100"] = list(some)

    def statement(self, *files, kind="https://slsa.dev/provenance/v1"):
        """files: (name, checksum in hex)"""
        said = {"predicateType": kind, "subject": [{"name": n, "digest": {"x": d}} for n, d in files]}
        return {"attestations": [{"bundle": {"dsseEnvelope": {"payload": base64.b64encode(json.dumps(said).encode()).decode()}}}]}

    def npm_signs(self, name, version, integrity, signed=None):
        """npm's answer for one version, signed with a key that counts as npm's during this test."""
        key = self.tmp / "npm.key"
        if not key.exists():
            subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", key], check=True, capture_output=True)
            public = subprocess.run(["openssl", "ec", "-in", key, "-pubout", "-outform", "DER"], check=True, capture_output=True).stdout
            patch = mock.patch.dict(agents.agent_pins.KEYS, {"SHA256:test": base64.b64encode(public).decode()})
            patch.start()
            self.addCleanup(patch.stop)
        signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key], input=(signed or f"{name}@{version}:{integrity}").encode(), check=True, capture_output=True).stdout
        self.web[f"{NPM}{name.replace('/', '%2f')}/{version}"] = {"dist": {"integrity": integrity, "signatures": [{"keyid": "SHA256:test", "sig": base64.b64encode(signature).decode()}]}}

    def package(self, name, versions, latest=None, **entries):
        self.web[NPM + name.replace("/", "%2f")] = {
            "dist-tags": {"latest": latest or max(versions, key=agents.number)}, "time": {v: ago(d) for v, d in versions.items()},
            "versions": {v: entries.get("e" + v.replace(".", "_"), {"dist": {"integrity": "sha512-" + base64.b64encode(hashlib.sha512(v.encode()).digest()).decode()}}) for v in versions}}

    def update(self, **asked):
        """(what the pins say afterwards, why the others stay)"""
        before = {f: f.read_bytes() for f in self.pins.rglob("*") if f.is_file()}
        held = agents.update({n.replace("_", "-"): v for n, v in asked.items()}, self.pins, self.work, self.said.append)
        now = json.loads((self.pins / "pins.json").read_text())
        if len(held) == len(asked):
            self.assertEqual(before, {f: f.read_bytes() for f in self.pins.rglob("*") if f.is_file()})
        return now, held

    def test_which_release(self):
        old = REAL["crush"]["version"]
        small, young, big = raised(old), raised(old, by=2), raised(old, 0)
        self.releases("crush", self.release("crush", big), self.release("crush", young, days=2), self.release("crush", small), self.release("crush", old, days=20))
        new, held = self.update(crush="")
        self.assertEqual((new["crush"]["version"], held), (small, {}))
        self.assertEqual(new["crush"]["size"], "42 MB")
        for p in agents.agent_pins.PROCESSORS:
            self.assertEqual(new["crush"][p], {"url": REAL["crush"][p]["url"].replace(old, small), "sha256": sha(REAL["crush"][p]["url"].replace(old, small).encode())})
        self.assertEqual({n: p for n, p in new.items() if n != "crush"}, {n: p for n, p in REAL.items() if n != "crush"})
        self.assertIn(big, " ".join(self.said))
        self.assertEqual(self.checked, [("crush", small)])
        # Somebody asks for it: a new major one. Never a young one or the one before, also not then
        for asked, why in ((young, "not out for 72 hours"), (old, "is older")):
            got, held = self.update(crush=asked)
            self.assertEqual(got["crush"]["version"], small)
            self.assertIn(why, held["crush"])
        self.assertEqual(self.update(crush=big)[0]["crush"]["version"], big)

    def test_which_release_not(self):
        old = REAL["crush"]["version"]
        new = raised(old)
        late = self.release("crush", new)
        late["assets"][1]["updated_at"] = ago(1)
        for bad in (self.release("crush", new, prerelease=True), self.release("crush", new, draft=True), self.release("crush", new) | {"assets": late["assets"][:1]},
                    late, self.release("crush", new, tag="nightly-")):
            with self.subTest(bad["tag_name"]):
                self.releases("crush", bad, self.release("crush", old))
                self.assertEqual(self.update(crush=""), (REAL, {}))
        self.releases("crush", self.release("crush", new, digest=False), self.release("crush", old))
        self.assertIn("SHA-256", self.update(crush="")[1]["crush"])
        self.assertIn("offers no 9.9.9", self.update(crush="9.9.9")[1]["crush"])
        self.releases("crush")
        self.assertIn("no release", self.update(crush="")[1]["crush"])
        self.assertEqual(self.checked, [])

    def test_the_licence(self):
        old = REAL["crush"]["version"]
        new, apache = raised(old), b"Apache License, Version 2.0 TERMS AND CONDITIONS FOR USE"
        mit, own = b"Permission is hereby granted, free of charge, to", b"Our own terms of 2026, with two years"
        self.releases("crush", self.release("crush", new), self.release("crush", old))
        for was, now, moves, look in ((mit, mit, 1, 0), (own, own.replace(b"2026", b"2027"), 1, 0), (apache, b"Copyright (c) us\n" + apache, 1, 1),
                                      (mit, own, 0, 0), (own, mit, 0, 0), (own, own + b", and a fee", 0, 0), (apache, mit, 0, 0), (apache, apache + mit, 0, 0),
                                      (mit, b"Functional Source License, Version 1.1, MIT Future License\n" + mit, 0, 0), (apache, b"Commons Clause\n" + apache, 0, 0)):
            with self.subTest(now):
                self.licences, self.said[:] = {old: was, new: now}, []
                got, held = self.update(crush="")
                self.assertEqual((got["crush"]["version"], "crush" in held, "LOOK" in " ".join(self.said)), (new if moves else old, not moves, bool(look)))
                (self.pins / "pins.json").write_text(json.dumps(REAL, indent=1) + "\n")
                # Somebody has read it.
                self.assertEqual(self.update(crush=new)[0]["crush"]["version"], new)
                (self.pins / "pins.json").write_text(json.dumps(REAL, indent=1) + "\n")
        self.assertEqual(set(agents.LICENCES) | {"claude", *agents.CHROMIUM}, set(agents.PROGRAMS))

    def test_a_version_that_nobody_should_take(self):
        old = REAL["crush"]["version"]
        new, newer = raised(old), raised(old, by=2)
        self.releases("crush", *(self.release("crush", v) for v in (old, new, newer)))
        with mock.patch.object(agents, "not_these", lambda: {("crush", newer): "bad", ("bat", new): "x"}):
            self.assertEqual(self.update(crush="")[0]["crush"]["version"], new)
            self.assertIn("not-these.tsv names", self.update(crush=newer)[1]["crush"])
        with mock.patch.object(agents, "not_these", lambda: {("crush", "*"): "wait"}):
            self.assertEqual(self.update(crush="")[0]["crush"]["version"], new) # where it is by now
            self.assertEqual(self.update(crush=newer)[0]["crush"]["version"], newer)
        self.assertEqual(agents.not_these(), {})

    def test_junies_first_number_is_a_build(self):
        new = raised(REAL["junie"]["version"], 0)
        self.releases("junie", self.release("junie", new, tag=""), self.release("junie", REAL["junie"]["version"], tag=""))
        self.assertEqual(self.update(junie="")[0]["junie"]["version"], new)

    def test_the_makers_statement(self):
        old = REAL["goose"]["version"]
        new = raised(old)
        self.releases("goose", self.release("goose", new), self.release("goose", old))
        address = f"{API}aaif-goose/goose/attestations/sha256:" + sha(REAL["goose"]["x86_64"]["url"].replace(old, new).encode())
        file = self.pins / "signed/goose.json"
        before = file.read_bytes()
        self.assertIn("404", self.update(goose="")[1]["goose"])
        self.web[address] = self.statement(kind="https://in-toto.io/attestation/release/v0.2")
        self.assertIn("signed no statement", self.update(goose="")[1]["goose"])
        files = [(u.rpartition("/")[2], sha(u.encode())) for u in (REAL["goose"][p]["url"].replace(old, new) for p in agents.agent_pins.PROCESSORS)]
        for wrong in ([], files[:1], [(f"old-{n}", d) for n, d in files], [(n, "0" * 64) for n, _ in files]):
            self.web[address] = self.statement(*wrong)
            self.assertIn("says nothing of", self.update(goose="")[1]["goose"])
        self.web[address] = self.statement(*files)
        self.refuse = "goose"
        self.assertEqual(self.update(goose=""), (REAL, {"goose": "not its maker's"}))
        self.assertEqual(file.read_bytes(), before)
        self.refuse = None
        self.assertEqual(self.update(goose="")[0]["goose"]["version"], new)
        self.assertNotEqual(file.read_bytes(), before)

    def test_one_refused_stops_no_other(self):
        for name in ("crush", "opencode"):
            old = REAL[name]["version"]
            self.releases(name, self.release(name, raised(old)), self.release(name, old))
        self.refuse = "crush"
        new, held = self.update(crush="", opencode="", junie="")
        self.assertEqual((set(held), new["crush"], new["opencode"]["version"]), ({"crush", "junie"}, REAL["crush"], raised(REAL["opencode"]["version"])))

    def test_agent_browser(self):
        """Three packages with one version: the program for each processor type, and the skills for both."""
        old = REAL["agent-browser"]["version"]
        new, later, young = raised(old), raised(old, by=2), raised(old, by=3)
        npm = list(agents.agent_pins.npm_files(REAL["agent-browser"]))
        self.assertEqual(npm, ["@agent-browser/cli-linux-x64-gnu", "@agent-browser/cli-linux-arm64-gnu", "agent-browser"])
        for package in npm:
            self.package(package, {old: 30, new: 10, later: 9, young: 1}, **{"e" + later.replace(".", "_"): {"deprecated": "broken"}} if package == npm[1] else {})
        def integrity(package):
            return self.web[NPM + package.replace("/", "%2f")]["versions"][new]["dist"]["integrity"]
        def says(package, version=new):
            checksum = base64.b64decode(integrity(package).removeprefix("sha512-")).hex()
            self.web[f"{NPM}-/npm/v1/attestations/{package.replace('/', '%2f')}@{new}"] = self.statement((f"pkg:npm/{package.replace('@', '%40')}@{version}", checksum))
        for package in npm:
            self.npm_signs(package, new, integrity(package))
            says(package)
        # Each of the three has to be right by itself.
        for package in npm:
            with self.subTest(package):
                # The statement is signed for "main": that it is about this version, its own words have to say.
                says(package, old)
                self.assertIn("says nothing of", self.update(agent_browser="")[1]["agent-browser"])
                says(package)
                for signed in (f"{package}@{old}:{integrity(package)}", f"{package}@{new}:sha512-other"):
                    self.npm_signs(package, new, integrity(package), signed)
                    self.assertIn("npm did not sign", self.update(agent_browser="")[1]["agent-browser"])
                self.web[f"{NPM}{package.replace('/', '%2f')}/{new}"]["dist"]["signatures"][0]["keyid"] = "SHA256:other"
                self.assertIn("with a key that is in pins.py", self.update(agent_browser="")[1]["agent-browser"])
                self.npm_signs(package, new, integrity(package))
        # A version that one of them doesn't have yet is none.
        whole = self.web[NPM + "agent-browser"]
        self.web[NPM + "agent-browser"] = whole | {"versions": {v: e for v, e in whole["versions"].items() if v != new}}
        self.assertEqual(self.update(agent_browser="")[0]["agent-browser"], REAL["agent-browser"])
        self.web[NPM + "agent-browser"] = whole
        pin = self.update(agent_browser="")[0]["agent-browser"]
        self.assertEqual(pin, {"version": new} | {part: {"url": f"{NPM}{package}/-/{package.rpartition('/')[2]}-{new}.tgz", "sha512": integrity(package).removeprefix("sha512-")}
                                                  for part, package in zip(agents.agent_pins.FILES, npm, strict=True)})

    def test_claude(self):
        old = REAL["claude"]["version"]
        new = raised(old)
        # What is above npm's "latest" isn't for everybody yet.
        self.package("@anthropic-ai/claude-code", {old: 30, new: 10, raised(old, by=2): 9}, latest=new)
        def offer(version=new, days=10):
            self.web[f"{agents.CLAUDE}/{new}/manifest.json"] = {"version": version, "buildDate": ago(days), "platforms": {
                "linux-x64": {"checksum": "1" * 64, "size": 326_000_000}, "linux-arm64": {"checksum": "2" * 64}}}
            self.web[f"{agents.CLAUDE}/{new}/manifest.json.sig"] = b"signature"
        for v in (old, new):
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode="w:gz") as tar:
                info = tarfile.TarInfo("package/LICENSE.md")
                info.size = 5
                tar.addfile(info, io.BytesIO(b"terms"))
            self.web[f"{NPM}@anthropic-ai/claude-code/-/claude-code-{v}.tgz"] = data.getvalue()
        offer()
        self.assertIn("is not signed by", self.update(claude="")[1]["claude"]) # by the real gpg
        with mock.patch.object(agents, "signed_by") as signed:
            pin = self.update(claude="")[0]["claude"]
            self.assertEqual((pin["version"], pin["size"], pin["x86_64"]["sha256"], pin["aarch64"]["sha256"]), (new, "about 326 MB", "1" * 64, "2" * 64))
            self.assertEqual(signed.call_args.args[2], "31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE")
            for more, why in (({"version": old}, "is that of"), ({"days": 1}, "was built")):
                (self.pins / "pins.json").write_text(json.dumps(REAL, indent=1) + "\n")
                offer(**more)
                self.assertIn(why, self.update(claude="")[1]["claude"])

    def test_chromium(self):
        old = REAL["chromium"]["version"]
        new = raised(old)
        def playwright(version):
            data = io.BytesIO()
            text = json.dumps({"browsers": [{"name": n, "browserVersion": version} for n in agents.CHROMIUM]}).encode()
            with tarfile.open(fileobj=data, mode="w:gz") as tar:
                info = tarfile.TarInfo("package/browsers.json")
                info.size = len(text)
                tar.addfile(info, io.BytesIO(text))
            self.web[f"{NPM}playwright-core/-/playwright-core-1.70.0.tgz"] = data.getvalue()
            self.package("playwright-core", {"1.69.0": 30, "1.70.0": 5, "1.71.0": 1}, e1_70_0={"dist": {"integrity": "sha512-" + base64.b64encode(hashlib.sha512(data.getvalue()).digest()).decode()}})
        playwright(new)
        for name in agents.CHROMIUM:
            for p in agents.agent_pins.PROCESSORS:
                self.web[REAL[name][p]["url"].replace(old, new)] = f"{name} {p}".encode()
        got, held = self.update(chromium="", chromium_headless_shell="")
        self.assertEqual(held, {})
        for name in agents.CHROMIUM:
            self.assertEqual((got[name]["version"], got[name]["x86_64"]["sha256"]), (new, sha(f"{name} x86_64".encode())))
            self.assertRegex(got[name]["date"], rf"^{int(ago(5)[8:10])} [A-Z][a-z]+ {ago(5)[:4]}$")
        (self.pins / "pins.json").write_text(json.dumps(REAL, indent=1) + "\n")
        playwright(raised(old, 0, -1))
        self.assertIn("older", self.update(chromium="")[1]["chromium"])
        self.web[f"{NPM}playwright-core/-/playwright-core-1.70.0.tgz"] += b"x"
        self.assertIn("npm's checksum", self.update(chromium="")[1]["chromium"])

    def test_npms_three(self):
        have = agents.agent_pins.versions(self.pins)
        new = {n: raised(v) for n, v in have.items() if n in agents.agent_pins.NPM}
        for name, package in agents.agent_pins.NPM.items():
            self.package(package, {have[name]: 30, new[name]: 10})
        package, lock = (json.loads((self.pins / f).read_text()) for f in ("package.json", "package-lock.json"))
        broken, asked = set(), []
        def npm_lock(dependencies, before, _work):
            asked.append((dependencies, before))
            if bad := [p for p, v in dependencies.items() if p in broken and v != package["dependencies"][p]]:
                raise agents.Stays(f"npm: no {bad[0]}")
            folder = pathlib.Path(tempfile.mkdtemp(dir=self.work))
            (folder / "package.json").write_text(json.dumps(package | {"dependencies": dependencies}))
            root = {"": {"name": package["name"], "dependencies": dependencies}}
            (folder / "package-lock.json").write_text(json.dumps(lock | {"packages": lock["packages"] | root}))
            return folder
        with mock.patch.object(agents, "npm_lock", npm_lock):
            broken.add(agents.agent_pins.NPM["gemini"])
            held = self.update(codex="", gemini="", pi="")[1]
            self.assertEqual(list(held), ["gemini"])
            now = agents.agent_pins.versions(self.pins)
            self.assertEqual([now[n] for n in ("codex", "gemini", "pi")], [new["codex"], have["gemini"], new["pi"]])
            self.assertTrue(all(before < datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=71) for _, before in asked))
            self.assertEqual(agents.agent_pins.signed(self.pins), 142)
            # A package in another version, which npm signed, or didn't
            package_ = next(p for k, p in lock["packages"].items() if k == "node_modules/ws")
            package_["version"], package_["integrity"] = "99.0.0", "sha512-" + "A" * 86 + "=="
            package_["resolved"] = f"{NPM}ws/-/ws-99.0.0.tgz"
            broken.clear()
            self.npm_signs("ws", "99.0.0", package_["integrity"], "ws@98.0.0:" + package_["integrity"])
            self.assertIn("npm did not sign ws@99.0.0", self.update(gemini="")[1]["gemini"])
            self.npm_signs("ws", "99.0.0", package_["integrity"])
            self.assertEqual(self.update(gemini="")[1], {})
            self.assertEqual(json.loads((self.pins / "signed/npm.json").read_text())["ws@99.0.0"][0], "SHA256:test")
            new["gemini"] = raised(new["gemini"])
            self.package(agents.agent_pins.NPM["gemini"], {have["gemini"]: 30, new["gemini"]: 10})
            # A lock file that takes a package from elsewhere
            broken.clear()
            lock["packages"]["node_modules/@openai/codex"]["resolved"] = "https://example.org/codex.tgz"
            self.assertIn("package-lock.json", self.update(gemini="")[1]["gemini"])

    def test_what_a_person_should_look_at(self):
        lock = json.loads((self.pins / "package-lock.json").read_text())
        lock["packages"] |= {"node_modules/fresh": {"version": "1.0.0"}, "node_modules/a/node_modules/fresh": {"version": "2.0.0"}}
        name = next(k for k, p in lock["packages"].items() if k and not p.get("hasInstallScript") and "name" not in p)
        lock["packages"][name]["hasInstallScript"] = True
        (self.tmp / "new.json").write_text(json.dumps(lock))
        self.assertEqual(agents.scripts_and_new(self.pins / "package-lock.json", self.tmp / "new.json"), (["fresh"], [name.rpartition("node_modules/")[2]]))

    def test_the_builds_own_lines(self):
        """The signature step itself, with a stand-in for cosign: it gets the file, the statement and who has to have signed."""
        self.assertEqual(set(agents.built_by()), {"goose", "agent-browser", "agent-desktop"})
        cosign, pin = self.work / "cosign", {"version": "9.8.7"}
        def archive(name, text):
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode="w:bz2") as tar:
                info = tarfile.TarInfo(name)
                info.size = len(text)
                tar.addfile(info, io.BytesIO(text.encode()))
            return data.getvalue()
        def offer(name):
            for p in agents.agent_pins.PROCESSORS:
                url = REAL["goose"][p]["url"].replace(REAL["goose"]["version"], "9.8.7")
                self.web[url] = archive(name, p)
                pin[p] = {"url": url, "sha256": sha(self.web[url])}
        offer("./goose-cli")
        with self.assertRaisesRegex(agents.Stays, "has no ./goose in its archive"):
            self.real_signed("goose", pin, self.pins, self.work)
        offer("./goose")
        for code in (0, 1):
            cosign.write_text(f'#!/bin/bash\nprintf "%s\\n" "$*" >> "$HOME/seen"; tar -xjOf "${{@: -1}}" >> "$HOME/seen"; exit {code}\n')
            cosign.chmod(0o755)
            if code:
                with self.assertRaisesRegex(agents.Stays, "goose is not the file that aaif-goose/goose built at refs/tags/v9.8.7"):
                    self.real_signed("goose", pin, self.pins, self.work)
            else:
                self.real_signed("goose", pin, self.pins, self.work)
                seen = (self.work / "seen").read_text()
                self.assertEqual(seen.count(f"--bundle {self.pins}/signed/goose.json"), 2)
                self.assertEqual(seen.count("/aaif-goose/goose/.github/workflows/release.yml@refs/tags/v9.8.7"), 2)
                self.assertTrue("x86_64" in seen and "aarch64" in seen)
        cosign.write_text("#!/bin/bash\n")
        self.web[pin["aarch64"]["url"]] = b"another"
        with self.assertRaisesRegex(agents.Stays, "its checksum"):
            self.real_signed("goose", pin, self.pins, self.work)

    def test_what_install_takes_out(self):
        """HOLDS names just what install.sh unpacks or runs."""
        script = (agents.STAGE / "install.sh").read_text()
        for text in ('--no-same-owner ./goose\n', "--no-same-owner agent-desktop agent-desktop-linux-clipboard-owner\n", '--no-same-owner package/bin/agent-browser\n'):
            self.assertIn(text, script)
        taken = re.search(r'(?s)tar -xzf "\$tmp/skills" .*?\n    (package/.*?)\n', script)[1].split()
        for file in agents.SKILLS:
            self.assertTrue(any(file == t or file.startswith(t + "/") for t in taken), file)
        self.assertTrue(all(any(file == t or file.startswith(t + "/") for file in agents.SKILLS) for t in taken))
        self.assertEqual(set(agents.HOLDS), set(agents.built_by()))

    def test_a_wrong_word(self):
        for words in (["gose"], ["goose=latest"], ["goose="], ["firefox"], ["--help"]):
            with self.subTest(words), mock.patch.object(sys, "argv", ["x", *words]), self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
                agents.main()
            self.assertIn("Usage", str(e.exception))


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""test-agent-pins.py: the versions of the coding agents stand in shared/large/pins/agents and nowhere else."""
import base64
import importlib.util
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
LARGE = ROOT / "shared/large"
STAGE, PINS = LARGE / "stages/agents", LARGE / "pins/agents"


sys.dont_write_bytecode = True  # a folder __pycache__ beside pins.py would go into the image's stage


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pins = load("agent_pins", STAGE / "pins.py")
REAL = json.loads((PINS / "pins.json").read_text())


class AgentPins(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = pathlib.Path(folder.name)
        shutil.copy(PINS / "package.json", self.tmp)

    def put(self, name, **changes):
        """pins.json with this program changed; None takes a part away."""
        pin = {k: v for k, v in (REAL[name] | changes).items() if v is not None}
        (self.tmp / "pins.json").write_text(json.dumps(REAL | {name: pin}))

    def said(self, folder, name, *names):
        """What the shell gets from a filled file."""
        done = subprocess.run(["bash", "-euc", '. "$1"; shift; for v; do printf "%s\\n" "${!v:-}"; done', "-", folder / f"{name}.env", *names],
                              check=True, capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
        return dict(zip(names, done.stdout.splitlines(), strict=True))

    def test_the_first_call_files(self):
        """Filled as install.sh does it, for both processor types; the shell reads in them what the pins say."""
        seen = {}
        for processor in pins.PROCESSORS:
            to = self.tmp / processor
            to.mkdir()
            subprocess.run([STAGE / "pins.py", "fill", PINS, processor, STAGE / "first-call", to], check=True)
            self.assertEqual({p.stem for p in to.iterdir()}, set(REAL) - {"goose", "agent-browser", "agent-desktop"})
            for path in to.iterdir():
                name, pin = path.stem, REAL[path.stem]
                with self.subTest(name, processor=processor):
                    got = self.said(to, name, "VERSION", "URL", "SHA256", "SIZE", "PROGRAM", "PLATFORM", "FILE_BEFORE", "SIGNED", "UPDATES")
                    own = pin.get(processor, {"url": "", "sha256": ""})
                    self.assertEqual([got[k] for k in ("VERSION", "URL", "SHA256", "SIZE")], [pin["version"], own["url"], own["sha256"], pin["size"]])
                    self.assertIn(pin.get("date", ""), got["UPDATES"])
                    self.assertTrue(not got["SIGNED"] or f"/{pin['version']}/" in got["SIGNED"])
                    self.assertEqual(set(re.findall("@[A-Z0-9]+@", path.read_text())), {"@DIR@"} if name == "junie" else set())
                    seen[name, processor] = got
        for (name, processor), got in seen.items():
            if processor == "aarch64":
                with self.subTest(name):
                    text = " ".join(got[k] for k in ("URL", "PROGRAM", "PLATFORM", "FILE_BEFORE"))
                    self.assertNotRegex(text, "x86_64|amd64|x64|linux64")
                    self.assertRegex(text, "arm64|aarch64")
                    self.assertEqual(got["SHA256"] != seen[name, "x86_64"]["SHA256"], "x86_64" in REAL[name])

    def test_what_does_not_fit_stops(self):
        x86 = REAL["crush"]["x86_64"]
        for changes in ({"version": '1.2.1"; id; "'}, {"version": "1"}, {"version": None}, {"version": "9.9.9"}, {"size": "$(id) MB"}, {"date": "`id`"},
                        {"x86_64": x86 | {"url": x86["url"].replace("https", "http")}}, {"x86_64": x86 | {"url": x86["url"] + ";id"}},
                        {"x86_64": x86 | {"url": x86["url"] + "\nid"}}, {"x86_64": x86 | {"url": x86["url"].replace("1.2.1", "11.2.1")}}, {"x86_64": x86 | {"sha256": "0" * 63}},
                        {"x86_64": {"url": x86["url"]}}, {"x86_64": x86 | {"sha512": "A" * 86 + "=="}}, {"x86_64": None}, {"program": "x"}, {"x86_64": x86 | {"program": "x"}}):
            with self.subTest(changes):
                self.put("crush", **changes)
                with self.assertRaises(SystemExit):
                    pins.filled(self.tmp, "x86_64", STAGE / "first-call")
        self.put("crush")
        self.assertEqual(pins.filled(self.tmp, "x86_64", STAGE / "first-call"), pins.filled(PINS, "x86_64", STAGE / "first-call"))
        # A file of first-call that asks for what the pins don't have, or for a program that isn't there
        for name, text in (("crush.env", "X=@DATE@\n"), ("other.env", "")):
            (self.tmp / name).write_text(text)
            with self.assertRaises(SystemExit):
                pins.filled(self.tmp, "x86_64", self.tmp)
            (self.tmp / name).unlink()

    def test_the_address_is_the_makers(self):
        """pins.json can't choose where a file comes from, for any program."""
        self.assertEqual(set(pins.ADDRESSES), set(REAL))
        for name, pin in REAL.items():
            if name == "firefox":
                self.put(name, x86_64=REAL["crush"]["x86_64"], aarch64=REAL["crush"]["aarch64"])
                with self.assertRaises(SystemExit):
                    pins.read(self.tmp)
                continue
            for processor in pins.PROCESSORS:
                url = pin[processor]["url"]
                _, _, host, *path = url.split("/")
                rest = "/".join(path)
                other = pin[pins.PROCESSORS[processor == "x86_64"]]["url"]
                for bad in (f"https://example.org/{rest}", f"https://{host}.example.org/{rest}", f"https://{host}@example.org/{rest}", f"https://x@{host}/{rest}", f"https://{host}:444/{rest}",
                            f"https://{host}/other/{'/'.join(path[1:])}", f"https://{host}/{path[0]}/../other/{'/'.join(path[1:])}", f"https://{host}//{rest}", f"https://{host}/other/../{rest}",
                            f"https://{host}/{'/'.join(path[:-1])}/../{path[-1]}", f"http://{host}/{rest}", f"https://{host.upper()}/{rest}", url + "/", url + "?x", url + "\n", "", *([other] if other != url else [])):
                    with self.subTest(name, url=bad):
                        self.put(name, **{processor: pin[processor] | {"url": bad}})
                        with self.assertRaises(SystemExit):
                            pins.read(self.tmp)
        self.put("crush")
        pins.read(self.tmp)
        (self.tmp / "pins.json").write_text(json.dumps(REAL | {"fresh": REAL["crush"]}))
        with self.assertRaises(SystemExit):
            pins.read(self.tmp)

    def test_the_agents_in_the_image(self):
        said = subprocess.run([STAGE / "pins.py", "versions", PINS], check=True, capture_output=True, text=True).stdout
        found = dict(line.split(" ") for line in said.splitlines())
        for script in (STAGE / "check.sh", ROOT / "tests/large-vm/agents.sh"):
            self.assertEqual(re.search(r"(?m)^for name in (codex .*); do$", script.read_text())[1].split(), ["codex", "gemini", "goose", "pi", "agent-browser", "agent-desktop", "claude"])
        self.assertEqual(set(found), {"codex", "gemini", "goose", "pi", "agent-browser", "agent-desktop", "claude"})
        # What npm installs is what package.json names.
        locked = json.loads((PINS / "package-lock.json").read_text())["packages"]
        self.assertEqual({n: found[n] for n in pins.NPM}, {n: locked[f"node_modules/{p}"]["version"] for n, p in pins.NPM.items()})
        (self.tmp / "pins.json").write_text(json.dumps(REAL))
        package = json.loads((PINS / "package.json").read_text())
        for dependencies in (package["dependencies"] | {"@openai/codex": "^0.180.0"}, package["dependencies"] | {"more": "1.0.0"}, {}):
            (self.tmp / "package.json").write_text(json.dumps(package | {"dependencies": dependencies}))
            with self.assertRaises(SystemExit):
                pins.versions(self.tmp)

    def test_the_lock_file(self):
        """Each package is npm's own of that name."""
        pins.lock(PINS)
        whole = json.loads((PINS / "package-lock.json").read_text())
        name = "node_modules/@openai/codex"
        good = whole["packages"][name]
        for change in ({"resolved": good["resolved"].replace("codex/-/codex", "kodex/-/kodex")}, {"resolved": good["resolved"].replace("registry.npmjs.org", "example.org")},
                       {"version": "0.1.0"}, {"integrity": "sha1-" + "A" * 27 + "="}, {"integrity": ""}, {"resolved": "git+https://github.com/openai/codex.git"}):
            with self.subTest(change):
                (self.tmp / "package-lock.json").write_text(json.dumps(whole | {"packages": whole["packages"] | {name: good | change}}))
                with self.assertRaises(SystemExit):
                    pins.lock(self.tmp)

    def test_the_makers_statements(self):
        """Each is about the pinned files. That it is signed, and by whom, the build asks cosign."""
        for name in ("goose", "agent-desktop", "agent-browser"):
            bundle = json.loads((PINS / f"signed/{name}.json").read_text())
            statement = json.loads(base64.b64decode(bundle["dsseEnvelope"]["payload"]))
            sums = {d for s in statement["subject"] for d in s["digest"].values()}
            for processor in pins.PROCESSORS:
                pin = REAL[name][processor]
                self.assertIn(pin.get("sha256") or base64.b64decode(pin["sha512"]).hex(), sums, name)

    def test_who_has_to_have_signed(self):
        """install.sh's own lines with a stand-in for cosign: an unpacked file was accepted before, and a refusal ends it."""
        script = (STAGE / "install.sh").read_text()
        calls = re.findall(r"(?m)^built_by .*$", script)
        self.assertEqual(len(calls), 3)
        for call in calls:
            file = re.search(r'"(\$tmp/\w+)"', call)[1]
            self.assertLess(script.index(call), re.search(rf'(?m)^.*tar -x\w+ "{re.escape(file)}"', script).start())
        self.assertLess(script.index("npm audit signatures"), script.index('ln -sfn "$(one'))
        self.assertLess(script.index("crush_signed "), script.index('ln -s "$F/first-call" "/usr/local/bin/$n"'))
        (self.tmp / "cosign").write_text('#!/bin/bash\nprintf "%s\\n" "$@" >> "$SEEN"; [[ "$*" != *"$REFUSED"* ]]\n')
        (self.tmp / "cosign").chmod(0o755)
        def run(refused):
            seen = self.tmp / "seen"
            seen.write_text("")
            code = f'set -euo pipefail; . "{STAGE}/signatures.sh"; version=1.2.3; ' + "; ".join(calls) + "; echo all"
            done = subprocess.run(["bash", "-c", code], capture_output=True, text=True, check=False,
                                  env={"PATH": "/usr/bin:/bin", "tmp": str(self.tmp), "PINS": "/pins", "CPU": "x86_64", "SEEN": str(seen), "REFUSED": refused})
            return done.returncode, done.stdout.endswith("all\n"), seen.read_text()
        code, through, seen = run("nobody")
        self.assertEqual((code, through), (0, True))
        self.assertEqual(re.findall(r"(?m)^https://github\.com/.*$", seen), ["https://github.com/aaif-goose/goose/.github/workflows/release.yml@refs/tags/v1.2.3"] + [
            f"https://github.com/vercel-labs/{n}/.github/workflows/release.yml@refs/heads/main" for n in ("agent-desktop", "agent-browser")])
        for name in ("goose", "desktop", "browser"):
            code, through, _ = run(f"{self.tmp}/{name}")
            self.assertEqual((code, through), (1, False))

    def test_no_version_stands_anywhere_else(self):
        """Otherwise a night that moves the pins leaves it behind. Two scripts say in a comment which version somebody looked at."""
        every = {p["version"] for p in REAL.values()} | set(pins.versions(PINS).values())
        files = [p for p in STAGE.rglob("*") if p.is_file() and p.name not in ("browser-run", "desktop-step-in") and "licences" not in p.parts]
        for path in (*files, LARGE / "AGENTS-AND-BROWSERS.md", LARGE / "agent-libraries.py", *(ROOT / "tests/large-vm").iterdir()):
            text = path.read_text()
            with self.subTest(path.name):
                self.assertEqual([v for v in every if re.search(rf"(?<![\d.]){re.escape(v)}(?![\d.]*\d)", text)], [])


if __name__ == "__main__":
    unittest.main()

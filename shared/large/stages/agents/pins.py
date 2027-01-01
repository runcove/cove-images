#!/usr/bin/env python3
"""pins.py: the versions of the coding agents and of the first-call programs, from the one folder that names them.

Usage: pins.py versions <pins>                      "<name> <version>" of each agent in the image
       pins.py file <pins> <name> <processor>       "<version> <address> <checksum>" of its file
       pins.py lock <pins>                          is each package of npm's lock file from npm, under its own name?
       pins.py fill <pins> <processor> <from> <to>  the first-call programs' files, with what the pins say put in

<pins> is ../../pins/agents: pins.json, and package.json for the three that come from npm. <processor> is x86_64 or
aarch64. Root reads the filled files as shell, so a value that is not of its expected form stops the build.
"""
import json
import pathlib
import re
import sys

VERSION = r"\d+(\.\d+)+"
FORMS = {
    "version": VERSION,
    "url": r"https://[A-Za-z0-9.-]+/[A-Za-z0-9._/@+-]+",
    "sha256": r"[0-9a-f]{64}",
    "sha512": r"[A-Za-z0-9+/]{86}==",
    "size": r"(about )?\d+ MB",
    "date": r"\d{1,2} [A-Z][a-z]+ 20\d\d",
}
NPM = {"codex": "@openai/codex", "gemini": "@google/gemini-cli", "pi": "@earendil-works/pi-coding-agent"}
HERE = ("goose", "agent-browser", "agent-desktop", "claude")  # in the image, besides npm's
PROCESSORS = ("x86_64", "aarch64")


def read(folder):
    """{program: {version, size, date, x86_64: {url, sha256}, aarch64: {...}}}, every value of its form."""
    pins = json.loads((pathlib.Path(folder) / "pins.json").read_text())
    for name, pin in pins.items():
        if "version" not in pin:
            sys.exit(f"pins.json: {name} has no version")
        parts = [(pin, {"version", "size", "date", *PROCESSORS})] + [(pin[p], {"url", "sha256", "sha512"}) for p in PROCESSORS if p in pin]
        for part, known in parts:
            for key, value in part.items():
                if key not in known or key not in PROCESSORS and not (isinstance(value, str) and re.fullmatch(FORMS[key], value)):
                    sys.exit(f"pins.json: {name}: {key} can't be {value!r}")
        if {p in pin for p in PROCESSORS} == {True, False}:
            sys.exit(f"pins.json: {name} has a file for one processor type only")
        for p in PROCESSORS:
            # A version and its address may not say different things.
            if p in pin and ("url" not in pin[p] or len(pin[p]) != 2 or not re.search(rf"(?<![\d.]){re.escape(pin['version'])}(?!\.?\d)", pin[p]["url"])):
                sys.exit(f"pins.json: {name} {pin['version']}: for {p} it needs one checksum and an address with that version")
    return pins


def versions(folder):
    pins, npm = read(folder), json.loads((pathlib.Path(folder) / "package.json").read_text())["dependencies"]
    if set(npm) != set(NPM.values()):
        sys.exit("package.json has other programs than pins.py")
    found = {n: npm[p] for n, p in NPM.items()} | {n: pins[n]["version"] for n in HERE}
    for name, version in found.items():
        if not re.fullmatch(VERSION, version):
            sys.exit(f"{name}: {version!r} is not one version")
    return found


def lock(folder):
    """npm's signature is on a name, a version and a checksum. So the file that the lock names has to be that package's own."""
    for path, package in json.loads((pathlib.Path(folder) / "package-lock.json").read_text())["packages"].items():
        name = package.get("name") or path.rpartition("node_modules/")[2]
        if path and not package.get("inBundle"):
            url = f"https://registry.npmjs.org/{name}/-/{name.rpartition('/')[2]}-{package.get('version')}.tgz"
            if package.get("resolved") != url or not re.fullmatch(f"sha512-{FORMS['sha512']}", package.get("integrity", "")):
                sys.exit(f"package-lock.json: {path} is not {url} with a SHA-512")


def file(folder, name, processor):
    pin = read(folder)[name]
    part = pin[processor]
    return pin["version"], part["url"], part.get("sha256") or part["sha512"]


def filled(folder, processor, texts):
    """{name: text} of the first-call files. For arm64, <from>/arm64/<name>.env ends the file: what differs there and is no pin."""
    pins, out = read(folder), {}
    for path in sorted(pathlib.Path(texts).glob("*.env")):
        pin = pins.get(path.stem) or sys.exit(f"pins.json has no {path.stem}")
        own = path.parent / "arm64" / path.name
        text = path.read_text() + (own.read_text() if processor == "aarch64" and own.exists() else "")
        values = {k.upper(): v for k, v in (pin | pin.get(processor, {})).items() if isinstance(v, str)}
        # @DIR@ is first-call's own: the folder that the program is in, known only when it runs.
        text = re.sub(r"@([A-Z0-9]+)@", lambda m: values.get(m[1], m[0]), text)
        if left := set(re.findall(r"@[A-Z0-9]+@", text)) - {"@DIR@"}:
            sys.exit(f"{path.name}: pins.json says nothing for {', '.join(sorted(left))}")
        out[path.name] = text
    return out


def main():
    match sys.argv[1:]:
        case ["versions", folder]:
            print("".join(f"{n} {v}\n" for n, v in versions(folder).items()), end="")
        case ["lock", folder]:
            lock(folder)
        case ["file", folder, name, ("x86_64" | "aarch64") as processor]:
            print(*file(folder, name, processor))
        case ["fill", folder, ("x86_64" | "aarch64") as processor, texts, to]:
            for name, text in filled(folder, processor, texts).items():
                (pathlib.Path(to) / name).write_text(text)
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()

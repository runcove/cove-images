#!/usr/bin/env python3
"""parts.py <node_modules> <folder>: each package with its version, licence and the files with its text.

<folder> has the agents' own licences and libraries.txt.xz. A package without a text anywhere stops the build."""
import json, lzma, pathlib, re, sys

TEXT = re.compile(r"(licen[cs]e|notice|copying|authors)", re.I)
DOC = pathlib.Path(sys.argv[2])
OWN = {"@earendil-works/pi-": "pi", "@openai/codex": "codex", "opencode-": "opencode"}
listed = {tuple(line.split("\t")[1:3]) for line in lzma.open(DOC / "libraries.txt.xz", "rt", errors="replace") if line.startswith("packages without a text\t")}


def row(name, version, licence, texts):
    if not texts:
        own = next((d for n, d in OWN.items() if name.startswith(n)), None)
        if own:
            texts = sorted((DOC / own).iterdir())
        elif (name, version) in listed:
            texts = [DOC / "libraries.txt.xz"]
        else:
            sys.exit(f"{name} {version} has no licence text: see agent-libraries.py")
    print(name, version, licence, " ".join(map(str, texts)), sep="\t")


print("package\tversion\tlicence\ttexts")
for f in sorted(pathlib.Path(sys.argv[1]).glob("**/package.json")):
    p = json.loads(f.read_text())
    if f.parent.parent.name != "node_modules" and not f.parent.parent.name.startswith("@") or "version" not in p:
        continue
    row(p["name"], p["version"], p.get("license", "?"), [t for t in sorted(f.parent.iterdir()) if t.is_file() and TEXT.match(t.name)])

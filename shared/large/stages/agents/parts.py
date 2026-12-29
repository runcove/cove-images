#!/usr/bin/env python3
"""parts.py <node_modules> <site-packages>: each package with its version, licence and the files with its text."""
import email, json, pathlib, re, sys

TEXT = re.compile(r"(licen[cs]e|notice|copying|authors)", re.I)
print("package\tversion\tlicence\ttexts")
for f in sorted(pathlib.Path(sys.argv[1]).glob("**/package.json")):
    p = json.loads(f.read_text())
    if f.parent.parent.name != "node_modules" and not f.parent.parent.name.startswith("@") or "version" not in p:
        continue
    texts = [str(t) for t in sorted(f.parent.iterdir()) if t.is_file() and TEXT.match(t.name)]
    print(p["name"], p["version"], p.get("license", "?"), " ".join(texts) or "none in the package", sep="\t")
for d in sorted(pathlib.Path(sys.argv[2]).glob("*.dist-info")):
    m = email.message_from_string((d / "METADATA").read_text())
    names = [c.split(" :: ")[-1] for c in m.get_all("Classifier", []) if c.startswith("License")]
    licence = m.get("License-Expression") or ", ".join(names) or (m.get("License") or "?").split("\n")[0]
    texts = [str(t) for t in sorted(d.rglob("*")) if t.is_file() and TEXT.match(t.name)]
    print(m["Name"], m["Version"], licence, " ".join(texts) or "none in the package", sep="\t")

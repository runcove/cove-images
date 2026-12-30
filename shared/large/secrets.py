#!/usr/bin/env python3
"""secrets.py <tree> <secret file>...: exit 1 if a file, link or attribute in the tree holds one
of the secrets, as it is or in base64, or anything lies under run/layer-secrets. Prints where,
never the value. It finds copies, not a value a program has compressed or encrypted.
"""
import base64
import mmap
import os
import stat
import sys

tree = os.fsencode(os.path.realpath(sys.argv[1]))
needles = []
for path in sys.argv[2:]:
    with open(path, "rb") as f:
        value = f.read().strip()
    if len(value) < 8:
        sys.exit("secrets: a secret of under 8 characters can't be searched for")
    # A PEM file or a list: each long line counts, so part of it is found too.
    for v in {value, *(x.strip() for x in value.splitlines() if len(x.strip()) >= 16)}:
        needles.append(v)
        for skip in range(3):  # base64 of the value at each of the three alignments
            coded = base64.b64encode(b"\0" * skip + v)
            needles.append(coded[4 if skip else 0:].rstrip(b"=")[:-1])
found = []
for base, dirs, files in os.walk(tree):
    for name in dirs + files:
        path = os.path.join(base, name)
        rel = path[len(tree):]
        st = os.lstat(path)
        data = [name]
        if stat.S_ISLNK(st.st_mode):
            data.append(os.readlink(path))
        data += [os.getxattr(path, a, follow_symlinks=False) for a in os.listxattr(path, follow_symlinks=False)]
        hit = any(n in d for n in needles for d in data)
        if not hit and stat.S_ISREG(st.st_mode) and st.st_size:
            with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
                hit = any(m.find(n) >= 0 for n in needles)
        if hit or rel.startswith(b"/run/layer-secrets/"):
            found.append(rel)
for rel in found:
    print("secrets: found in", rel.decode("utf-8", "replace"), file=sys.stderr)
sys.exit(1 if found else 0)

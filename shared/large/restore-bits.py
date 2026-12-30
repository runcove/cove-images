#!/usr/bin/env python3
"""restore-bits.py <ext4-image> <tree>: give a tree that `debugfs rdump` wrote the set-id and
sticky bits and the file capabilities the image has. rdump sets the mode before the owner, and
changing the owner clears those bits. Exits 1 if a mode still differs from the image's.
"""
import os
import re
import stat
import subprocess
import sys

image, tree = sys.argv[1], os.path.realpath(sys.argv[2])


def debugfs(commands):
    commands = list(commands)
    # One command a line, and debugfs can write files: a name must not start a line of its own.
    if any(re.search(r"[\x00-\x1f\x7f]", c) for c in commands):
        sys.exit("restore-bits: a control character in a path")
    r = subprocess.run(["debugfs", "-f", "-", image],
                       input="".join(c + "\n" for c in commands).encode("utf-8", "surrogateescape"),
                       capture_output=True, check=True)
    return r.stdout.decode("utf-8", "surrogateescape")


def inside(path):
    return path[len(tree):] or "/"


dirs = [d for d, _, _ in os.walk(tree) if '"' not in d]
modes, current = {}, None
for line in debugfs(f'ls -p "{inside(d)}"' for d in dirs).splitlines():
    asked = re.match(r'debugfs: ls -p "(.*)"$', line)
    if asked:
        current = asked[1].rstrip("/")
        continue
    f = line.split("/")  # /inode/mode/uid/gid/name/size/
    if len(f) == 8 and f[1] not in ("", "0") and f[5] not in ("", ".", ".."):
        modes[f"{current}/{f[5]}"] = int(f[2], 8)
if not modes:
    sys.exit("restore-bits: debugfs listed nothing")

programs = []
for path, mode in modes.items():
    if stat.S_ISLNK(mode) or not os.path.lexists(tree + path):
        continue
    if mode & 0o7000:
        os.chmod(tree + path, stat.S_IMODE(mode))
    if stat.S_ISREG(mode) and mode & 0o111 and '"' not in path:
        programs.append(path)
current, caps = None, []
for line in debugfs(f'ea_list "{path}"' for path in programs).splitlines():
    asked = re.match(r'debugfs: ea_list "(.*)"$', line)
    current = asked[1] if asked else current
    value = re.match(r"\s*security\.capability \(\d+\) = ((?:[0-9a-f]{2} ?)+)\s*$", line)
    if value:
        os.setxattr(tree + current, "security.capability", bytes.fromhex(value[1]))
        caps.append(current)

wrong = [p for p, m in modes.items() if not stat.S_ISLNK(m) and os.path.lexists(tree + p)
         and stat.S_IMODE(os.lstat(tree + p).st_mode) != stat.S_IMODE(m)]
special = sum(1 for m in modes.values() if not stat.S_ISLNK(m) and m & 0o7000)
print(f"restore-bits: {len(modes)} entries, {special} with set-id or sticky bits, {len(caps)} with capabilities")
if wrong:
    sys.exit(f"restore-bits: {len(wrong)} modes differ, first: {wrong[:5]}")

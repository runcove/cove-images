#!/usr/bin/env python3
"""test-large-inputs.py <playbook.yml>...: exit 1 if a playbook with "# layer-inputs:" lines reads a
file they don't name. It follows the paths written in the inputs themselves: included task
files, script and src paths, roles. A path made from a variable can't be followed.
"""
import os
import re
import sys

bad = 0
for play in sys.argv[1:]:
    top = os.path.dirname(os.path.abspath(play))
    with open(play, encoding="utf-8") as f:
        text = f.read()
    inputs = [i for line in re.findall(r"^# layer-inputs: *(.*)$", text, re.M) for i in line.split()]
    if not inputs:
        continue
    files = [play]
    for i in inputs:
        path = os.path.join(top, i)
        if not os.path.exists(path):
            print(f"{play}: input {i} doesn't exist")
            bad = 1
        files += [os.path.join(d, n) for d, _, names in os.walk(path) for n in names] or [path]
    for name in files:
        if not name.endswith((".yml", ".yaml")) or not os.path.exists(name):
            continue
        with open(name, encoding="utf-8") as f:
            # group_vars only names paths; the tasks that use one are read for themselves
            body = "" if "/group_vars/" in name else "\n".join(x for x in f.read().splitlines() if not x.lstrip().startswith("#"))
        found = re.findall(r"playbook_dir *}}/([\w./-]+)", body)
        for ref in re.findall(r"(?:include_tasks|import_tasks|tasks_from): *(?:{file: *)?([\w./-]+\.yml)", body):
            found.append(os.path.relpath(os.path.join(os.path.dirname(name), ref), top))
        found += [f"roles/{r}" for r in re.findall(r"(?:include_role|import_role):\s*(?:{ *)?name: *([\w-]+)", body)]
        for ref in found:
            ref = os.path.normpath(ref)
            if os.path.exists(os.path.join(top, ref)) and not any(ref == i or ref.startswith(i.rstrip("/") + "/") for i in inputs):
                print(f"{play}: {os.path.relpath(name, top)} reads {ref}, which no layer-inputs line names")
                bad = 1
sys.exit(bad)

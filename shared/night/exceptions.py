#!/usr/bin/env python3
"""exceptions.py: the vulnerability exceptions that still count today.

Usage: exceptions.py <list> <file>    write the list without those whose day has come; the scan then stops at what they covered
       exceptions.py --soon <list>... name those that end within 14 days
       exceptions.py --unused <image> <grype's report as JSON> <list>...    name those that fitted nothing in this image

A comment in the list says "look again by <date>", and that counts for the exceptions below it, until the next such comment.
On that day they end. An exception above the first date has none, which only the kernel's may.
"# only in <image>..." behind an exception's first line (with * for any text) names the images it is for; the others don't miss it.
One that fits nothing where it should is a warning and not an error: the thing is gone, or the scanner's data have changed.
"""
import datetime
import fnmatch
import json
import os
import pathlib
import re
import sys

DAYS = 14


def rules(text):
    """[(its lines' numbers, its name, its day or None)]"""
    out, day, comment = [], None, ""
    lines = text.split("\n")
    for n, line in enumerate(lines):
        if line.lstrip().startswith("#") and not line.startswith("    "):
            comment += " " + line.strip().lstrip("# ")
            if m := re.search(r"look again by (\d{4}-\d\d-\d\d)", comment):
                day, comment = datetime.date.fromisoformat(m[1]), ""
            continue
        if line.startswith("  - "):
            comment = ""
            out.append(([n], line.partition(":")[2].split("#")[0].strip(), day))
        elif line.startswith("    ") and out:
            out[-1][0].append(n)
    for numbers, name, day in out:
        if not day and "linux-kernel" not in "\n".join(lines[n] for n in numbers):
            sys.exit(f"exceptions: ERROR: {name} has no day to look again")
    return out


def still(text, today):
    """The list as it counts today, and the names of what has ended."""
    ended = [(numbers, name) for numbers, name, day in rules(text) if day and day <= today]
    gone = {n for numbers, _ in ended for n in numbers}
    left = "\n".join(line for n, line in enumerate(text.split("\n")) if n not in gone)
    if len(rules(text)) == len(ended):
        left = re.sub(r"(?m)^ignore:$", "ignore: []", left)
    return left, [name for _, name in ended]


def soon(text, today):
    """{day: names} of what ends within DAYS, or has ended."""
    out = {}
    for _, name, day in rules(text):
        if day and day <= today + datetime.timedelta(days=DAYS):
            out.setdefault(day, []).append(name)
    return out


FIELDS = ("vulnerability", "name", "version", "location", "type")


def unused(text, report, image, today):
    """The names of those that count today, are for this image, and that grype's report used for nothing."""
    # Where nothing was left out, grype writes no list of it.
    if (report.get("descriptor") or {}).get("name") != "grype" or not isinstance(report.get("matches"), list):
        sys.exit("exceptions: ERROR: this is no report of grype")
    used = {tuple({**rule, **(rule.get("package") or {})}.get(field) or "" for field in FIELDS)
            for match in report.get("ignoredMatches") or () for rule in match["appliedIgnoreRules"]}
    lines, out = text.split("\n"), []
    for numbers, name, day in rules(text):
        only = re.search(r"# only in (.+)", lines[numbers[0]])
        if (day and day <= today) or (only and not any(fnmatch.fnmatchcase(image, one) for one in only[1].split())):
            continue
        said = dict(re.findall(r"^[ -]+([a-z-]+): +\"?([^\"#\s]+)", "\n".join(lines[n] for n in numbers), re.M))
        if tuple(said.get(field, "") for field in FIELDS) not in used:
            out.append(" ".join(filter(None, (name, said.get("name"), said.get("version"), said.get("location"), said.get("type")))))
    return out


def main():
    today = datetime.datetime.now(datetime.timezone.utc).date()
    if sys.argv[1:2] == ["--soon"] and sys.argv[2:]:
        for path in sys.argv[2:]:
            for day, names in sorted(soon(pathlib.Path(path).read_text(), today).items()):
                mark = "::warning title=exceptions::" if os.environ.get("GITHUB_ACTIONS") else ""
                print(f"{mark}{path}: {len(names)} exceptions end on {day}, and then the images that need them turn red: {', '.join(sorted(set(names)))[:300]}")
    elif sys.argv[1:2] == ["--unused"] and len(sys.argv) > 4:
        report = json.loads(pathlib.Path(sys.argv[3]).read_text())
        for path in sys.argv[4:]:
            for name in unused(pathlib.Path(path).read_text(), report, sys.argv[2], today):
                mark = "::warning title=exceptions::" if os.environ.get("GITHUB_ACTIONS") else ""
                print(f"{mark}{sys.argv[2]}: an exception in {path} fits nothing any more: {name}")
    elif len(sys.argv) == 3 and not sys.argv[1].startswith("--"):
        text, ended = still(pathlib.Path(sys.argv[1]).read_text(), today)
        pathlib.Path(sys.argv[2]).write_text(text)
        print(f"exceptions: {len(ended)} of {sys.argv[1]} have ended {' '.join(ended)}", file=sys.stderr)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()

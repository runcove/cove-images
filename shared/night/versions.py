#!/usr/bin/env python3
"""versions.py: the versions of one night, for the small images or for the loaded ones.

Usage: versions.py slim|large --work <folder> --out <file> [--yesterday <file>] [--label <date label>]
                              [--builder <container image>] [--grype <program>] [--bases <file>]

It changes this checkout and then packs what changed (bundle.py). It never commits.
- Distribution packages: the archive's state of now. For Fedora and Rocky, whose lists shared/rpm/lock.sh and
  shared/large/lock-rpm.sh write, only with --builder (docker runs them in it).
- Everything else: what update-pins.py finds, so only releases that are at least three days old.
- A tool goes back to the version it had, alone, when its new one is refused: it is older, the same version has another
  checksum, its licence is of another kind, a library in it has no licence text, or (with --grype) it has a serious weakness
  with a repair that the version before doesn't have. night.json names each with the reason, and so does the log.
"The version it had" is that of --yesterday, the file of the last published image; but main's, when main's pins have changed since.
--bases: lines "<image> <digest>", the published images that the loaded ones are to be built on.
Exit 0: the file is written, whatever stayed behind. Anything else: there is no night.
"""
import argparse
import csv
import datetime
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
import urllib.request
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
STAMP = r"\d{8}T\d{6}Z"
# An archive that stands still for so many days is told.
STALE = 5
SIDES = {
    "slim": {"pins": "shared/slim/pins", "arm64": "shared/arm64/pins", "update": "shared/tools/update-pins.py", "libraries": "licences/libraries.py",
             "exceptions": "licences/library-exceptions.tsv", "grype": [".grype.yaml"]},
    "large": {"pins": "shared/large/pins", "arm64": "shared/large/pins/arm64", "update": "shared/large/update-pins.py", "libraries": "shared/large/libraries.py",
              "exceptions": "shared/large/library-exceptions.tsv", "grype": [".grype.yaml", "shared/large/grype.yaml"]},
}
FILES = ("mise.lock", "downloads.env", "rust.env", "licences.tsv", "pip.txt", "uv-tools.txt", "keyring.txt")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bundle = load("bundle", HERE / "bundle.py")


def say(text):
    print(f"versions: {text}", file=sys.stderr, flush=True)


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "cove-pins"}), timeout=120) as r:
        return r.read()


# The pins, by tool

split = bundle.rules.split


def read_pins(folder):
    return {f: split(f, (folder / f).read_text()) for f in FILES if (folder / f).exists()}


def tools_of(pins):
    """{tool: {file: part}}"""
    out = {}
    for file, (_, parts) in pins.items():
        for tool, part in parts.items():
            out.setdefault(tool, {})[file] = part
    return out


def write_pins(folder, old, new, held):
    """The new pins, but the old part of every tool in held."""
    for file, (head, parts) in new.items():
        before = old.get(file, ("", {}))[1]
        (folder / file).write_text(head + "".join(before.get(t, part) if t in held else part for t, part in parts.items()))


def version(parts):
    """A tool's version as its pins name it."""
    for file, pattern in (("mise.lock", r'(?m)^version = "([^"]+)"'), ("downloads.env", r"(?m)^PYTHON_VERSION=(\S+)"), ("rust.env", r"(?m)^RUST_VERSION=(\S+)"),
                          ("rust.env", r"/archive/([\d.]+)/"), ("downloads.env", r"/(?:download|vault)/v?([^/]+)/"),
                          ("pip.txt", r"==([^\s\\]+)"), ("uv-tools.txt", r"==([^\s\\]+)"), ("keyring.txt", r"(?m)^keyring==([^\s\\]+)")):
        if m := re.search(pattern, parts.get(file, "")):
            return m[1]
    return "?"


def number(text):
    return [int(n) for n in re.findall(r"\d+", text)]


def sums(parts):
    return set(re.findall(r"\b[0-9a-f]{64}\b", "".join(p for f, p in parts.items() if f != "licences.tsv")))


# Why a new version is refused

def licence_changed(old, new, kinds, fetch=get):
    """Its licence files are of another kind than before: a program that is no longer free, for instance."""
    def of(parts):
        rows = [line.split("\t") for line in parts.get("licences.tsv", "").splitlines()]
        return set().union(*(kinds(fetch(r[3])) for r in rows)) if rows else set()
    if old.get("licences.tsv") == new.get("licences.tsv"):
        return None
    a, b = of(old), of(new)
    return None if a == b else f"its licence was {' and '.join(sorted(a)) or 'unknown'} and is now {' and '.join(sorted(b)) or 'unknown'}"


def library_gap(tool, module, work):
    """What the licence texts of this one program lack."""
    every = module.pinned()
    if tool not in every or tool in module.OTHER:
        return None
    pinned, module.pinned = module.pinned, lambda: {tool: every[tool]}
    try:
        module.write(work, work / f"{tool}.xz")
    except module.Gap as e:
        # One program alone doesn't need the others' exceptions.
        gaps = [g for g in str(e).split("\n  ") if not g.endswith(" is not needed") and " gaps, nothing written" not in g]
        return "; ".join(gaps)[:500] or None
    finally:
        module.pinned = pinned
    return None


def unpack(data, folder):
    folder.mkdir(parents=True)
    if zipfile.is_zipfile(io.BytesIO(data)):
        zipfile.ZipFile(io.BytesIO(data)).extractall(folder)
        return
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(folder, filter="data")
    except tarfile.ReadError: # the program itself
        (folder / folder.parent.name).write_bytes(data)
        (folder / folder.parent.name).chmod(0o755)


def lay_out(tool, parts, scan):
    """A tool's download where the image has it, for the scan. An exception names a path, and mise leaves out an archive's
    only top folder for some tools and not for others: so it lies there both ways."""
    text = "".join(p for f, p in parts.items() if f in ("mise.lock", "downloads.env"))
    urls = re.findall(r'(?m)^(?:url = "|[A-Z]+_URL=)(https://[^"\s]+)', text)
    if len(urls) != 1:
        return
    data = get(urls[0])
    if bundle.hashlib.sha256(data).hexdigest() not in sums(parts):
        raise ValueError(f"{urls[0]} is not the pinned file")
    for way in ("whole", "inside"):
        top = scan / f"{tool}@{version(parts)}@{way}"
        place = top / "usr/local/bin" if tool == "vault" else top / f"usr/local/share/mise/installs/{tool}/{version(parts)}"
        unpack(data, place)
        only = list(place.iterdir())
        if way == "inside" and len(only) == 1 and only[0].is_dir():
            only[0].rename(top / "inside")
            place.rmdir()
            (top / "inside").rename(place)


def weaknesses(changed, side, grype, work):
    """{(tool, version): {(weakness, library, its version)}} that the scan of the image would stop at, in one scan of all."""
    scan, seen, out = work / "scan", {}, {}
    shutil.rmtree(scan, ignore_errors=True)
    for tool, both in changed.items():
        for parts in both:
            lay_out(tool, parts, scan)
            out[tool, version(parts)] = set()
    if not scan.exists():
        return out
    config = [a for c in SIDES[side]["grype"] for a in ("--config", ROOT / c)]
    done = subprocess.run([ROOT / ".github/scan-folder.sh", pathlib.Path(grype).resolve().parent, scan, *config, "--only-fixed", "-q", "-o", "json"], check=True, capture_output=True)
    for m in json.loads(done.stdout)["matches"]:
        if m["vulnerability"]["severity"] in ("High", "Critical"):
            for place in m["artifact"]["locations"]:
                tool, number_, way = place["path"].strip("/").split("/")[0].split("@")
                seen.setdefault((tool, number_, way), set()).add((m["vulnerability"]["id"], m["artifact"]["name"], m["artifact"]["version"]))
    # What an exception takes out of one of the two ways is taken out.
    return {(t, v): seen.get((t, v, "whole"), set()) & seen.get((t, v, "inside"), set()) for t, v in out}


def not_this(what, number_):
    """The reason why no night may take this, from not-these.tsv, or None."""
    return next((f"not-these.tsv: {reason}" for name, which, reason in bundle.not_these() if name == what and which in ("*", number_)), None)


def refused(tool, old, new, module, found, work):
    """Why this tool stays at its old version, or None."""
    a, b = version(old), version(new)
    if why := not_this(tool, b):
        return why
    if a == b:
        return None if sums(old) == sums(new) else f"{b} has another checksum than before"
    if number(b) < number(a):
        return f"{b} is older than {a}"
    try:
        if why := licence_changed(old, new, module.kinds):
            return why
        if why := library_gap(tool, module, work):
            return why
        if more := found.get((tool, b), set()) - found.get((tool, a), set()):
            return "a serious weakness that " + a + " doesn't have: " + ", ".join(" ".join(m) for m in sorted(more)[:5])
    except Exception as e: # pylint: disable=broad-except
        # Whatever it is, this version was not looked at to the end.
        return f"it could not be checked: {type(e).__name__}: {str(e)[:300]}"
    return None


# The night's steps

def run(*command):
    """A script of this repository. Its own words go to the log."""
    say("runs " + " ".join(str(c) for c in command))
    done = subprocess.run([str(c) for c in command], check=False, cwd=ROOT, stdout=sys.stderr, stderr=subprocess.PIPE, text=True)
    print(done.stderr, file=sys.stderr, end="")
    if done.returncode:
        raise RuntimeError(f"{pathlib.Path(str(command[0] if len(command) == 1 else command[1])).name} ended with {done.returncode}: "
                           + " ".join(done.stderr.strip().splitlines()[-3:])[:300])


class Withdrawn(ValueError):
    """What we have is not what its maker offers any more. We keep it, and a person has to hear of it the same morning."""


class Meant(ValueError):
    """Packages that stay because somebody wrote it so. Any other reason is a fault, and told as an error: an image whose packages are not
    renewed gets no repairs, and looks the same as one for which there are none."""


def unchanged(commit, *paths):
    return not subprocess.run(["git", "-C", ROOT, "diff", "--quiet", commit, "HEAD", "--", *paths], check=False, capture_output=True).returncode


def yesterdays(path, side):
    """Start from the versions of the last published image: what can't be renewed tonight must not fall back to main's older
    ones. Where main has changed since that image, main's count."""
    if not path:
        return
    with tarfile.open(path, mode="r:") as tar:
        files = {e.name: tar.extractfile(e).read() for e in tar if e.isreg()}
    commit = bundle.note_of(files.pop(bundle.NOTE))["commit"]
    folder = SIDES[side]["pins"]
    folders = (f"{folder}/", f"{SIDES[side]['arm64']}/")
    if not (pins := unchanged(commit, folder)):
        say("main's pins have changed since the last published image, so they count")
    elif why := next((f"{n}: {w}" for n, data in files.items() if n.startswith(folders) and (w := bundle.why_not(n, data))), None):
        pins = False # all of them fit each other, or none
        say(f"last night's pins are not taken: {why}")
    for name, data in files.items():
        image = (ROOT / name).parent
        while image != ROOT and not (image / "image.env").exists():
            image = image.parent
        ours = image != ROOT and ("BASE" in settings(image)) == (side == "large") # a file of the other side brings nothing in here
        if pins if name.startswith(folders) else ours and unchanged(commit, name):
            if why := bundle.why_not(name, data):
                say(f"last night's {name} is not taken: {why}")
            else:
                (ROOT / name).write_bytes(data)


def tools(side, args, note):
    """Move the pins, and move back every tool whose new version is refused."""
    s = SIDES[side]
    folder = ROOT / s["pins"]
    before = {p: p.read_bytes() for f in (folder, ROOT / s["arm64"]) if f.is_dir() for p in f.iterdir() if p.is_file()}
    old = read_pins(folder)
    try:
        run(sys.executable, ROOT / s["update"])
        new = read_pins(folder)
        was, now = tools_of(old), tools_of(new)
        if was.keys() != now.keys():
            raise RuntimeError(f"other tools than before: {sorted(was.keys() ^ now.keys())}")
        module, held = load(f"libraries_{side}", ROOT / s["libraries"]), {}
        module = getattr(module, "base", module) # the loaded images' script changes the other one and runs that
        changed = {t: (was[t], now[t]) for t in sorted(now) if version(was[t]) != version(now[t])}
        found = weaknesses(changed, side, args.grype, args.work) if args.grype else {}
        for tool in sorted(t for t in now if was[t] != now[t]):
            if why := refused(tool, was[tool], now[tool], module, found, args.work) or not_the_same(folder, old, new, tool):
                held[tool] = why
        while True:
            write_pins(folder, old, new, held)
            git_restore(s["exceptions"]) # texts() may have taken a line out for a version that stays behind now
            if tools_of(read_pins(folder)) == was:
                for path, data in before.items(): # arm64's too
                    path.write_bytes(data)
                break
            texts(side, args.work)
            if not (more := arm64(side, args.work, {t for t in now if was[t] != now[t]} - set(held))):
                if side == "slim":
                    sources(folder, module)
                    run(sys.executable, ROOT / s["update"], "--check")
                # Found here, it costs the night's tools and not the whole night.
                for path in (*before, ROOT / s["exceptions"], ROOT / "licences/program-sources.tsv"):
                    if bundle.rules.may_change(name := str(path.relative_to(ROOT))) and (why := bundle.why_not(name, path.read_bytes())):
                        raise RuntimeError(f"{name}: {why}")
                break
            held |= more
    except Exception as e: # pylint: disable=broad-except
        for path, data in before.items():
            path.write_bytes(data)
        git_restore(s["exceptions"], "licences/program-sources.tsv")
        note["held"].append({"tool": f"every tool of {side}", "stays": "as it was", "refused": "", "why": f"{type(e).__name__}: {str(e)[:500]}"})
        return
    for tool in sorted(now):
        a, b = version(was[tool]), version(now[tool])
        if tool in held:
            # Another checksum for the same version, or an older version than ours.
            back = {"withdrawn": True} if number(b) < number(a) or a == b and sums(was[tool]) != sums(now[tool]) else {}
            note["held"].append({"tool": tool, "stays": a, "refused": b, "why": held[tool], **back})
        elif was[tool] != now[tool]:
            note["moved"].append({"tool": tool, "from": a, "to": b})


def not_the_same(folder, old, new, tool):
    """Why this tool's new version is not the same tool from the same place (rules.py), or None."""
    for file, (head, parts) in new.items():
        text = old[file][0] + "".join(parts.get(t, part) if t == tool else part for t, part in old[file][1].items())
        if why := bundle.why_not(str((folder / file).relative_to(ROOT)), text.encode()):
            return why
    return None


def arm64(side, work, moved):
    """The same versions for arm64, and their licence texts. {tool: why} of those that have none there."""
    s = SIDES[side]
    if not (ROOT / s["arm64"]).is_dir():
        return {}
    run(sys.executable, ROOT / s["update"], "--arm64")
    command = [sys.executable, ROOT / s["libraries"], "--arm64", "--work", work]
    done = subprocess.run([str(c) for c in command], check=False, cwd=ROOT, capture_output=True, text=True)
    if not done.returncode:
        return {}
    gaps = dict(re.findall(r"(?m)^(?:libraries:)? +([\w-]+): (.+)$", done.stderr))
    # texts() above has taken out what x86 doesn't need; an exception that only arm64 doesn't need is no reason.
    if not gaps or not set(gaps) <= moved:
        raise RuntimeError("arm64's licence texts: " + done.stderr[-400:])
    return {t: f"on arm64: {why}" for t, why in gaps.items()}


def git_restore(*names):
    subprocess.run(["git", "-C", ROOT, "checkout", "-q", "HEAD", "--", *names], check=True)


def texts(side, work):
    """The licence texts of the final versions. An exception that no program needs any more is taken out for the night."""
    s = SIDES[side]
    command = [sys.executable, ROOT / s["libraries"], "--work", work]
    try:
        run(*command)
    except RuntimeError:
        done = subprocess.run(command, check=False, cwd=ROOT, capture_output=True, text=True)
        path = ROOT / s["exceptions"]
        gone = {tuple(g) for g in re.findall(r"(?m)^  library-exceptions\.tsv: (\S+) (.+) is not needed$", done.stderr)}
        if done.returncode and gone:
            path.write_text("".join(l for l in path.read_text().splitlines(keepends=True) if tuple(l.split("\t")[:2]) not in gone))
            run(*command)
        elif done.returncode:
            raise


def sources(folder, module):
    """licences/program-sources.tsv: the crates whose source we keep, in the versions that are in the image now."""
    path = ROOT / "licences/program-sources.tsv"
    lines = path.read_text().splitlines(keepends=True)
    start = next(i for i, l in enumerate(lines) if not l.startswith("#"))
    rows = list(csv.DictReader(io.StringIO("".join(lines[start:])), delimiter="\t", quoting=csv.QUOTE_NONE))
    programs, libraries, _ = module.unpack((folder / "libraries.txt.xz").read_bytes())
    own = {p[0]: p[1].lstrip("v") for p in programs}
    for row in rows:
        if row["source"] in (row["program"], f"git-{row['program']}"):
            now = own[row["program"]]
        else:
            now = next(r[2] for r in libraries if r[:2] == (row["program"], row["source"]))
        if now == row["version"]:
            continue
        name = row["source"]
        url = f"https://static.crates.io/crates/{name}/{name}-{now}.crate"
        index = get(f"https://index.crates.io/{name[:2]}/{name[2:4]}/{name}" if len(name) > 3 else f"https://index.crates.io/{len(name)}/{name[0] + '/' if len(name) == 3 else ''}{name}")
        listed = next(e["cksum"] for e in map(json.loads, index.splitlines()) if e["vers"] == now)
        data = get(url)
        if bundle.hashlib.sha256(data).hexdigest() != listed:
            raise ValueError(f"{url} does not have its published checksum")
        row |= {"version": now, "url": url, "size": len(data), "sha256": listed}
    path.write_text("".join(lines[:start + 1]) + "".join("\t".join(str(v) for v in r.values()) + "\n" for r in rows))


def newest(text, distribution, until="99999999T999999Z"):
    """The archive's newest moment, from its own answer; of Debian's none after `until`, unless there is no other. Of Debian's security
    archive then none at all ("")."""
    if distribution == "debian-security":
        # After a week without an update it isn't even named. But what is named has to be a moment.
        found = json.loads(text)["result"].get(distribution, [])
        if wrong := [m for m in found if not re.fullmatch(STAMP, m)]:
            raise ValueError(f"not a moment: {wrong[0][:40]}")
        return max((m for m in found if m <= until), default="")
    if distribution == "debian":
        found = json.loads(text)["result"]["debian"]
        found = max((m for m in found if m <= until), default=max(found))
    else:
        found = datetime.datetime.strptime(re.search(r"(?m)^Date: (.+)$", text)[1], "%a, %d %b %Y %H:%M:%S %Z").strftime("%Y%m%dT%H%M%SZ")
    if not re.fullmatch(STAMP, found):
        raise ValueError(f"not a moment: {found[:40]}")
    return found


def settings(image):
    return dict(re.findall(r'(?m)^([A-Z0-9_]+)="?([^"\n]*)', (image / "image.env").read_text()))


def archive(image, note, now):
    """Move an image with Debian's or Ubuntu's packages to the archive of now.

    Security updates have moments of their own: Debian's are an archive apart, Ubuntu's a part that is often written hours after the other
    one. The image gets one moment, the later of the two. Both servers give for any moment what was there then, so the older one is at
    its own newest too."""
    ubuntu = settings(image)["SNAPSHOT_HOST"] == "snapshot.ubuntu.com"
    files = [f for f in (image / "mkosi.conf", image / "image.env", *image.glob("mkosi.sandbox/etc/apt/sources.list.d/*.sources")) if f.exists()]
    pattern = re.compile(rf"(?m)^(Snapshot=|SNAPSHOT=|URIs: https://snapshot\.debian\.org/archive/debian(?:-security)?/)({STAMP})$")
    at = [m[2] for f in files for m in pattern.finditer(f.read_text())]
    if ubuntu:
        release = {"26.04": "resolute", "24.04": "noble"}[settings(image)["OS_VERSION"]]
        urls = [("ubuntu", f"https://snapshot.ubuntu.com/ubuntu/dists/{release}-{part}/Release") for part in ("updates", "security")]
    else:
        after = (now - datetime.timedelta(days=7)).strftime("%Y%m%dT%H%M%SZ")
        urls = [(name, f"https://snapshot.debian.org/mr/timestamp/?archive={name}&after={after}") for name in ("debian", "debian-security")]
    try:
        if why := not_this(image.name, "*"):
            raise Meant(why)
        ago = lambda hours: (now - datetime.timedelta(hours=hours)).strftime("%Y%m%dT%H%M%SZ")
        # A copy of Debian's archive can still be on its way for a while after it is listed.
        moment = max(newest(get(url).decode(), name, ago(3)) for name, url in urls)
        if not at:
            raise ValueError("no moment in its files")
        moment = max(moment, *at)
        if moment < ago(24 * STALE):
            raise ValueError(f"the archive has nothing newer than {moment}")
    except Exception as e: # pylint: disable=broad-except
        note["held"].append({"tool": f"the packages of {image.name}", "stays": max(at, default="?"), "refused": "", "why": f"{type(e).__name__}: {str(e)[:300]}",
                             **({} if isinstance(e, Meant) else {"failed": True})})
        return
    for f in files:
        f.write_text(pattern.sub(rf"\g<1>{moment}", f.read_text()))


parts_of = bundle.rules.parts_of


def older(old, new):
    """The packages that are older in the new list: from a server that has fallen behind, or withdrawn by the distribution."""
    def of(text):
        out = {}
        for line in text.splitlines():
            if m := re.fullmatch(r"\S+  (.+)-([^-]+)-([^-]+)\.([^.]+)\.rpm  \S+", line):
                key, value = (m[1], m[4]), (parts_of(m[2]), parts_of(m[3]))
                out[key] = max(out.get(key, value), value)
        return out
    a, b = of(old), of(new)
    return sorted(name for name, arch in a.keys() & b.keys() if b[name, arch] < a[name, arch])


def rpm_list(image, side, args, note):
    """Write an image's list of RPM packages anew. A list with the same packages stays as it is, its date too."""
    # A loaded image's list is what it adds to its small image. So the small one's list has to be that of the published one.
    lists = args.bases and args.bases.with_name(f"{args.bases.name}.lists")
    for lock in sorted(image.glob("packages*.lock")):
        base = lists and lists / (image.name + (".arm64" if "arm64" in lock.name else ""))
        below = base and ROOT / settings(image)["BASE"] / lock.name
        old = lock.read_text()
        script = "shared/rpm/lock.sh" if side == "slim" else "shared/large/lock-rpm.sh"
        more = [] if side == "slim" else ["/cache"]
        more += ["--arm64"] if "arm64" in lock.name else []
        try:
            if why := not_this(image.name, "*"):
                raise Meant(why)
            if not args.builder:
                raise RuntimeError("no --builder to work it out in")
            (args.work / "rpm").mkdir(exist_ok=True)
            if base:
                below.write_bytes(base.read_bytes())
            run("docker", "run", "--rm", "-v", f"{ROOT}:/repo", "-v", f"{args.work / 'rpm'}:/cache", args.builder, f"/repo/{script}", image.name, *more)
            new = lock.read_text()
            if not new.startswith("# ") or not re.search(rf" {STAMP}\n", new) or len(new.splitlines()) < len(old.splitlines()) * 0.8:
                raise ValueError("the new list is not whole")
            if back := older(old, new):
                raise Withdrawn(f"older than before: {', '.join(back[:5])}")
            if why := bundle.why_not(str(lock.relative_to(ROOT)), lock.read_bytes()):
                raise ValueError(why)
        except Exception as e: # pylint: disable=broad-except
            lock.write_text(old)
            note["held"].append({"tool": f"the packages of {image.name}{' (arm64)' if 'arm64' in lock.name else ''}", "stays": "the list it had", "refused": "",
                                 "why": f"{type(e).__name__}: {str(e)[:300]}", **({} if isinstance(e, Meant) else {"withdrawn": True} if isinstance(e, Withdrawn) else {"failed": True})})
            continue
        finally:
            if base:
                git_restore(str(below.relative_to(ROOT)))
        if new.split("\n", 1)[1] == old.split("\n", 1)[1]:
            lock.write_text(old)
        elif side == "large":
            moment = re.search(STAMP, new.split("\n", 1)[0])[0]
            env = image / "image.env"
            which = "ARM64_SNAPSHOT" if "arm64" in lock.name else "SNAPSHOT"
            env.write_text(re.sub(rf"(?m)^{which}={STAMP}$", f"{which}={moment}", env.read_text()))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("side", choices=sorted(SIDES))
    for name in ("--work", "--out", "--yesterday", "--grype", "--bases"):
        ap.add_argument(name, type=pathlib.Path, required=name in ("--work", "--out"))
    ap.add_argument("--builder")
    ap.add_argument("--label")
    args = ap.parse_args()
    now = datetime.datetime.now(datetime.timezone.utc)
    args.work.mkdir(parents=True, exist_ok=True)
    args.work = args.work.resolve()
    if bundle.changed() or (ROOT / bundle.NOTE).exists():
        sys.exit("versions: this checkout has changes already")
    note = {"label": args.label or now.strftime("%Y-%m-%d"), "epoch": int(now.timestamp()), "commit": bundle.git("rev-parse", "HEAD").decode().strip(),
            "side": args.side, "held": [], "moved": []}
    images = [p.parent for p in sorted(ROOT.glob("*/image.env")) if ("BASE" in settings(p.parent)) == (args.side == "large")]
    for what, which, reason in bundle.still_there((SIDES[args.side]["pins"], SIDES[args.side]["arm64"])):
        note["held"].append({"tool": what, "stays": which, "refused": "", "withdrawn": True,
                             "why": f"main's own pins hold it, and not-these.tsv names it ({reason}). No night can go below main: change main's pins"})
    yesterdays(args.yesterday, args.side)
    if args.bases:
        bases = dict(line.split() for line in args.bases.read_text().splitlines())
        # Where the small image's list of packages is not to be had, the loaded one stays on the base in the commit (published.py).
        for image in [i for i in images if i.name not in bases]:
            images.remove(image)
            note["held"].append({"tool": f"the packages of {image.name}", "stays": "the list it had", "refused": "", "failed": True,
                                 "why": "its small image's versions file is not in the registry"})
        for image in images:
            env = image / "image.env"
            env.write_text(re.sub(r"(?m)^BASE_DIGEST=.*$", f"BASE_DIGEST={bases[image.name]}", env.read_text()))
    for image in images:
        rpm_list(image, args.side, args, note) if settings(image).get("FAMILY") == "redhat" else archive(image, note, now)
    tools(args.side, args, note)
    (ROOT / bundle.NOTE).write_text(json.dumps(note, indent=1) + "\n")
    bundle.pack(args.out)
    for m in note["moved"]:
        say(f"{m['tool']}: {m['from']} -> {m['to']}")
    tell(note["held"])


def tell(held):
    """To the log, and where the office's watch reads it without a login: as annotations, which GitHub shows ten of for a step. What a
    maker has withdrawn comes first, then packages that could not be renewed, as an error. All of them are in the versions file too."""
    held = sorted(held, key=lambda h: (not h.get("withdrawn"), not h.get("failed")))
    for n, h in enumerate(held):
        text = f"{h['tool']} stays at {h['stays']}, not {h['refused'] or 'renewed'}: {h['why']}".replace("\n", " ")
        if n == 9 and len(held) > 10:
            text = f"{len(held) - 9} more: " + ", ".join(x["tool"] for x in held[9:])
        if os.environ.get("GITHUB_ACTIONS") and n < 10:
            kind = "warning title=withdrawn" if h.get("withdrawn") else "error title=packages not renewed" if h.get("failed") else "warning title=held"
            print(f"::{kind}::{text}")
        say(f"HELD: {h['tool']}: {h['why']}")


if __name__ == "__main__":
    os.umask(0o022)
    main()

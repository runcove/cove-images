#!/usr/bin/env python3
"""bundle.py: one night's versions as one file, and what may be in it.

Usage: bundle.py pack <file>             what differs here from the commit, and night.json, as that file
       bundle.py take <file>             put its files here; the checkout must be that of its commit
       bundle.py check <file>            is this checkout exactly the commit and that file? Prints the file's checksum, the
                                         time for the files' dates and the date label
       bundle.py pins slim|arm64|large   the checksum of all pins of these images here
       bundle.py same <record> <record>  exit 0 when two images' records name the same content, 1 when not

The commit is never changed: an image names the commit and this file's checksum, and the two together are its recipe.
A night moves versions and nothing else. So the file may hold only the pins and lists below, and of a settings file
only the lines with a date or the base's checksum may differ. No script, no workflow, no new setting.
night.json has the date label, the time for the files' dates, the commit, and the tools that stayed behind, with the reason.
"""
import hashlib
import io
import json
import pathlib
import re
import subprocess
import sys
import tarfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
NOTE = "night.json"
# Written by a script as a whole.
WHOLE = re.compile(r"shared/[a-z0-9]+/pins/([a-z0-9]+/)?(mise\.lock|downloads\.env|rust\.env|licences\.tsv|pip\.txt|uv-tools\.txt|keyring\.txt|libraries\.txt\.xz)"
                   r"|licences/(program-sources|library-exceptions)\.tsv|shared/large/library-exceptions\.tsv"
                   r"|[a-z0-9-]+/packages(\.arm64)?\.lock")
# Written by people: only these lines may change, and only into this.
LINES = {
    re.compile(r"[a-z0-9-]+/mkosi\.conf"): r"Snapshot=\d{8}T\d{6}Z",
    re.compile(r"[a-z0-9-]+/image\.env"): r"SNAPSHOT=\d{8}T\d{6}Z|BASE_DIGEST=sha256:[0-9a-f]{64}",
    re.compile(r"[a-z0-9-]+/mkosi\.sandbox/etc/apt/sources\.list\.d/[a-z-]+\.sources"): r"URIs: https://snapshot\.debian\.org/archive/debian(-security)?/\d{8}T\d{6}Z",
}
FORMS = {"label": r"\d{4}-\d\d-\d\d(\.\d+)?", "commit": r"[0-9a-f]{40}"}
MOST = 50_000_000


def die(why):
    sys.exit(f"bundle: ERROR: {why}")


def git(*args):
    return subprocess.run(["git", "-c", "safe.directory=*", "-C", ROOT, *args], check=True, capture_output=True).stdout


def allowed(name, new):
    """Stop unless a night may give this file this content."""
    if WHOLE.fullmatch(name):
        return
    form = next((f for path, f in LINES.items() if path.fullmatch(name)), None)
    if not form:
        die(f"{name} is not a file that a night may change")
    old, new = git("show", f"HEAD:{name}").decode().split("\n"), new.decode().split("\n")
    if len(old) != len(new):
        die(f"{name} has another number of lines")
    for a, b in zip(old, new):
        if a != b and not (re.fullmatch(form, a) and re.fullmatch(form, b) and re.split("[=:]", a)[0] == re.split("[=:]", b)[0]):
            die(f"{name}: a night may not change this line: {a}")


def changed():
    """{file: content} of what differs here from the commit, new files too."""
    names = git("diff", "--no-renames", "--name-only", "-z", "HEAD") + git("ls-files", "-z", "--others", "--exclude-standard")
    out = {}
    for name in sorted(set(filter(None, names.decode().split("\0"))) - {NOTE}):
        path = ROOT / name
        if path.is_symlink() or not path.is_file():
            die(f"{name} is gone, or no plain file")
        out[name] = path.read_bytes()
        allowed(name, out[name])
    return out


def note_of(data):
    note = json.loads(data)
    if not isinstance(note.get("epoch"), int) or any(not re.fullmatch(f, str(note.get(k))) for k, f in FORMS.items()):
        die(f"{NOTE} lacks a label, a time or a commit of the right form")
    return note


def pack(path):
    note = (ROOT / NOTE).read_bytes()
    if note_of(note)["commit"] != git("rev-parse", "HEAD").decode().strip():
        die(f"{NOTE} names another commit")
    out = io.BytesIO()
    # The same content gives the same bytes: no owner, no time.
    with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in sorted({NOTE: note, **changed()}.items()):
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(data), 0o644
            tar.addfile(entry, io.BytesIO(data))
    path.write_bytes(out.getvalue())


def read(path):
    """{file: content} of such a file, each looked at."""
    if path.stat().st_size > MOST:
        die(f"{path.name} is too large")
    out = {}
    with tarfile.open(path, mode="r:") as tar:
        for entry in tar:
            if not entry.isreg() or entry.name in out:
                die(f"{entry.name}: only plain files, each once")
            out[entry.name] = tar.extractfile(entry).read()
    if NOTE not in out or note_of(out[NOTE])["commit"] != git("rev-parse", "HEAD").decode().strip():
        die("it is not for this commit")
    for name, data in out.items():
        if name != NOTE:
            allowed(name, data)
    return out


def take(path):
    files = read(path)
    if changed():
        die("this checkout has changes already")
    for name, data in files.items():
        if (ROOT / name).parent.resolve() != (ROOT / name).parent or (ROOT / name).is_symlink():
            die(f"{name} goes through a link")
        (ROOT / name).write_bytes(data)


def check(path):
    files = read(path)
    if {NOTE: (ROOT / NOTE).read_bytes(), **changed()} != files:
        die("this checkout is not the commit and that file")
    note = note_of(files[NOTE])
    print(hashlib.sha256(path.read_bytes()).hexdigest(), note["epoch"], note["label"])


def pins(side):
    folder = ROOT / "shared" / side / "pins"
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(folder)}\n" for p in sorted(folder.rglob("*")) if p.is_file()]
    if not lines:
        die(f"no pins of {side}")
    print(hashlib.sha256("".join(lines).encode()).hexdigest())


def content(record):
    """Of an image's record, what somebody who uses it could notice. Not the dates, nor the disk's own checksum."""
    keep = ("recipe", "base", "agent_version", "agent_sha256", "kernel", "pins_sha256")
    return {k: record.get(k) for k in keep} | {k: sorted(json.dumps(e, sort_keys=True) for e in record.get(k, [])) for k in ("downloads", "packages")}


def main():
    match sys.argv[1:]:
        case ["pack", path]: pack(pathlib.Path(path))
        case ["take", path]: take(pathlib.Path(path))
        case ["check", path]: check(pathlib.Path(path))
        case ["pins", ("slim" | "arm64" | "large") as side]: pins(side)
        case ["same", one, two]:
            a, b = (content(json.loads(pathlib.Path(p).read_text())) for p in (one, two))
            if not a["packages"] or not a["pins_sha256"]:
                print("bundle: the published image's record is too old to compare with", file=sys.stderr)
                sys.exit(1)
            sys.exit(0 if a == b else 1)
        case _: sys.exit(__doc__)


if __name__ == "__main__":
    main()

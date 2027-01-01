#!/usr/bin/env python3
"""bundle.py: one night's versions as one file, and what may be in it.

Usage: bundle.py pack <file>             what differs here from the commit, and night.json, as that file
       bundle.py take <file>             put its files here; the checkout must be that of its commit
       bundle.py check <file>            is this checkout exactly the commit and that file? Prints the file's checksum, the
                                         time for the files' dates and the date label
       bundle.py pins slim|arm64|large   the checksum of all pins of these images here
       bundle.py same <record> <record>  exit 0 when two images' records name the same content, 1 when not

The commit is never changed: an image names the commit and this file's checksum, and the two together are its recipe.
A night moves versions and nothing else: rules.py says what it may change in which file. No new file, no script, no setting.
night.json has the date label, the time for the files' dates, the commit, and the tools that stayed behind, with the reason.
"""
import datetime
import hashlib
import importlib.util
import io
import json
import pathlib
import re
import subprocess
import sys
import tarfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
NOTE = "night.json"
FORMS = {"label": r"\d{4}-\d\d-\d\d(\.\d+)?", "commit": r"[0-9a-f]{40}"}
MOST = 20_000_000
LIST = "shared/night/not-these.tsv"
AGENTS = "shared/large/pins/agents/"
# The time of the files' dates can be a little ahead of another machine's clock.
AHEAD = 3600
_here = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("agent_pins", _here.parent / "large/stages/agents/pins.py")
agent_pins = importlib.util.module_from_spec(spec)
_wrote, sys.dont_write_bytecode = sys.dont_write_bytecode, True # a folder __pycache__ there would go into the image
spec.loader.exec_module(agent_pins)
sys.dont_write_bytecode = _wrote
spec = importlib.util.spec_from_file_location("rules", _here / "rules.py")
rules = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rules)


def die(why):
    sys.exit(f"bundle: ERROR: {why}")


def git(*args):
    return subprocess.run(["git", "-c", "safe.directory=*", "-C", ROOT, *args], check=True, capture_output=True).stdout


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def committed(name):
    """A file's content in the commit, or None when it is no plain file there."""
    if not re.match(r"100(644|755) blob ", git("ls-tree", "HEAD", "--", f":(literal){name}").decode()):
        return None
    return git("show", f"HEAD:{name}")


def why_not(name, new):
    """Why a night may not give this file this content, or None."""
    if not rules.may_change(name) or (old := committed(name)) is None:
        return "it is not a file that a night may change"
    return rules.why_not(name, old, new, (now() + datetime.timedelta(seconds=AHEAD)).strftime("%Y%m%dT%H%M%SZ"), not_these())


def pins_of(*folders):
    """{pins file: its text in the commit}"""
    return {name: committed(name).decode() for name in rules.FILES if name.endswith((".lock", ".env", ".txt", "licences.tsv"))
            and (not folders or name.rpartition("/")[0] in folders) and committed(name) is not None}


def agents():
    """{coding agent or first-call program: its version in the commit}, by the names that shared/large/stages/agents/pins.py has."""
    texts = [committed(f"{AGENTS}{f}") for f in ("pins.json", "package.json")]
    if None in texts:
        return {}
    pins, npm = map(json.loads, texts)
    return {n: p["version"] for n, p in pins.items()} | {n: npm["dependencies"][p] for n, p in agent_pins.NPM.items()}


def not_these():
    """The rows of not-these.tsv, as the commit has them: in the build too, since the job that works out the versions runs the newest
    mise before anybody could ask whether it is one of these. A row that would do nothing stops everything: somebody relies on it."""
    if (text := committed(LIST)) is None:
        die(f"{LIST} is not in the commit")
    rows = [line.split("\t") for line in text.decode().splitlines() if line and not line.startswith("#")]
    tools = {tool for name, pins in pins_of().items() for tool in rules.split(name.rpartition("/")[2], pins)[1]} | set(agents()) if rows else set()
    for row in rows:
        if len(row) != 3 or not row[2].strip():
            die(f"{LIST}: not three parts with a tab between: {row}")
        if committed(f"{row[0]}/image.env") is not None:
            if row[1] != "*":
                die(f"{LIST}: for an image's packages the version is *: {row}")
        elif row[0] not in tools:
            die(f"{LIST}: no tool and no image of this name: {row[0]}. There are {', '.join(sorted(tools))}")
        elif row[1] != "*" and not rules.TOKEN.fullmatch(row[1]):
            die(f"{LIST}: {row[1]!r} is not a version as the pins have it, such as 1.10.0, or *: {row}")
    return rows


def still_there(folders):
    """The rows whose version the commit's own pins have."""
    found = [rules.numbers_of(name.rpartition("/")[2], text) for name, text in pins_of(*folders).items()]
    if not folders or AGENTS.startswith(tuple(f"{f}/" for f in folders)):
        found.append({n: {v} for n, v in agents().items()})
    return [row for row in not_these() if any(row[1] in tools.get(row[0], ()) for tools in found)]


def allowed(name, new):
    """Stop unless a night may give this file this content."""
    if why := why_not(name, new):
        die(f"{name}: {why}")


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
    try:
        note = json.loads(data)
    except ValueError:
        die(f"{NOTE} cannot be read")
    if not isinstance(note, dict) or type(note.get("epoch")) is not int or any(not re.fullmatch(f, str(note.get(k)), re.A) for k, f in FORMS.items()):
        die(f"{NOTE} lacks a label, a time or a commit of the right form")
    return note


def tonight(note):
    """Stop unless its time is of after the commit and not to come, and the label is that day's. The label is given out first, and
    midnight can come in between."""
    days = [datetime.datetime.fromtimestamp(note["epoch"] - ago, datetime.timezone.utc).strftime("%Y-%m-%d") for ago in (0, 86400)] \
        if int(git("log", "-1", "--format=%ct")) - AHEAD <= note["epoch"] <= now().timestamp() + AHEAD else []
    if note["label"][:10] not in days:
        die(f"{NOTE} has a time or a label of another day")


def packed(files):
    """These files as one. The same content gives the same bytes: no owner, no time."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in sorted(files.items()):
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(data), 0o644
            tar.addfile(entry, io.BytesIO(data))
    return out.getvalue()


def pack(path):
    note = (ROOT / NOTE).read_bytes()
    if note_of(note)["commit"] != git("rev-parse", "HEAD").decode().strip():
        die(f"{NOTE} names another commit")
    path.write_bytes(packed({NOTE: note, **changed()}))


def read(path):
    """{file: content} of such a file, each looked at."""
    if path.stat().st_size > MOST:
        die(f"{path.name} is too large")
    whole, out = path.read_bytes(), {}
    try:
        with tarfile.open(fileobj=io.BytesIO(whole), mode="r:") as tar:
            for entry in tar:
                if not entry.isreg() or entry.size > MOST or entry.name in out:
                    die(f"{entry.name}: only plain files, each once")
                out[entry.name] = tar.extractfile(entry).read()
        # So nothing is in it that another reader of such files would see and this one doesn't.
        if packed(out) != whole:
            die("it is not as this program writes it")
    except (tarfile.TarError, ValueError, UnicodeError):
        die("it cannot be read")
    if NOTE not in out or (note := note_of(out[NOTE]))["commit"] != git("rev-parse", "HEAD").decode().strip():
        die("it is not for this commit")
    tonight(note)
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

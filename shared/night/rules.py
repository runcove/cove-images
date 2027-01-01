"""rules.py: what a night may change in each file that it may change at all. bundle.py asks, before anything uses the file.

The night's versions are worked out by a job that also runs other people's programs. So this doesn't trust it. A night moves
versions: the same tools and packages as in the commit, each from the same place, none older, and nothing else in any file.
Each address must be the commit's with other numbers, which keeps the host, the project and the file. What a maker really
renames, adds or drops is refused here too: a person looks at it and changes the commit.

What is left: for the same tool it can still name another real release of its maker, if that is not older than the commit's:
one of an hour ago, or one from before yesterday's. And it can name a wrong checksum; then the build fails. What a licence
text says is not compared with anything.
"""
import collections
import lzma
import re
import tomllib

STAMP = r"\d{8}T\d{6}Z"
SHA = r"[0-9a-f]{64}"
NUMBER = r"\d+(?:\.\d+)+"
DAY = r"20\d{6}"
TOKEN = re.compile(rf"(?<![\d.]){NUMBER}|(?<!\d){DAY}(?!\d)")
# The largest list of licence texts has 8 MB.
MOST_TEXT = 40_000_000
RPM = re.compile(rf"{SHA}  (?P<file>(?P<name>[A-Za-z0-9][\w.+-]*)-(?P<version>[\w.+~^]+)-(?P<release>[\w.+~^]+)\.(?P<arch>x86_64|aarch64|i686|noarch)\.rpm)"
                 r"  (?P<source>[A-Za-z0-9][\w.+-]*)-[\w.+~^]+-[\w.+~^]+\.src\.rpm", re.A)


class No(Exception):
    """Why a night may not do this."""


def need(good, why):
    if not good:
        raise No(why)


def numbers(text):
    return [int(n) for n in re.findall(r"\d+", text)]


def not_older(old, new, what):
    """Two versions of the same form, so that no test version takes the place of a release."""
    form = lambda v: re.sub(r"[\d.]+", "#", v)
    need(re.fullmatch(r"[A-Za-z0-9.+-]{1,60}", new) and form(old) == form(new), f"{what} is not a version like {old}: {new[:60]!r}")
    need(numbers(new) >= numbers(old), f"{what} would be {new}, older than {old}")


def address(old, new, what):
    """The same address with other numbers. Returns the versions in the new one."""
    # github.com and the like: the owner and the project, which may have numbers in their names, stay as they are.
    fixed = re.match(r"https://(?:(?:raw\.)?github(?:usercontent)?\.com|gitlab\.com)/[^/]+/[^/]+/|https://[^/]+/", old)[0]
    form, seen, at = re.escape(fixed), {}, len(fixed)
    for m in TOKEN.finditer(old, at):
        form += re.escape(old[at:m.start()])
        if m[0] in seen: # the same number again
            form += rf"(?P=n{seen[m[0]]})"
        else:
            seen[m[0]] = len(seen)
            form += rf"(?P<n{seen[m[0]]}>{DAY if re.fullmatch(DAY, m[0]) else NUMBER})"
        at = m.end()
    found = re.fullmatch(form + re.escape(old[at:]), new, re.A)
    need(found, f"{what} would come from another place: {new[:200]!r}, not {old}")
    for before, n in seen.items():
        not_older(before, found[f"n{n}"], what)
    return set(found.groups())


def moment(old, new, now, what):
    need(re.fullmatch(STAMP, new, re.A) and old <= new <= now, f"{what} would be of {new[:20]!r}: older than {old}, or not yet")


def settings(old, new, _):
    """NAME=value. A shell reads this file, so a value has no character that means something to it."""
    def read(text):
        lines = text.split("\n")
        need(lines.pop() == "", "the last line is cut off")
        values = [re.fullmatch(r"([A-Z][A-Z0-9_]*)=([A-Za-z0-9:/._%+-]+)", line) for line in lines if not line.startswith("#")]
        need(all(values), "a line is not NAME=value")
        return [line for line in lines if line.startswith("#")], [m.groups() for m in values]
    (notes, a), (new_notes, b) = read(old), read(new)
    need(notes == new_notes and [k for k, _ in a] == [k for k, _ in b], "other names than in the commit")
    named, whole, new_whole = {}, dict(a), dict(b)
    for (key, before), (_, after) in zip(a, b):
        tool, _, kind = key.rpartition("_")
        if kind == "URL":
            named[tool] = address(before, after, key)
        elif kind == "SHA256":
            need(re.fullmatch(SHA, after), f"{key} is no checksum")
            need(before == after or whole.get(f"{tool}_URL") != new_whole.get(f"{tool}_URL"), f"{key} is another one for the same file")
        elif kind == "VERSION":
            not_older(before, after, key)
        else:
            need(before == after, f"{key} is not for a night to change")
    for key, version in b:
        if key.endswith("_VERSION"):
            urls = [v for tool, v in named.items() if tool.split("_")[0] == key.removesuffix("_VERSION")]
            need(urls and all(version in v for v in urls), f"{key} is not the version in its address")


def mise(old, new, _):
    """mise's own lock. First each line by itself, so that no other reader of TOML can find something else in it."""
    line = re.compile(r'|lockfile_version = \d+|\[\[tools\.(?:[a-z0-9-]+|"[\w:/.-]+")\]\]|\[tools\.(?:[a-z0-9-]+|"[\w:/.-]+")\."platforms\.[a-z0-9-]+"\]'
                      r'|[a-z_]+ = "[\w:/.%+-]*"|specifiers = \["[\w.-]+"\]', re.A)
    notes = [l for l in old.split("\n") if l.startswith("#")]
    lines = new.split("\n")
    need([l for l in lines if l.startswith("#")] == notes and all(line.fullmatch(l) for l in lines if l not in notes), "a line is not one that mise writes")
    try:
        a, b = tomllib.loads(old), tomllib.loads(new)
    except tomllib.TOMLDecodeError as e:
        raise No(f"it cannot be read: {e}") from e
    need({k: v for k, v in a.items() if k != "tools"} == {k: v for k, v in b.items() if k != "tools"}, "something besides the tools is new")
    need(a["tools"].keys() == b["tools"].keys(), "other tools than in the commit")
    for tool, before in a["tools"].items():
        after = b["tools"][tool]
        need(len(before) == len(after) == 1, f"{tool} is there twice")
        before, after = before[0], after[0]
        own = lambda e: {k: v for k, v in e.items() if k != "version" and not k.startswith("platforms.")}
        need(own(before) == own(after) and before.keys() == after.keys(), f"{tool} is of another kind than in the commit")
        not_older(before["version"], after["version"], tool)
        for name in (k for k in before if k.startswith("platforms.")):
            x, y = before[name], after[name]
            need({*x} - {"checksum_source", "url_api"} <= {*y} <= {*x, "checksum_source", "url_api", "provenance"}, f"{tool} has other lines than in the commit")
            need(re.fullmatch(f"sha256:{SHA}", y["checksum"]), f"{tool} has no checksum")
            need(x["url"] != y["url"] or x["checksum"] == y["checksum"], f"{tool} has another checksum for the same file")
            need(all(re.fullmatch("[a-z-]+", y.get(k, "x")) for k in ("checksum_source", "provenance")), f"{tool} has an odd word about its checksum")
            need(x.get("provenance") in (None, y.get("provenance")), f"{tool} says something else about who made it")
            need(after["version"] in address(x["url"], y["url"], tool) or x == y and before["version"] == after["version"],
                 f"{tool} has another version in its address")
            # Nobody asks there while the lock has an address. It names the same project or is not there.
            project = re.match(r"https://github\.com/([^/]+/[^/]+)/", x["url"])
            if "url_api" in y and project:
                need(re.fullmatch(rf"https://api\.github\.com/repos/{re.escape(project[1])}/releases/assets/\d+", y["url_api"], re.A), f"{tool} has an address of another project")
            elif "url_api" in y: # gitlab.com's has the dots of a version as %2E
                need("url_api" in x, f"{tool} has an address that it had not")
                address(x["url_api"].replace("%2E", "."), y["url_api"].replace("%2E", "."), tool)


def python(old, new, _):
    """pip's list: name==version and checksums, no option and no address."""
    block = re.compile(rf"([A-Za-z0-9][A-Za-z0-9._-]*)==([0-9]+(?:\.[0-9]+)*)((?: (?:\\\n    )?--hash=sha256:{SHA})+)\n")
    def read(text):
        out, at = [], 0
        while at < len(text):
            m = block.match(text, at)
            need(m, "a line is not a package with its version and checksums")
            out.append((m[1], m[2], m[3]))
            at = m.end()
        return out
    a, b = read(old), read(new)
    need([p[0] for p in a] == [p[0] for p in b], f"other packages than in the commit: {', '.join(sorted({p[0] for p in a} ^ {p[0] for p in b})) or 'in another order'}")
    for (name, before, sums), (_, after, new_sums) in zip(a, b):
        not_older(before, after, name)
        need(before != after or sums == new_sums, f"{name} has other checksums for the same version")


def licences(old, new, _):
    """tool, file, checksum, address: the build writes each text under the tool's and the file's name."""
    def read(text):
        rows = [line.split("\t") for line in text.removesuffix("\n").split("\n")]
        need(text.endswith("\n") and all(len(r) == 4 for r in rows), "a line has not four parts")
        return rows
    places, known = {}, {}
    for tool, file, sha, url in read(old):
        places[tool], known[url] = url.removesuffix(file), sha
    rows = read(new)
    need({r[0] for r in rows} == places.keys(), "other tools than in the commit")
    need(len({(r[0].rpartition("/")[2], r[1]) for r in rows}) == len(rows), "a text is there twice")
    for tool, file, sha, url in rows:
        need(re.fullmatch(r"[A-Za-z0-9][\w.-]*", file, re.A) and re.fullmatch(SHA, sha), f"{tool} has a text with a wrong name or checksum")
        need(url.endswith(f"/{file}"), f"{tool}'s text comes from a file of another name")
        address(places[tool], url.removesuffix(file), f"the licence of {tool}")
        need(known.get(url, sha) == sha, f"{tool}'s text {file} has another checksum than before")


def table(text):
    """(all up to the line with the names, the rows)"""
    lines = text.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if not line.startswith("#")), len(lines)) + 1
    return lines[:start], [line.removesuffix("\n").split("\t") for line in lines[start:]]


def sources(old, new, _):
    (head, a), (new_head, b) = table(old), table(new)
    need(head == new_head and len(a) == len(b) and new.endswith("\n"), "other lines than in the commit")
    for before, after in zip(a, b):
        need(len(after) == 7, "a line has not seven parts")
        if before == after:
            continue
        _, name, version, url, size, sha, _ = after
        need(before[:2] + before[6:] == after[:2] + after[6:], "another program or licence")
        not_older(before[2], version, name)
        need(before[2] != version, f"{name} has other bytes for the same version")
        need(url == f"https://static.crates.io/crates/{name}/{name}-{version}.crate" and re.fullmatch(r"\d{1,9}", size, re.A) and re.fullmatch(SHA, sha),
             f"{name} comes from another place")


def exceptions(old, new, _):
    """A night only takes out what no program needs any more."""
    left = iter(old.splitlines(keepends=True))
    need(new.startswith(old.split("\n", 1)[0] + "\n") and all(line in left for line in new.splitlines(keepends=True)), "a line is not in the commit")


def texts(old, new, _):
    """The libraries' licence texts, packed. The build compares its programs' checksums with the pins."""
    def read(data):
        tool = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=200_000_000)
        try:
            out = tool.decompress(data, MOST_TEXT)
        except lzma.LZMAError as e:
            raise No(f"it cannot be unpacked: {e}") from e
        need(tool.eof and not tool.unused_data, "there is more in it than one text, or far too much")
        return out
    def programs(data):
        return [line.split(b"\t")[0] for line in re.split(rb"\nPROGRAMS: .*\n|\nLIBRARIES: ", data)[1].splitlines() if line]
    a, b = read(old), read(new)
    need(not re.search(rb"[\x00-\x08\x0b\x0e-\x1f\x7f]", b), "there is something else than text in it")
    need(b.count(b"\nPROGRAMS: ") == 1 and programs(a) == programs(b), "it is not about the same programs")


def parts_of(text):
    """A version in the pieces that rpm compares: numbers above letters, and "~" below everything, also below the end."""
    return [(-1, 0, "") if p == "~" else (0, 1, "") if p == "^" else (2, int(p), "") if p.isdigit() else (1, 0, p) for p in re.findall(r"\d+|[A-Za-z]+|[~^]", text)] + [(0, 0, "")]


def rpm(old, new, now):
    """The packages of Fedora or Rocky: the same ones, none older. Who signed each is looked at by the build."""
    def read(text):
        head, _, rest = text.partition("\n")
        stamp = re.fullmatch(rf"(# Written by shared/[a-z/-]+\.sh\. The newest packages of )({STAMP})", head, re.A)
        rows = [RPM.fullmatch(line) for line in rest.removesuffix("\n").split("\n")]
        need(stamp and text.endswith("\n") and all(rows), "a line is not a package")
        out = collections.defaultdict(list)
        for m in rows:
            out[m["name"], m["arch"], m["source"]].append((parts_of(m["version"]), parts_of(m["release"]), m["file"]))
        return stamp.groups(), {k: sorted(v) for k, v in out.items()}
    (head, before), a = read(old)
    (new_head, after), b = read(new)
    need(head == new_head, "another first line")
    moment(before, after, now, "the list")
    count = lambda found: {k: len(v) for k, v in found.items()}
    if count(a) != count(b):
        other = sorted({f"{k[0]} {k[1]} of {k[2]}" for k, _ in count(a).items() ^ count(b).items()})
        raise No(f"other packages than in the commit: {', '.join(other[:10])}")
    older = [y[2] for k in a for x, y in zip(a[k], b[k]) if y[:2] < x[:2]]
    need(not older, f"older than in the commit: {', '.join(older[:5])}")


def lines(old, new, now):
    """A file that people write: only the lines with the archive's moment or the base may be others."""
    form = re.compile(rf"(Snapshot=|(?:ARM64_)?SNAPSHOT=|URIs: https://snapshot\.debian\.org/archive/debian(?:-security)?/)({STAMP})|(BASE_DIGEST=)(sha256:{SHA})", re.A)
    a, b = old.split("\n"), new.split("\n")
    need(len(a) == len(b), "another number of lines")
    for x, y in zip(a, b):
        if x != y:
            before, after = form.fullmatch(x), form.fullmatch(y)
            need(before and after and (before[1], before[3]) == (after[1], after[3]), f"a night may not change this line: {x}")
            if before[1]:
                moment(before[2], after[2], now, before[1].rstrip("="))


# What no night may take (not-these.tsv)

# Which tool a line of a settings file belongs to, by the start of its name. The longer one first.
OWNERS = {"RUSTUP": "rustup", "RUST": "rust", "MISE": "mise", "UV": "uv", "PYTHON": "python", "VAULT": "vault"}


def short(name):
    """mise's name for a tool may name its place too: aqua:XAMPPRocky/tokei."""
    return name.rpartition("/")[2]


def split(file, text):
    """(what is no tool's, {tool: its part}) of a pins file."""
    head, parts, tool = "", {}, None
    for line in text.splitlines(keepends=True):
        if file == "mise.lock":
            if m := re.match(r'\[\[tools\."?([^"\]]+)"?\]\]', line):
                tool = short(m[1])
        elif file.endswith(".env"):
            tool = next((t for start, t in OWNERS.items() if line.startswith(f"{start}_")), None)
        elif file == "licences.tsv":
            tool = short(line.split("\t")[0])
        elif file == "keyring.txt": # with all it needs, so one tool
            tool = "keyring"
        elif m := re.match(r"([A-Za-z0-9._-]+)==", line):
            tool = m[1]
        if tool:
            parts[tool] = parts.get(tool, "") + line
        else:
            head += line
    return head, parts


def numbers_of(file, text):
    """{tool: every version and date in its part}, wherever it stands: a version and its address may not say different things."""
    return {tool: {m[0] for m in TOKEN.finditer(re.sub(SHA, "", part.replace("%2E", ".")))} for tool, part in split(file, text)[1].items()}


def banned(name, old, new, rows):
    """Why this file brings in something that not-these.tsv names, or None. What the commit has itself is not brought in."""
    file = name.rpartition("/")[2]
    if name in FILES and FILES[name] in (mise, settings, python, licences):
        before, after = split(file, old)[1], split(file, new)[1]
        then, now = numbers_of(file, old), numbers_of(file, new)
        for what, which, reason in rows:
            if before.get(what) != after.get(what) and (which == "*" or which in now.get(what, set()) - then.get(what, set())):
                return f"{what} {'' if which == '*' else which + ' '}is in not-these.tsv: {reason}"
    elif name not in FILES:
        # The base of a loaded image is not one of its packages.
        packages = lambda text: [line for line in text.splitlines() if not line.startswith("BASE_DIGEST=")]
        for what, _, reason in rows:
            if what == name.split("/", 1)[0] and packages(old) != packages(new):
                return f"the packages of {what} are in not-these.tsv: {reason}"
    return None


SLIM, ARM64, LARGE, LARGE_ARM64 = "shared/slim/pins/", "shared/arm64/pins/", "shared/large/pins/", "shared/large/pins/arm64/"
FILES = {
    **{f"{p}mise.lock": mise for p in (SLIM, ARM64, LARGE, LARGE_ARM64)},
    **{f"{p}libraries.txt.xz": texts for p in (SLIM, ARM64, LARGE, LARGE_ARM64)},
    **dict.fromkeys((f"{SLIM}downloads.env", f"{ARM64}downloads.env", f"{LARGE}rust.env", f"{LARGE_ARM64}rust.env"), settings),
    **dict.fromkeys((f"{SLIM}pip.txt", f"{SLIM}uv-tools.txt", f"{LARGE}pip.txt", f"{LARGE}keyring.txt"), python),
    f"{SLIM}licences.tsv": licences,
    "licences/program-sources.tsv": sources,
    "licences/library-exceptions.tsv": exceptions,
    "shared/large/library-exceptions.tsv": exceptions,
}
IMAGE = {
    re.compile(r"[a-z0-9-]+/packages(\.arm64)?\.lock", re.A): rpm,
    re.compile(r"[a-z0-9-]+/(mkosi\.conf|image\.env|mkosi\.sandbox/etc/apt/sources\.list\.d/[a-z-]+\.sources)", re.A): lines,
}


def may_change(name):
    return FILES.get(name) or next((rule for path, rule in IMAGE.items() if path.fullmatch(name)), None)


def why_not(name, old, new, now, rows=()):
    """Why a night may not give this file this content, or None. `old` is the commit's, `now` the moment, as 20270102T000000Z, and
    `rows` those of not-these.tsv."""
    if not (rule := may_change(name)):
        return "it is not a file that a night may change"
    if old == new:
        return None
    try:
        need(len(new) <= 2 * len(old) + 20_000, "it is far larger than in the commit")
        if rule is not texts:
            old, new = old.decode(), new.decode("utf-8")
            need(not re.search(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ufeff]", new), "there is a character in it that no such file has")
        rule(old, new, now)
        if rule is not texts and (why := banned(name, old, new, rows)):
            return why
    except UnicodeDecodeError:
        return "it is not text"
    except No as e:
        return str(e)
    except (ValueError, LookupError, RecursionError) as e: # a number of 5000 digits, say
        return f"it cannot be read: {type(e).__name__}: {str(e)[:200]}"
    return None

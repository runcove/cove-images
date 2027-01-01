#!/usr/bin/env python3
"""published.py: what is in the registry already, asked without a login. An image counts only with its signature checked.

Usage: published.py label <owner> slim|large              today's next date label, above all that these images have
       published.py yesterday <owner> slim|large <file>   the versions file of the newest of these images; no file if none has one
       published.py bases <owner> <file>                  "<loaded image> <digest>" each: the newest small image to build it on.
                                                          <file>.lists/<loaded image> is that small image's list of RPM packages, and
                                                          <loaded image>.arm64 beside it the one for arm64
       published.py recent <owner> <loaded image>         stop unless it is built on one of the three newest of its small image
       published.py latest <owner>                        the loaded images whose "latest" is one that was taken back, as JSON: "move", each
                                                          with the label and digest to go back to and the digest it is on, and "stuck", each with the reason
       published.py with <owner> <since> <name> <version> lines for taken-back.tsv: every image since that day (2027-01-02) that has this
                                                          version of a tool or a package, or that is built on that image: with
                                                          <name> a small image's folder and <version> its label. What it reads
                                                          stays in ~/.cache/cove-images, so the next question is quicker
       published.py record <owner> <image> <file>         the record of the newest one: what is in it

The newest is the one with the newest date label that taken-back.tsv doesn't name. The signature must name that label too, so an older image can't pose as it.
COSIGN: the pinned program, as shared/large/fetch-base.sh gets it. Needs Python only besides.
"""
import concurrent.futures
import contextlib
import datetime
import hashlib
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
LABEL = re.compile(r"\d{4}-\d\d-\d\d(\.\d+)?")
SIGNER = "https://github.com/{}/cove-images/.github/workflows/{}.yml@refs/heads/main"
ISSUER = "https://token.actions.githubusercontent.com"
TYPES = "application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json"
VERSIONS = "application/vnd.cove.versions.v1.tar"


def die(why):
    sys.exit(f"published: ERROR: {why}")


class Gone(Exception):
    """An image's versions file is not in the registry, or not the one it names. That image is passed over, not the night."""


def warn(why):
    print(f"published: {why}", file=sys.stderr)
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::warning title=held::{why}", file=sys.stderr)


def images(side):
    """{image: its base, or None}"""
    found = {p.parent.name: re.search(r"(?m)^BASE=(\S+)$", p.read_text()) for p in sorted(ROOT.glob("*/image.env"))}
    return {n: b and b[1] for n, b in found.items() if bool(b) == (side == "large")}


def rows_of(text):
    return [line.split("\t") for line in text.splitlines() if line and not line.startswith("#")]


def taken_back(*images_):
    """The labels of these images that nobody should use any more."""
    rows = rows_of((ROOT / "shared/night/taken-back.tsv").read_text())
    if bad := [r for r in rows if len(r) != 3 or not (ROOT / r[0] / "image.env").exists() or not LABEL.fullmatch(r[1]) or not r[2].strip()]:
        die(f"taken-back.tsv: not an image, a label and a reason: {bad[0]}")
    return {r[1] for r in rows if r[0] in images_}


def order(label):
    return [int(n) for n in re.findall(r"\d+", label)]


class Registry:
    def __init__(self, owner, keep=None):
        """`keep`: a folder for what was read by its digest, which never changes"""
        if not re.fullmatch(r"[A-Za-z0-9-]+", owner):
            die("not an owner's name")
        self.owner, self.tokens, self.keep, self.thread = owner.lower(), {}, keep, threading.local()

    @property
    def following(self):
        """Where the answer that this thread got last goes on: others ask at the same time."""
        return getattr(self.thread, "following", None)

    @following.setter
    def following(self, link):
        self.thread.following = link

    def ask(self, image, path):
        name = f"{self.owner}/cove-{image}"
        if name not in self.tokens:
            with urllib.request.urlopen(f"https://ghcr.io/token?scope=repository:{name}:pull", timeout=60) as r:
                self.tokens[name] = json.load(r)["token"]
        request = urllib.request.Request(f"https://ghcr.io/v2/{name}/{path}", headers={"Authorization": f"Bearer {self.tokens[name]}", "Accept": TYPES})
        with urllib.request.urlopen(request, timeout=120) as r:
            self.following = re.match(r'<([^>]+)>;\s*rel="?next"?', r.headers.get("Link") or "")
            return r.read()

    def tags(self, image):
        """Every label. The registry gives at most 1000 at once, the oldest first, and says where the next ones are."""
        path, out = "tags/list?n=1000", []
        while path:
            out += json.loads(self.ask(image, path))["tags"] or []
            # Only its question is taken from the answer, not its host or path.
            path = self.following and f"tags/list?{urllib.parse.urlsplit(self.following[1]).query}"
        return out

    def labels(self, image, versions=False):
        """Its date labels, the newest first, without those taken back. None for an image that isn't there. `versions`: each that was
        ever used: also those taken back, and those that only a versions file has, of an image that failed after it."""
        try:
            tags = self.tags(image)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                return []
            raise
        tags = {tag.removeprefix("versions-") for tag in tags} if versions else set(tags) - taken_back(image)
        return sorted(filter(LABEL.fullmatch, tags), key=order, reverse=True)

    def part(self, image, kind, digest):
        is_it = lambda data: f"sha256:{hashlib.sha256(data).hexdigest()}" == digest
        if self.keep and re.fullmatch("sha256:[0-9a-f]{64}", digest):
            with contextlib.suppress(OSError):
                if is_it(data := (self.keep / digest[7:]).read_bytes()):
                    return data
        data = self.ask(image, f"{kind}/{digest}")
        if not is_it(data):
            die(f"{digest} of {image} is not what its digest says")
        self.store(digest, data)
        return data

    def store(self, digest, data):
        """Whole or not at all. Without room for it the answer is the same, only slower."""
        if self.keep:
            with contextlib.suppress(OSError), tempfile.NamedTemporaryFile(dir=self.keep) as f:
                f.write(data)
                f.flush()
                os.link(f.name, self.keep / digest[7:])

    def signed(self, image, label, digest):
        flow = "publish-large" if images("large").keys() & {image} else "publish"
        with tempfile.TemporaryDirectory() as empty: # no login of the caller's
            done = subprocess.run([os.environ["COSIGN"], "verify", "--certificate-oidc-issuer", ISSUER, "--certificate-identity", SIGNER.format(self.owner, flow),
                                   "-a", f"name=cove-{image}", "-a", f"version={label}", f"ghcr.io/{self.owner}/cove-{image}@{digest}"],
                                  check=False, capture_output=True, env={**os.environ, "DOCKER_CONFIG": empty})
        return done.returncode == 0

    def newest(self, image, label=None):
        """(label, digest) of the newest one, or of that one, or None when there is none. One without a good signature stops everything."""
        labels = [label] if label else self.labels(image)
        if not labels:
            return None
        data = self.ask(image, f"manifests/{labels[0]}")
        digest = f"sha256:{hashlib.sha256(data).hexdigest()}"
        self.store(digest, data)
        if not self.signed(image, labels[0], digest):
            die(f"cove-{image}:{labels[0]} ({digest}) is not signed by our workflow under that label")
        return labels[0], digest

    def record(self, image, label=None):
        """(label, record of its half for ARCH, amd64 unless set), of the newest one or of that one"""
        if not (found := self.newest(image, label)):
            return None, {}
        halves = json.loads(self.part(image, "manifests", found[1]))["manifests"]
        half = next((m["digest"] for m in halves if m["platform"]["architecture"] == os.environ.get("ARCH", "amd64")), None)
        if not half:
            return found[0], {}
        config = json.loads(self.part(image, "manifests", half))["config"]["digest"]
        return found[0], json.loads(self.part(image, "blobs", config))["sources"]


def go_back(registry):
    """Where "latest" has to go back to. Only from an image that was taken back: another one is not touched. An image that has no good
    one left, or gives no answer, holds up none of the others."""
    move, stuck = [], []
    digest = lambda image, label: f"sha256:{hashlib.sha256(registry.ask(image, f'manifests/{label}')).hexdigest()}"
    for image in images("large"):
        if not (back := taken_back(image)):
            continue
        try:
            tags = set(registry.tags(image))
            if "latest" not in tags or (bad := digest(image, "latest")) not in {digest(image, label) for label in back & tags}:
                continue
            if found := registry.newest(image):
                move.append({"image": image, "label": found[0], "digest": found[1], "from": bad})
            else:
                stuck.append({"image": image, "why": "no good image is left that latest could go back to"})
        except (SystemExit, OSError, ValueError, LookupError) as e:
            stuck.append({"image": image, "why": " ".join(str(e).split())[:300]})
    return {"move": move, "stuck": stuck}


def recent(registry, image):
    """A night's versions say which small image a loaded one is built on. The signature shows that it is ours, not how old it is.
    Three, because a night or a push can have added one since the versions were written."""
    env = dict(re.findall(r"(?m)^(BASE|BASE_DIGEST)=(\S+)$", (ROOT / image / "image.env").read_text()))
    labels = registry.labels(env["BASE"])[:3]
    if env["BASE_DIGEST"] not in {f"sha256:{hashlib.sha256(registry.ask(env['BASE'], f'manifests/{label}')).hexdigest()}" for label in labels}:
        die(f"{env['BASE_DIGEST']} is none of the newest of cove-{env['BASE']} ({', '.join(labels)})")


def having(registry, since, name, version):
    """[(image, label)], and the images and labels that gave no answer. Each half of an image is looked at, since the two can differ.
    Eight are asked at a time: nearly all of it is waiting, most of that for the check of the signature."""
    base = name in images("slim") and f"{name}@sha256:{hashlib.sha256(registry.ask(name, f'manifests/{version}')).hexdigest()}"

    def has(image, label):
        """True, False, or why there is no answer"""
        try:
            digest = registry.newest(image, label)[1]
            records = []
            for half in json.loads(registry.part(image, "manifests", digest))["manifests"]:
                config = json.loads(registry.part(image, "manifests", half["digest"]))["config"]["digest"]
                records.append(json.loads(registry.part(image, "blobs", config))["sources"])
            # A loaded image's list names a package by "binary-package".
            return (image, label) == (name, version) or any(
                r.get("base") == base if base else any(version == e.get("version") and name in (e.get("name"), e.get("binary-package"), e.get("source-package"))
                                                       for e in (*r.get("downloads", []), *r.get("packages", []))) for r in records)
        except (SystemExit, OSError, ValueError, LookupError) as e:
            return f"{image} {label}: {' '.join(str(e).split())[:200]}"

    every = [*images("slim"), *images("large")]
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        asked = [(image, label) for image, labels in zip(every, pool.map(registry.labels, every)) for label in labels if label[:10] >= since]
        answers = list(zip(asked, pool.map(lambda one: has(*one), asked)))
    return [one for one, answer in answers if answer is True], [answer for _, answer in answers if isinstance(answer, str)]


def free_label(registry, side, today, first=1):
    """Above every label of the day, so the newest label is always on the newest image. A night has the day itself, .3, .5 and so on,
    a push .2, .4 and so on: the two can be at work at the same time, and neither sees yet what the other will take."""
    used = [order(label)[3:] or [1] for image in images(side) for label in registry.labels(image, versions=True) if label[:10] == today]
    highest = max((n for n, in used), default=0)
    number = next(n for n in range(first, highest + 3, 2) if n > highest)
    return today if number == 1 else f"{today}.{number}"


def versions_of(registry, image, label, record):
    """The versions file that this image names, or None for one that was made from a commit alone."""
    if not (wanted := record.get("versions_sha256")):
        return None
    try:
        layers = json.loads(registry.ask(image, f"manifests/versions-{label}"))["layers"]
        if [layer["digest"] for layer in layers] != [f"sha256:{wanted}"]:
            raise Gone(f"cove-{image}:versions-{label} is not the versions file that cove-{image}:{label} was made from")
        return registry.part(image, "blobs", f"sha256:{wanted}")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        raise Gone(f"cove-{image}:{label} was made from a versions file that is not in the registry (versions-{label})") from e


def knew(commit, side, label):
    """Did this commit know all that is taken back on this side from before that label? If not, what was made from it can have started from it."""
    done = subprocess.run(["git", "-C", ROOT, "show", f"{commit}:shared/night/taken-back.tsv"], check=False, capture_output=True, text=True)
    then = {r[1] for r in rows_of(done.stdout) if r[0] in images(side)} if done.returncode == 0 else set()
    return not {old for old in taken_back(*images(side)) if order(old) < order(label)} - then


def yesterday(registry, side):
    """The versions file of the newest night or push that is not taken back. All its images have the same label and the same file,
    so one image that is taken back is enough to pass over it, and so is a start from such a file: what was published after the
    bad one and before somebody took it back."""
    back = taken_back(*images(side))
    there = sorted({(tuple(order(label)), label, image) for image in images(side) for label in registry.labels(image) if label not in back}, reverse=True)
    for _, label, image in there:
        try:
            label, record = registry.record(image, label)
            if record.get("versions_sha256") and not knew(record["recipe_commit"], side, label):
                print(f"published: cove-{image}:{label} was made before one that it can have started from was taken back: passed over", file=sys.stderr)
                continue
            return versions_of(registry, image, label, record)
        except Gone as e:
            warn(f"{e}. The next newest image counts for what tonight starts from")
    return None


def rpm_list(registry, image, lock="packages.lock"):
    """The list of RPM packages that the newest one was made from: in its versions file, or else in its commit."""
    name, (label, record) = f"{image}/{lock}", registry.record(image)
    if data := versions_of(registry, image, label, record):
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
            if name in tar.getnames():
                return tar.extractfile(name).read()
    return subprocess.run(["git", "-C", ROOT, "show", f"{record['recipe_commit']}:{name}"], check=True, capture_output=True).stdout


def main():
    match sys.argv[1:]:
        case ["label", owner, ("slim" | "large") as side, ("1" | "2") as first]:
            print(free_label(Registry(owner), side, datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"), int(first)))
        case ["yesterday", owner, ("slim" | "large") as side, path]:
            if data := yesterday(Registry(owner), side):
                pathlib.Path(path).write_bytes(data)
        case ["bases", owner, path]:
            registry = Registry(owner)
            found = {image: registry.newest(base) for image, base in images("large").items()}
            if missing := [i for i, f in found.items() if not f]:
                die(f"no published image to build {', '.join(missing)} on")
            lists = pathlib.Path(f"{path}.lists")
            lists.mkdir()
            for image, base in images("large").items():
                try:
                    for lock, name in (("packages.lock", image), ("packages.arm64.lock", f"{image}.arm64")):
                        if (ROOT / base / lock).exists():
                            (lists / name).write_bytes(rpm_list(registry, base, lock))
                except Gone as e:
                    warn(f"{e}. So {image} is not renewed tonight")
                    del found[image]
            pathlib.Path(path).write_text("".join(f"{i} {f[1]}\n" for i, f in found.items()))
        case ["recent", owner, image] if image in images("large"):
            recent(Registry(owner), image)
        case ["with", owner, since, name, version] if LABEL.fullmatch(since) and "." not in since:
            keep = pathlib.Path(os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache") / "cove-images"
            with contextlib.suppress(OSError):
                keep.mkdir(parents=True, exist_ok=True)
            found, silent = having(Registry(owner, keep), since, name, version)
            print("".join(f"{image}\t{label}\t{name} {version}\n" for image, label in found), end="")
            if silent:
                die("no answer about these, look by hand:\n  " + "\n  ".join(silent))
        case ["latest", owner]:
            print(json.dumps(go_back(Registry(owner))))
        case ["record", owner, image, path]:
            pathlib.Path(path).write_text(json.dumps(Registry(owner).record(image)[1]))
        case _: sys.exit(__doc__)


if __name__ == "__main__":
    main()

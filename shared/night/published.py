#!/usr/bin/env python3
"""published.py: what is in the registry already, asked without a login. An image counts only with its signature checked.

Usage: published.py label <owner> slim|large              today's next date label, above all that these images have
       published.py yesterday <owner> slim|large <file>   the versions file of the newest of these images; no file if none has one
       published.py bases <owner> <file>                  "<loaded image> <digest>" each: the newest small image to build it on.
                                                          <file>.lists/<loaded image> is that small image's list of RPM packages
       published.py recent <owner> <loaded image>         stop unless it is built on one of the three newest of its small image
       published.py latest <owner>                        a JSON list of the loaded images whose "latest" is one that was taken back,
                                                          each with the label and digest it has to go back to
       published.py record <owner> <image> <file>         the record of the newest one: what is in it

The newest is the one with the newest date label that taken-back.tsv doesn't name. The signature must name that label too, so an older image can't pose as it.
COSIGN: the pinned program, as shared/large/fetch-base.sh gets it. Needs Python only besides.
"""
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


def taken_back(image):
    """The labels of this image that nobody should use any more."""
    rows = [line.split("\t") for line in (ROOT / "shared/night/taken-back.tsv").read_text().splitlines() if line and not line.startswith("#")]
    if bad := [r for r in rows if len(r) != 3 or not (ROOT / r[0] / "image.env").exists() or not LABEL.fullmatch(r[1]) or not r[2].strip()]:
        die(f"taken-back.tsv: not an image, a label and a reason: {bad[0]}")
    return {r[1] for r in rows if r[0] == image}


def order(label):
    return [int(n) for n in re.findall(r"\d+", label)]


class Registry:
    def __init__(self, owner):
        if not re.fullmatch(r"[A-Za-z0-9-]+", owner):
            die("not an owner's name")
        self.owner, self.tokens, self.following = owner.lower(), {}, None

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
        data = self.ask(image, f"{kind}/{digest}")
        if f"sha256:{hashlib.sha256(data).hexdigest()}" != digest:
            die(f"{digest} of {image} is not what its digest says")
        return data

    def signed(self, image, label, digest):
        flow = "publish-large" if images("large").keys() & {image} else "publish"
        with tempfile.TemporaryDirectory() as empty: # no login of the caller's
            done = subprocess.run([os.environ["COSIGN"], "verify", "--certificate-oidc-issuer", ISSUER, "--certificate-identity", SIGNER.format(self.owner, flow),
                                   "-a", f"name=cove-{image}", "-a", f"version={label}", f"ghcr.io/{self.owner}/cove-{image}@{digest}"],
                                  check=False, capture_output=True, env={**os.environ, "DOCKER_CONFIG": empty})
        return done.returncode == 0

    def newest(self, image):
        """(label, digest) of the newest one, or None when there is none. One without a good signature stops everything."""
        labels = self.labels(image)
        if not labels:
            return None
        digest = f"sha256:{hashlib.sha256(self.ask(image, f'manifests/{labels[0]}')).hexdigest()}"
        if not self.signed(image, labels[0], digest):
            die(f"cove-{image}:{labels[0]} ({digest}) is not signed by our workflow under that label")
        return labels[0], digest

    def record(self, image):
        """(label, record of its half for ARCH, amd64 unless set)"""
        if not (found := self.newest(image)):
            return None, {}
        halves = json.loads(self.part(image, "manifests", found[1]))["manifests"]
        half = next((m["digest"] for m in halves if m["platform"]["architecture"] == os.environ.get("ARCH", "amd64")), None)
        if not half:
            return found[0], {}
        config = json.loads(self.part(image, "manifests", half))["config"]["digest"]
        return found[0], json.loads(self.part(image, "blobs", config))["sources"]


def go_back(registry):
    """Where "latest" has to go back to. Only from an image that was taken back: another one is not touched."""
    out = []
    digest = lambda image, label: f"sha256:{hashlib.sha256(registry.ask(image, f'manifests/{label}')).hexdigest()}"
    for image in images("large"):
        if not (back := taken_back(image)):
            continue
        tags = set(registry.tags(image))
        if "latest" not in tags or digest(image, "latest") not in {digest(image, label) for label in back & tags}:
            continue
        if not (found := registry.newest(image)):
            die(f"{image}: no image is left that latest could go back to")
        out.append({"image": image, "label": found[0], "digest": found[1]})
    return out


def recent(registry, image):
    """A night's versions say which small image a loaded one is built on. The signature shows that it is ours, not how old it is.
    Three, because a night or a push can have added one since the versions were written."""
    env = dict(re.findall(r"(?m)^(BASE|BASE_DIGEST)=(\S+)$", (ROOT / image / "image.env").read_text()))
    labels = registry.labels(env["BASE"])[:3]
    if env["BASE_DIGEST"] not in {f"sha256:{hashlib.sha256(registry.ask(env['BASE'], f'manifests/{label}')).hexdigest()}" for label in labels}:
        die(f"{env['BASE_DIGEST']} is none of the newest of cove-{env['BASE']} ({', '.join(labels)})")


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


def yesterday(registry, side):
    """The versions file that the newest image names, whichever image that is. All images of a night have the same one."""
    for _, image in sorted(((order(labels[0]), image) for image in images(side) if (labels := registry.labels(image))), reverse=True):
        try:
            return versions_of(registry, image, *registry.record(image))
        except Gone as e:
            warn(f"{e}. The next newest image counts for what tonight starts from")
    return None


def rpm_list(registry, image):
    """The list of RPM packages that the newest one was made from: in its versions file, or else in its commit."""
    name, (label, record) = f"{image}/packages.lock", registry.record(image)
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
                if (ROOT / base / "packages.lock").exists():
                    try:
                        (lists / image).write_bytes(rpm_list(registry, base))
                    except Gone as e:
                        warn(f"{e}. So {image} is not renewed tonight")
                        del found[image]
            pathlib.Path(path).write_text("".join(f"{i} {f[1]}\n" for i, f in found.items()))
        case ["recent", owner, image] if image in images("large"):
            recent(Registry(owner), image)
        case ["latest", owner]:
            print(json.dumps(go_back(Registry(owner))))
        case ["record", owner, image, path]:
            pathlib.Path(path).write_text(json.dumps(Registry(owner).record(image)[1]))
        case _: sys.exit(__doc__)


if __name__ == "__main__":
    main()

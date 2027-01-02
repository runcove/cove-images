#!/usr/bin/env python3
"""pins.py: the versions of the coding agents and of the first-call programs, from the one folder that names them.

Usage: pins.py versions <pins>                      "<name> <version>" of each agent in the image
       pins.py signed <pins>                        has npm signed each of those, and do the makers' statements name our files?
       pins.py record <pins> <processor>            all of them for the image's record, as JSON
       pins.py installed <pins> <folder> <processor> did npm install exactly that in <folder>?
       pins.py file <pins> <name> <processor>       "<version> <address> <checksum>" of its file; "both" is the one file
                                                    of agent-browser that is the same for each processor type
       pins.py lock <pins>                          is each package of npm's lock file npm's own file of that name and version?
       pins.py fill <pins> <processor> <from> <to>  the first-call programs' files, with what the pins say put in

<pins> is ../../pins/agents: pins.json, and package.json for the three that come from npm. <processor> is x86_64 or
aarch64. Root reads the filled files as shell, so a value that is not of its expected form stops the build.
"""
import base64
import json
import pathlib
import re
import subprocess
import sys
import tempfile

VERSION = r"\d+(\.\d+)+"
FORMS = {
    "version": VERSION,
    "url": r"https://[A-Za-z0-9.-]+/[A-Za-z0-9._/@+-]+",
    "sha256": r"[0-9a-f]{64}",
    "sha512": r"[A-Za-z0-9+/]{86}==",
    "size": r"(about )?\d+ MB",
    "date": r"\d{1,2} [A-Z][a-z]+ 20\d\d",
}
NPM = {"codex": "@openai/codex", "gemini": "@google/gemini-cli", "pi": "@earendil-works/pi-coding-agent"}
HERE = ("goose", "agent-browser", "agent-desktop", "claude")  # in the image, besides npm's
PROCESSORS = ("x86_64", "aarch64")
BOTH = "both"  # where a program has a file besides, for each processor type: agent-browser's skills and licences
FILES = (*PROCESSORS, BOTH)
# Where each maker has its files, for x86_64 and aarch64. Behind some of them stands nothing but the checksum, which is in
# pins.json too: so that file can't say where a program comes from, only which version. Firefox has no file there.
GITHUB, NPMS, CDN = "https://github.com/", "https://registry.npmjs.org/", "https://cdn.playwright.dev/chrome-for-testing-public/"
ADDRESSES = {
    "goose": (GITHUB + "aaif-goose/goose/releases/download/v{}/goose-x86_64-unknown-linux-gnu.tar.bz2",
              GITHUB + "aaif-goose/goose/releases/download/v{}/goose-aarch64-unknown-linux-gnu.tar.bz2"),
    "agent-desktop": (GITHUB + "vercel-labs/agent-desktop/releases/download/v{}/agent-desktop-v{}-x86_64-unknown-linux-gnu.tar.gz",
                      GITHUB + "vercel-labs/agent-desktop/releases/download/v{}/agent-desktop-v{}-aarch64-unknown-linux-gnu.tar.gz"),
    "agent-browser": (*(f"{NPMS}@agent-browser/cli-linux-{p}-gnu/-/cli-linux-{p}-gnu-{{}}.tgz" for p in ("x64", "arm64")), NPMS + "agent-browser/-/agent-browser-{}.tgz"),
    "claude": ("https://downloads.claude.ai/claude-code-releases/{}/linux-x64/claude", "https://downloads.claude.ai/claude-code-releases/{}/linux-arm64/claude"),
    "chromium": (CDN + "{}/linux64/chrome-linux64.zip", CDN + "{}/linux-arm64/chrome-linux-arm64.zip"),
    "chromium-headless-shell": (CDN + "{}/linux64/chrome-headless-shell-linux64.zip", CDN + "{}/linux-arm64/chrome-headless-shell-linux-arm64.zip"),
    "crush": (GITHUB + "charmbracelet/crush/releases/download/v{}/crush_{}_Linux_x86_64.tar.gz", GITHUB + "charmbracelet/crush/releases/download/v{}/crush_{}_Linux_arm64.tar.gz"),
    "firefox": None,
    "junie": (GITHUB + "JetBrains/junie/releases/download/{}/junie-release-{}-linux-amd64.zip", GITHUB + "JetBrains/junie/releases/download/{}/junie-release-{}-linux-aarch64.zip"),
    "opencode": (GITHUB + "anomalyco/opencode/releases/download/v{}/opencode-linux-x64-baseline.tar.gz", GITHUB + "anomalyco/opencode/releases/download/v{}/opencode-linux-arm64.tar.gz"),
}


# npm's lock file: a package's folder, its version, and what its entry may say
NAME = r"(@[0-9A-Za-z][\w.-]*/)?(?!node_modules(/|$))[0-9A-Za-z][\w.-]*"
PATH = f"node_modules/{NAME}(/node_modules/{NAME})*"
RELEASE = r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?"
# One part of a version range. A word is no range: npm takes "latest" for a label, and "x.tgz" or "." for a file.
PART = r"(\^|~|[<>]=?|=)?v?(\*|[xX]|\d+(\.(\*|[xX]|\d+)){0,2}|\d+\.\d+\.\d+-[0-9A-Za-z.-]+)"
CODEX = ("linux-x64", "linux-arm64", "darwin-x64", "darwin-arm64", "win32-x64", "win32-arm64")
# npm's public keys (https://registry.npmjs.org/-/npm/v1/keys). It signed with the first until January 2025, and packages from before have
# only that signature. A new key has to be put here by a person.
KEYS = {
    "SHA256:jl3bwswu80PjjokCgh0o2w5c2U4LhQAE57gj9cz1kzA": "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE1Olb3zMAFFxXKHiIkQO5cJ3Yhl5i6UPp+IhuteBJbuHcA5UogKo0EWtlWwW6KSaKoTNEYL7JlCQiVnkhBktUgg==",
    "SHA256:DhQ8wR5APBvFHLF/+Tc+AYvPOdTpcIDqOhxsBHRwC7U": "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEY6Ya7W++7aUPzvMTrezH6Ycx3c+HOKYCcNGybJZSCJq/fd7Qa8uuAKtdIkUQtQiEKERhAmE5lMMJhP8OkDOa2g==",
}


def read(folder):
    """{program: {version, size, date, x86_64: {url, sha256}, aarch64: {...}, both: {...}}}, every value of its form."""
    pins = json.loads((pathlib.Path(folder) / "pins.json").read_text())
    for name, pin in pins.items():
        if "version" not in pin:
            sys.exit(f"pins.json: {name} has no version")
        parts = [(pin, {"version", "size", "date", *FILES})] + [(pin[p], {"url", "sha256", "sha512"}) for p in FILES if p in pin]
        for part, known in parts:
            for key, value in part.items():
                if key not in known or key not in FILES and not (isinstance(value, str) and re.fullmatch(FORMS[key], value)):
                    sys.exit(f"pins.json: {name}: {key} can't be {value!r}")
        if name not in ADDRESSES:
            sys.exit(f"pins.json: {name} has no address in pins.py")
        for p, address in zip(FILES, (*(ADDRESSES[name] or ()), None, None, None)):
            # The whole address, so that the version and the processor type in it are right too.
            if (pin.get(p, {}).get("url") or None) != (address and address.replace("{}", pin["version"])) or p in pin and len(pin[p]) != 2:
                sys.exit(f"pins.json: {name} {pin['version']}: for {p} it needs one checksum and its maker's own address, which pins.py has")
    return pins


def npm_files(pin):
    """{package: its part of the pin}: a pinned program's files that come from npm, each a package of its own."""
    return {pin[p]["url"].removeprefix(NPMS).partition("/-/")[0]: pin[p] for p in FILES if p in pin and "sha512" in pin[p]}


def statements(name, pin):
    """{file in signed/: [(what it has to name, the checksum in hex)]}: the makers' statements about a program's files. GitHub has one
    for all files of a release, npm one for each package."""
    if npm := npm_files(pin):
        return {f"{package.rpartition('/')[2]}.json": [(f"pkg:npm/{package.replace('@', '%40')}@{pin['version']}", base64.b64decode(part["sha512"]).hex())]
                for package, part in npm.items()}
    return {f"{name}.json": [(pin[p]["url"].rpartition("/")[2], pin[p]["sha256"]) for p in PROCESSORS]}


def versions(folder):
    pins, npm = read(folder), json.loads((pathlib.Path(folder) / "package.json").read_text())["dependencies"]
    if set(npm) != set(NPM.values()):
        sys.exit("package.json has other programs than pins.py")
    found = {n: npm[p] for n, p in NPM.items()} | {n: pins[n]["version"] for n in HERE}
    for name, version in found.items():
        if not re.fullmatch(VERSION, version):
            sys.exit(f"{name}: {version!r} is not one version")
    return found


def a_range(text):
    """"^1.2.3", ">=3.25.0 <4 || 5.x": versions of the package under that name, and nothing that says where it is."""
    if not isinstance(text, str) or len(text) > 200 or re.search(r"\.(tgz|tar|gz)$", text, re.I):
        return False
    words = [re.sub(r"([<>=~^]) +", r"\1", part).split(" ") for part in re.split(r" ?\|\| ?", text)]
    return all(re.fullmatch(PART, w, re.A) or w == "-" and len(part) == 3 and i == 1 for part in words for i, w in enumerate(part))


def words(value):
    """Text for people, such as a licence or an address for gifts: npm does nothing with it. One line, since logs show it."""
    if isinstance(value, dict):
        return all(words(k) and words(v) for k, v in value.items())
    return all(map(words, value)) if isinstance(value, list) else isinstance(value, str) and value.isprintable()


def names(value, good):
    return isinstance(value, dict) and all(re.fullmatch(NAME, k, re.A) and good(v) for k, v in value.items())


def platforms(value):
    return isinstance(value, list) and value != [] and all(isinstance(v, str) and re.fullmatch(r"!?[a-z0-9]+", v, re.A) for v in value)


def programs(value):
    """Files of the package itself, under a plain name: npm makes a link to each in node_modules/.bin."""
    return isinstance(value, dict) and all(re.fullmatch(r"[0-9A-Za-z][\w.-]*", k, re.A) and isinstance(v, str)
                                           and re.fullmatch(r"(\./)?[\w-][\w.-]*(/[\w-][\w.-]*)*", v, re.A) for k, v in value.items())


def yes(value):
    return value is True


# What an entry may say besides its version, address and checksum, and what may stand there
ENTRY = {
    "dependencies": lambda v: names(v, a_range), "optionalDependencies": lambda v: names(v, a_range), "peerDependencies": lambda v: names(v, a_range),
    "peerDependenciesMeta": lambda v: names(v, lambda meta: meta == {"optional": True} and meta["optional"] is True),
    "optional": yes, "peer": yes, "hasInstallScript": yes, "os": platforms, "cpu": platforms, "libc": platforms, "bin": programs,
    "engines": lambda v: isinstance(v, dict) and words(v), "license": lambda v: isinstance(v, str) and words(v), "funding": words,
    "deprecated": lambda v: isinstance(v, str) and words(v),
}


def lock(folder):
    """Each package is fetched from npm's own address for its name and version, with a SHA-512. This matters, as `npm audit signatures`
    asks the registry about a name and a version, and not about the file that was installed.

    What is not known here is refused: a package that lies inside another one (inBundle), a link, a bundle. npm installs these too,
    from wherever the lock file says. It also follows an address that one package gives for another one, whatever that one's own entry
    says. So each field's value has its form as well. What npm made of all this, installed() looks at."""
    folder = pathlib.Path(folder)
    asked, whole = (json.loads((folder / f).read_text()) for f in ("package.json", "package-lock.json"))
    if set(asked) != {"name", "private", "dependencies"}:
        sys.exit(f"package.json: only a name, private and dependencies, not {', '.join(sorted(asked))}")
    if set(asked["dependencies"]) != set(NPM.values()) or not all(isinstance(v, str) and re.fullmatch(RELEASE, v, re.A) for v in asked["dependencies"].values()):
        sys.exit("package.json: not one exact version for each of " + ", ".join(NPM.values()))
    packages = whole["packages"]
    if set(whole) != {"name", "lockfileVersion", "requires", "packages"} or whole["lockfileVersion"] != 3 \
            or packages.get("") != {k: asked[k] for k in ("name", "dependencies")}:
        sys.exit("package-lock.json: not one of version 3 for this package.json")
    codex = packages.get(f"node_modules/{NPM['codex']}", {}).get("version")
    for path, package in packages.items():
        if not path:
            continue
        name, version = path.rpartition("node_modules/")[2], str(package.get("version"))
        if not re.fullmatch(PATH, path, re.A) or not re.fullmatch(RELEASE, version, re.A):
            sys.exit(f"package-lock.json: {path} {version}: not a package's folder and a version")
        if more := set(package) - {"version", "resolved", "integrity", *ENTRY}:
            # Codex's program is published as versions of @openai/codex itself, one for each platform.
            own = next((p for p in CODEX if path == f"node_modules/{NPM['codex']}-{p}"), None)
            if more != {"name"} or not own or (package["name"], version) != (NPM["codex"], f"{codex}-{own}"):
                sys.exit(f"package-lock.json: {path} has what is not expected there: {', '.join(sorted(more))}")
            name = package["name"]
        for key, good in ENTRY.items():
            if key not in package:
                continue
            value = package[key]
            if key == "optionalDependencies" and path == f"node_modules/{NPM['codex']}":
                # The only other names: Codex's platforms, and just these.
                value = {k: v for k, v in value.items() if (k, v) not in {(f"{NPM['codex']}-{p}", f"npm:{NPM['codex']}@{codex}-{p}") for p in CODEX}}
            if not good(value):
                sys.exit(f"package-lock.json: {path}: {key} can't be {json.dumps(value)[:300]}")
        if taken := {k for k in NPM if k in package.get("bin", {}) and path != f"node_modules/{NPM[k]}"}:
            sys.exit(f"package-lock.json: {path} brings a program with the name of an agent: {', '.join(taken)}")
        url = f"{NPMS}{name}/-/{name.rpartition('/')[2]}-{version}.tgz"
        if package.get("resolved") != url or not re.fullmatch(f"sha512-{FORMS['sha512']}", str(package.get("integrity"))):
            sys.exit(f"package-lock.json: {path} is not {url} with a SHA-512")


def published(folder):
    """{name@version: checksum} of all that comes from npm: what the lock file names, and agent-browser's three. The lock file can have one
    version in several folders, and each of them has to have the checksum that is compared with npm's signature."""
    packages = json.loads((pathlib.Path(folder) / "package-lock.json").read_text())["packages"]
    browser = read(folder)["agent-browser"]
    found = {f"{package}@{browser['version']}": "sha512-" + part["sha512"] for package, part in npm_files(browser).items()}
    for path, p in packages.items():
        if path and found.setdefault(name := f"{p.get('name') or path.rpartition('node_modules/')[2]}@{p['version']}", p["integrity"]) != p["integrity"]:
            sys.exit(f"package-lock.json: {path}: {name} has two different checksums")
    return found


def signed(folder):
    """signed/npm.json has npm's signature for each: on its name, its version and the checksum that our own file has. And the statements
    that the makers signed name our files with these checksums. agent-desktop's and agent-browser's are signed for the branch main, and only
    these names say the version; goose's is signed for the version's tag. That they are signed, signatures.sh asks cosign."""
    lock(folder)
    folder = pathlib.Path(folder)
    signatures, want = json.loads((folder / "signed/npm.json").read_text()), published(folder)
    if set(signatures) != set(want):
        sys.exit(f"signed/npm.json: not the packages that the pins name: {', '.join(sorted(set(signatures) ^ set(want))[:9])}")
    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        for i, key in enumerate(KEYS.values()):
            (t / f"key{i}").write_text(f"-----BEGIN PUBLIC KEY-----\n{key}\n-----END PUBLIC KEY-----\n")
        for package, integrity in want.items():
            keyid, signature = signatures[package]
            if keyid not in KEYS:
                sys.exit(f"signed/npm.json: {package} is signed with a key that is not npm's, or that is not in pins.py yet")
            (t / "text").write_text(f"{package}:{integrity}")
            (t / "signature").write_bytes(base64.b64decode(signature))
            if subprocess.run(["openssl", "dgst", "-sha256", "-verify", t / f"key{list(KEYS).index(keyid)}", "-signature", t / "signature", t / "text"],
                              check=False, capture_output=True).returncode:
                sys.exit(f"signed/npm.json: npm did not sign {package} with {integrity}")
    for name in ("goose", "agent-desktop", "agent-browser"):
        for file_, named in statements(name, read(folder)[name]).items():
            payload = json.loads((folder / "signed" / file_).read_text())["dsseEnvelope"]["payload"]
            says = {(s.get("name"), d) for s in json.loads(base64.b64decode(payload))["subject"] for d in s["digest"].values()}
            for file_name, checksum in named:
                if (file_name, checksum) not in says:
                    sys.exit(f"signed/{file_}: says nothing of {file_name} with our checksum")
    return len(want)


def installed(folder, where, processor):
    """After npm ci: what npm wrote down about the packages it put into <where>/node_modules is what our lock file says, entry by entry.
    None is there that we don't name, and only those for other platforms are missing. The folders are looked at too, and their names."""
    ours = json.loads((pathlib.Path(folder) / "package-lock.json").read_text())["packages"]
    where = pathlib.Path(where)
    has = json.loads((where / "node_modules/.package-lock.json").read_text())["packages"]
    here = {"os": "linux", "cpu": {"x86_64": "x64", "aarch64": "arm64"}[processor], "libc": "glibc"}
    def elsewhere(package):
        return package.get("optional") is True and any(
            f"!{mine}" in package[k] or mine not in package[k] and not all(v[0] == "!" for v in package[k]) for k, mine in here.items() if k in package)
    wrong = [f"{p} is not in our lock file" for p in has if p not in ours or not p]
    wrong += [f"{p} is missing" for p, package in ours.items() if p and p not in has and not elsewhere(package)]
    for path in has.keys() & ours.keys():
        if has[path] != ours[path]:
            wrong.append(f"{path} is {has[path].get('version')} from {has[path].get('resolved')}, not as in our lock file")
    found = set()
    for modules in [d for d in where.rglob("node_modules") if d.is_dir()]:
        for d in modules.iterdir():
            if d.name not in (".bin", ".package-lock.json"):
                found |= {str(x.relative_to(where)) for x in (d.iterdir() if d.name.startswith("@") else [d])}
    wrong += [f"the folder {p} is {'missing' if p in has else 'nowhere in the list'}" for p in found ^ set(has)]
    for path in found & has.keys() & ours.keys():
        manifest = where / path / "package.json"
        says = json.loads(manifest.read_text()) if manifest.is_file() else {}
        if (where / path).is_symlink() or (says.get("name"), says.get("version")) != (ours[path].get("name") or path.rpartition("node_modules/")[2], ours[path]["version"]):
            wrong.append(f"{path} holds {says.get('name')} {says.get('version')}")
    for program, package in NPM.items():
        if not (where / "node_modules/.bin" / program).resolve().is_relative_to((where / "node_modules" / package).resolve()):
            wrong.append(f"node_modules/.bin/{program} leads out of {package}")
    if wrong:
        sys.exit("npm installed something else than our lock file says:\n" + "\n".join(sorted(wrong)[:20]))
    return len(has)


def file(folder, name, processor):
    pin = read(folder)[name]
    part = pin[processor]
    return pin["version"], part["url"], part.get("sha256") or part["sha512"]


def record(folder, processor):
    """What went into the image, and what its first-call commands fetch. Firefox isn't here: it takes the current one."""
    found, packages = [], json.loads((pathlib.Path(folder) / "package-lock.json").read_text())["packages"]
    for name, version in versions(folder).items():
        if name in NPM:
            package = packages[f"node_modules/{NPM[name]}"]
            found.append({"name": name, "version": version, "url": package["resolved"], "sha512": package["integrity"].removeprefix("sha512-")})
    pins = read(folder)
    found += [{"name": n, "version": p["version"], **p[processor]} for n, p in pins.items() if processor in p]
    return found + [{"name": f"{n}'s skills", "version": p["version"], **p[BOTH]} for n, p in pins.items() if BOTH in p]


def filled(folder, processor, texts):
    """{name: text} of the first-call files. For arm64, <from>/arm64/<name>.env ends the file: what differs there and is no pin."""
    pins, out = read(folder), {}
    for path in sorted(pathlib.Path(texts).glob("*.env")):
        pin = pins.get(path.stem) or sys.exit(f"pins.json has no {path.stem}")
        own = path.parent / "arm64" / path.name
        text = path.read_text() + (own.read_text() if processor == "aarch64" and own.exists() else "")
        values = {k.upper(): v for k, v in (pin | pin.get(processor, {})).items() if isinstance(v, str)}
        # @DIR@ is first-call's own: the folder that the program is in, known only when it runs.
        text = re.sub(r"@([A-Z0-9]+)@", lambda m: values.get(m[1], m[0]), text)
        if left := set(re.findall(r"@[A-Z0-9]+@", text)) - {"@DIR@"}:
            sys.exit(f"{path.name}: pins.json says nothing for {', '.join(sorted(left))}")
        out[path.name] = text
    return out


def main():
    match sys.argv[1:]:
        case ["versions", folder]:
            print("".join(f"{n} {v}\n" for n, v in versions(folder).items()), end="")
        case ["record", folder, ("x86_64" | "aarch64") as processor]:
            print(json.dumps(record(folder, processor)))
        case ["lock", folder]:
            lock(folder)
        case ["signed", folder]:
            print(f"npm signed all {signed(folder)} packages that the pins name")
        case ["installed", folder, where, processor]:
            print(f"npm installed {installed(folder, where, processor)} packages, each as in the lock file")
        case ["file", folder, name, ("x86_64" | "aarch64" | "both") as processor]:
            print(*file(folder, name, processor))
        case ["fill", folder, ("x86_64" | "aarch64") as processor, texts, to]:
            for name, text in filled(folder, processor, texts).items():
                (pathlib.Path(to) / name).write_text(text)
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()

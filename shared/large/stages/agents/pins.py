#!/usr/bin/env python3
"""pins.py: the versions of the coding agents and of the first-call programs, from the one folder that names them.

Usage: pins.py versions <pins>                      "<name> <version>" of each agent in the image
       pins.py record <pins> <processor>            all of them for the image's record, as JSON
       pins.py file <pins> <name> <processor>       "<version> <address> <checksum>" of its file
       pins.py lock <pins>                          is each package of npm's lock file npm's own file of that name and version?
       pins.py fill <pins> <processor> <from> <to>  the first-call programs' files, with what the pins say put in

<pins> is ../../pins/agents: pins.json, and package.json for the three that come from npm. <processor> is x86_64 or
aarch64. Root reads the filled files as shell, so a value that is not of its expected form stops the build.
"""
import json
import pathlib
import re
import sys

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
# Where each maker has its files, for x86_64 and aarch64. Behind some of them stands nothing but the checksum, which is in
# pins.json too: so that file can't say where a program comes from, only which version. Firefox has no file there.
GITHUB, NPMS, CDN = "https://github.com/", "https://registry.npmjs.org/", "https://cdn.playwright.dev/chrome-for-testing-public/"
ADDRESSES = {
    "goose": (GITHUB + "aaif-goose/goose/releases/download/v{}/goose-x86_64-unknown-linux-gnu.tar.bz2",
              GITHUB + "aaif-goose/goose/releases/download/v{}/goose-aarch64-unknown-linux-gnu.tar.bz2"),
    "agent-desktop": (GITHUB + "vercel-labs/agent-desktop/releases/download/v{}/agent-desktop-v{}-x86_64-unknown-linux-gnu.tar.gz",
                      GITHUB + "vercel-labs/agent-desktop/releases/download/v{}/agent-desktop-v{}-aarch64-unknown-linux-gnu.tar.gz"),
    "agent-browser": (NPMS + "agent-browser/-/agent-browser-{}.tgz",) * 2,
    "claude": ("https://downloads.claude.ai/claude-code-releases/{}/linux-x64/claude", "https://downloads.claude.ai/claude-code-releases/{}/linux-arm64/claude"),
    "chromium": (CDN + "{}/linux64/chrome-linux64.zip", CDN + "{}/linux-arm64/chrome-linux-arm64.zip"),
    "chromium-headless-shell": (CDN + "{}/linux64/chrome-headless-shell-linux64.zip", CDN + "{}/linux-arm64/chrome-headless-shell-linux-arm64.zip"),
    "crush": (GITHUB + "charmbracelet/crush/releases/download/v{}/crush_{}_Linux_x86_64.tar.gz", GITHUB + "charmbracelet/crush/releases/download/v{}/crush_{}_Linux_arm64.tar.gz"),
    "firefox": None,
    "junie": (GITHUB + "JetBrains/junie/releases/download/{}/junie-release-{}-linux-amd64.zip", GITHUB + "JetBrains/junie/releases/download/{}/junie-release-{}-linux-aarch64.zip"),
    "opencode": (GITHUB + "anomalyco/opencode/releases/download/v{}/opencode-linux-x64-baseline.tar.gz", GITHUB + "anomalyco/opencode/releases/download/v{}/opencode-linux-arm64.tar.gz"),
}


# npm's lock file: a package's folder, its version, and what its entry may say
PATH = r"node_modules/(@[\w-][\w.-]*/)?[\w-][\w.-]*(/node_modules/(@[\w-][\w.-]*/)?[\w-][\w.-]*)*"
RELEASE = r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?"
ENTRY = {"version", "resolved", "integrity", "license", "engines", "dependencies", "optional", "cpu", "os", "libc", "bin", "funding", "peer", "peerDependencies",
         "peerDependenciesMeta", "hasInstallScript", "optionalDependencies", "deprecated"}
CODEX = ("linux-x64", "linux-arm64", "darwin-x64", "darwin-arm64", "win32-x64", "win32-arm64")


def read(folder):
    """{program: {version, size, date, x86_64: {url, sha256}, aarch64: {...}}}, every value of its form."""
    pins = json.loads((pathlib.Path(folder) / "pins.json").read_text())
    for name, pin in pins.items():
        if "version" not in pin:
            sys.exit(f"pins.json: {name} has no version")
        parts = [(pin, {"version", "size", "date", *PROCESSORS})] + [(pin[p], {"url", "sha256", "sha512"}) for p in PROCESSORS if p in pin]
        for part, known in parts:
            for key, value in part.items():
                if key not in known or key not in PROCESSORS and not (isinstance(value, str) and re.fullmatch(FORMS[key], value)):
                    sys.exit(f"pins.json: {name}: {key} can't be {value!r}")
        if name not in ADDRESSES:
            sys.exit(f"pins.json: {name} has no address in pins.py")
        for p, address in zip(PROCESSORS, ADDRESSES[name] or (None, None), strict=True):
            # The whole address, so that the version and the processor type in it are right too.
            if (pin.get(p, {}).get("url") or None) != (address and address.replace("{}", pin["version"])) or p in pin and len(pin[p]) != 2:
                sys.exit(f"pins.json: {name} {pin['version']}: for {p} it needs one checksum and its maker's own address, which pins.py has")
    return pins


def versions(folder):
    pins, npm = read(folder), json.loads((pathlib.Path(folder) / "package.json").read_text())["dependencies"]
    if set(npm) != set(NPM.values()):
        sys.exit("package.json has other programs than pins.py")
    found = {n: npm[p] for n, p in NPM.items()} | {n: pins[n]["version"] for n in HERE}
    for name, version in found.items():
        if not re.fullmatch(VERSION, version):
            sys.exit(f"{name}: {version!r} is not one version")
    return found


def lock(folder):
    """Each package is fetched from npm's own address for its name and version, with a SHA-512. This matters, as `npm audit signatures`
    asks the registry about a name and a version, and not about the file that was installed.

    What is not known here is refused: a package that lies inside another one (inBundle), a link, a bundle. npm installs these too,
    from wherever the lock file says."""
    folder = pathlib.Path(folder)
    asked, whole = (json.loads((folder / f).read_text()) for f in ("package.json", "package-lock.json"))
    if set(asked) != {"name", "private", "dependencies"}:
        sys.exit(f"package.json: only a name, private and dependencies, not {', '.join(sorted(asked))}")
    packages = whole["packages"]
    if set(whole) != {"name", "lockfileVersion", "requires", "packages"} or whole["lockfileVersion"] != 3 \
            or packages.get("") != {k: asked[k] for k in ("name", "dependencies")}:
        sys.exit("package-lock.json: not one of version 3 for this package.json")
    codex = packages.get(f"node_modules/{NPM['codex']}", {}).get("version")
    for path, package in packages.items():
        if not path:
            continue
        name, version = path.rpartition("node_modules/")[2], package.get("version", "")
        if not re.fullmatch(PATH, path, re.A) or not re.fullmatch(RELEASE, version, re.A):
            sys.exit(f"package-lock.json: {path} {version}: not a package's folder and a version")
        if more := set(package) - ENTRY:
            # Codex's program is published as versions of @openai/codex itself, one for each platform.
            own = next((p for p in CODEX if path == f"node_modules/{NPM['codex']}-{p}"), None)
            if more != {"name"} or not own or (package["name"], version) != (NPM["codex"], f"{codex}-{own}"):
                sys.exit(f"package-lock.json: {path} has what is not expected there: {', '.join(sorted(more))}")
            name = package["name"]
        url = f"{NPMS}{name}/-/{name.rpartition('/')[2]}-{version}.tgz"
        if package.get("resolved") != url or not re.fullmatch(f"sha512-{FORMS['sha512']}", package.get("integrity", "")):
            sys.exit(f"package-lock.json: {path} is not {url} with a SHA-512")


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
    return found + [{"name": n, "version": p["version"], **p[processor]} for n, p in read(folder).items() if processor in p]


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
        case ["file", folder, name, ("x86_64" | "aarch64") as processor]:
            print(*file(folder, name, processor))
        case ["fill", folder, ("x86_64" | "aarch64") as processor, texts, to]:
            for name, text in filled(folder, processor, texts).items():
                (pathlib.Path(to) / name).write_text(text)
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()

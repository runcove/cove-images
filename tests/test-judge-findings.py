#!/usr/bin/env python3
"""test-judge-findings.py: only findings inside a package's own unchanged files are left out, and nothing else."""
import hashlib
import importlib.util
import pathlib
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("judge", HERE.parent / ".github/large/judge-findings.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def finding(*paths, kind="go-module", severity="High", state="fixed"):
    return {"vulnerability": {"id": "X", "severity": severity, "fix": {"state": state, "versions": ["2"]}},
            "artifact": {"name": "lib", "version": "1", "type": kind, "locations": [{"path": path} for path in paths]}}


with tempfile.TemporaryDirectory() as t:
    tree = pathlib.Path(t)
    (tree / "usr/bin").mkdir(parents=True)
    (tree / "bin").symlink_to("usr/bin")
    (tree / "var/lib/dpkg/info").mkdir(parents=True)
    for name in ("same", "changed", "added", "merged", "removed"):
        (tree / "usr/bin" / name).write_text(name)
    (tree / "usr/bin/link").symlink_to("added")
    md5 = {name: hashlib.md5(name.encode()).hexdigest() for name in ("same", "changed", "merged", "removed", "link")}
    (tree / "usr/bin/changed").write_text("something else")
    (tree / "var/lib/dpkg/status").write_text(
        "Package: one\nStatus: install ok installed\nArchitecture: amd64\n\n"
        "Package: two\nStatus: install ok installed\nArchitecture: amd64\n\n"
        "Package: gone\nStatus: deinstall ok config-files\nArchitecture: amd64\n")
    info = tree / "var/lib/dpkg/info"
    (info / "one.md5sums").write_text("".join(f"{md5[n]}  usr/bin/{n}\n" for n in ("same", "changed", "link")))
    (info / "two:amd64.md5sums").write_text(f"{md5['merged']}  bin/merged\n")
    (info / "gone.md5sums").write_text(f"{md5['removed']}  usr/bin/removed\n")

    def counts(match):
        count, out = module.judge(tree, {"distro": {"name": "debian"}, "matches": [match]})
        assert len(count) + len(out) <= 1
        return "counts" if count else "left out" if out else "no matter"

    for what, match, want in (
            ("a package's unchanged file", finding("/usr/bin/same"), "left out"),
            ("the same under the merged folder's other name", finding("/bin/same"), "left out"),
            ("a file its package lists under the other name", finding("/usr/bin/merged"), "left out"),
            ("a package's file that was changed", finding("/usr/bin/changed"), "counts"),
            ("a file we added in the same folder", finding("/usr/bin/added"), "counts"),
            ("a package's file replaced by a link to ours", finding("/usr/bin/link"), "counts"),
            ("a file of a package that is not installed", finding("/usr/bin/removed"), "counts"),
            ("one library in a package's file and in ours", finding("/usr/bin/same", "/usr/bin/added"), "counts"),
            ("a finding without a place", finding(), "counts"),
            ("a file that is not there", finding("/usr/bin/none"), "counts"),
            ("the package itself", finding("/usr/bin/same", kind="deb"), "counts"),
            ("the package itself, critical", finding("/var/lib/dpkg/status", kind="deb", severity="Critical"), "counts"),
            ("a package without a fix", finding("/var/lib/dpkg/status", kind="deb", state="not-fixed"), "no matter"),
            ("a medium one", finding("/usr/bin/added", severity="Medium"), "no matter")):
        got = counts(match)
        assert got == want, f"{what}: {got}, not {want}"
    for report in ({"matches": []}, {"distro": {"name": ""}, "matches": []}, {"distro": {"name": "debian"}}):
        try:
            module.judge(tree, report)
        except SystemExit:
            continue
        raise AssertionError(f"accepted: {report}")
print("test-judge-findings: PASS")

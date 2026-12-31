#!/usr/bin/env python3
"""The workflows know every image, and no job has more rights than it needs. Needs PyYAML and bash."""
import copy
import json
import os
import pathlib
import re
import subprocess
import tempfile
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
FLOWS = {n: yaml.safe_load((ROOT / f".github/workflows/{n}.yml").read_text()) for n in ("build", "build-large", "publish", "publish-large")}
# Without the large images (BASE), which build.yml and publish.yml do not make.
FOLDERS = sorted(p.parent.name for p in ROOT.glob("*/image.env") if not re.search("^BASE=", p.read_text(), re.M))
LARGE = sorted(p.parent.name for p in ROOT.glob("*/image.env") if p.parent.name not in FOLDERS)
LAST = ("publish", "sign", "label")


def wrong(folders, publish):
    """What is missing or too much in publish.yml for these images."""
    out, jobs = [], publish["jobs"]
    if (listed := sorted(publish["env"]["IMAGES"].split())) != folders:
        out.append(f"IMAGES is {listed}")
    builds = {f"build-{f}" for f in folders}
    if (there := {j for j in jobs if j.startswith("build-")}) != builds:
        out.append(f"build jobs: {sorted(there)}")
    for f in folders:
        if (job := jobs.get(f"build-{f}")) and job != {
                "needs": "images", "if": f"contains(fromJSON(needs.images.outputs.images), '{f}')",
                "uses": "./.github/workflows/build.yml", "with": {"image": f}, "permissions": {"contents": "read"}}:
            out.append(f"build-{f} is not like the others")
    for name, before in (("ready", ["images"]), *((name, ["ready", *LAST[:n]]) for n, name in enumerate(LAST))):
        if set(jobs[name]["needs"]) != {*before, *builds}:
            out.append(f"{name} waits for {jobs[name]['needs']}")
    return out


class Workflows(unittest.TestCase):
    def test_every_image_has_its_place(self):
        self.assertGreater(len(FOLDERS), 1)
        self.assertEqual(wrong(FOLDERS, FLOWS["publish"]), [])

    def test_a_missing_place_is_found(self):
        new = sorted([*FOLDERS, "x-1"])
        self.assertEqual(len(wrong(new, FLOWS["publish"])), 3 + len(LAST))
        listed = copy.deepcopy(FLOWS["publish"])
        listed["env"]["IMAGES"] += " x-1"
        self.assertTrue(any(w.startswith("build jobs") for w in wrong(new, listed)))
        for f in FOLDERS:
            for change in (lambda j, b: j.pop(b), lambda j, b: j[b]["with"].update(image="x-1"), lambda j, b: j[b].update(permissions="write-all"),
                           lambda j, b: j["sign"]["needs"].remove(b)):
                flow = copy.deepcopy(FLOWS["publish"])
                change(flow["jobs"], f"build-{f}")
                self.assertNotEqual(wrong(FOLDERS, flow), [])

    def test_every_image_has_its_lists_and_texts(self):
        readme = (ROOT / "README.md").read_text()
        for f in FOLDERS:
            # RPM packages don't say what is built into them.
            for name in ("packages.tsv", *(() if (ROOT / f / "packages.lock").exists() else ("built-in-sources.tsv",))):
                self.assertTrue((ROOT / "licences" / f / name).is_file(), f"licences/{f}/{name}")
            self.assertIn(f"\n### `cove-{f}`\n", readme)
            env = dict(re.findall(r'^(IMAGE_\w+)="?(.*?)"?$', (ROOT / f / "image.env").read_text(), re.M))
            self.assertEqual(env["IMAGE_NAME"], f)
            self.assertTrue(env["IMAGE_DESCRIPTION"] and env["IMAGE_LICENCES"] and env["IMAGE_SOURCE"])

    def test_rights(self):
        for name, flow in FLOWS.items():
            self.assertEqual(flow["permissions"], {}, name)
        write = {"ready": {}, "publish": {"packages": "write"}, "sign": {"id-token": "write", "packages": "write"}, "label": {"packages": "write"}}
        for name, job in FLOWS["publish"]["jobs"].items():
            self.assertEqual(job["permissions"], write.get(name, {"contents": "read"}), name)
        for name, job in FLOWS["build-large"]["jobs"].items():
            self.assertEqual(job["permissions"], {"contents": "read"}, name)
        for name, job in FLOWS["build"]["jobs"].items():
            self.assertEqual(job["permissions"], {} if name == "image" else {"contents": "read"}, name)

    def test_the_large_images(self):
        flow = FLOWS["build-large"]
        # A pull request, a person, or publish-large.yml. Only for the last one the image is kept.
        self.assertEqual(set(flow[True]), {"pull_request", "workflow_dispatch", "workflow_call"})
        for step in flow["jobs"]["build"]["steps"]:
            if "upload-artifact" in step.get("uses", "") or step.get("id") == "result":
                self.assertEqual(step["if"], "github.event_name == 'push'")
        self.assertEqual(flow[True]["workflow_dispatch"]["inputs"]["image"]["options"], LARGE)
        text = (ROOT / ".github/workflows/build-large.yml").read_text()
        for word in ("secrets.", "github.token", "docker push", "podman push", "actions/cache"):
            self.assertNotIn(word, text)
        for name, job in flow["jobs"].items():
            self.assertIn("timeout-minutes", job, name)
        self.assertIn("changed.sh --large", flow["jobs"]["images"]["steps"][-1]["run"])
        steps = flow["jobs"]["build"]["steps"]
        self.assertTrue(all("timeout-minutes" in s for s in steps if "run" in s))
        # The room is looked at after the clean-up and before the first download, and too little of it ends the job.
        first = next(s["run"] for s in steps if "run" in s)
        self.assertLess(first.index("sudo rm -rf"), first.index("free="))
        self.assertLess(first.index("free="), first.index("pip"))
        # Room is made only where there is too little, on either disk.
        make = re.search(r"avail\(\).*?\nfi\n", first, re.S)[0]
        for state, top, cleaned in ((45, 15, False), (44, 90, True), (90, 14, True)):
            done = subprocess.run(["bash", "-ec", f"df() {{ [ $1 != -h ] || return 0; echo ' Avail'; [ $3 = / ] && echo ' {top}G' || echo ' {state}G'; }}; sudo() {{ echo cleaned; }}; {make}"],
                                  check=True, capture_output=True, text=True, env={"PATH": os.environ["PATH"], "STATE": "/state"})
            self.assertEqual("cleaned" in done.stdout, cleaned, (state, top))
        check = "\n".join(l for l in first.splitlines() if l.startswith(("free=", '[ "$free"')))
        for room, code in ((29, 1), (30, 0)):
            done = subprocess.run(["bash", "-ec", f"df() {{ echo ' Avail'; echo ' {room}G'; }}; {check}"], check=False,
                                  capture_output=True, env={"PATH": os.environ["PATH"], "STATE": "/"})
            self.assertEqual(done.returncode, code, room)

    def test_the_disk_is_searched_before_the_image_leaves_the_machine(self):
        for name in ("build", "build-large"):
            build = FLOWS[name]["jobs"]["build"]
            steps, words = build["steps"], {"$BUILD_CONTAINER", "$(hostname)", "$RUNNER_TEMP", "$STATE"}
            [at] = [n for n, s in enumerate(steps) if "disk-check.py" in s.get("run", "")]
            self.assertFalse({"if", "continue-on-error"} & set(steps[at]), name)
            self.assertEqual(set(re.findall(r'--trace "(.+?)"(?= )', steps[at]["run"])), words, name)
            self.assertRegex(steps[at]["run"], r"/image/golden\.raw\s*$")
            self.assertGreater(at, max(n for n, s in enumerate(steps) if s.get("name") in ("Build", "Start test", "Checks in a VM")), name)
            leaves = [n for n, s in enumerate(steps) if "upload-artifact" in s.get("uses", "") or "cache/save" in s.get("uses", "") or s.get("id") == "result"]
            self.assertTrue(leaves and at < min(leaves), name)
        self.assertIn(f"--hostname {FLOWS['build-large']['jobs']['build']['env']['BUILD_CONTAINER']} ", (ROOT / "shared/large/layer.sh").read_text())

    def test_only_a_push_to_main_publishes(self):
        self.assertEqual(FLOWS["publish"][True], {"push": {"branches": ["main"]}})  # YAML 1.1 reads "on" as true
        for name in LAST:
            job = FLOWS["publish"]["jobs"][name]
            self.assertEqual(job["if"].split(" && "), [
                "!cancelled()", "needs.ready.result == 'success'", "needs.ready.outputs.images != '[]'",
                *(f"needs.{before}.result == 'success'" for before in LAST[:LAST.index(name)]), "vars.PUBLISH_AND_SIGN == 'yes'",
                "github.event_name == 'push'", "github.ref == 'refs/heads/main'", "!github.event.repository.private"], name)
            # Nothing of the repository runs in a job that may write, and each looks at the name first.
            self.assertFalse([s for s in job["steps"] if "actions/checkout" in s.get("uses", "")], name)
            run = next(s["run"] for s in job["steps"] if "run" in s)
            for folder, code in (*((f, 0) for f in FOLDERS), ("x-1", 1), ("", 1), (" ".join(FOLDERS), 1)):
                done = subprocess.run(["bash", "-ec", run.splitlines()[0]], check=False,
                                      env={"PATH": os.environ["PATH"], "FOLDER": folder, "IMAGES": FLOWS["publish"]["env"]["IMAGES"]})
                self.assertEqual(done.returncode, code, (name, folder))

    def test_only_built_images_go_on(self):
        for flow in (FLOWS["publish"], FLOWS["publish-large"]):
            jobs, all_images = flow["jobs"], flow["env"]["IMAGES"].split()
            self.assertEqual(jobs["ready"]["if"], "${{ !cancelled() && needs.images.result == 'success' }}")
            for name in LAST:
                self.assertEqual(jobs[name]["strategy"]["matrix"], {"image": "${{ fromJSON(needs.ready.outputs.images) }}"})
            a, b, c = all_images[:3]
            for wanted, results, good in (
                    ([a, b, c], {a: "success", b: "failure", c: "success"}, [a, c]), ([a, b], {a: "cancelled", b: "success"}, [b]),
                    ([a], {a: "skipped"}, []), ([a, b], {a: "success"}, [a]), ([], {}, []),
                    # A build that nobody asked for does not go on either.
                    ([a], {a: "success", b: "success"}, [a])):
                needs = {"images": {"result": "success", "outputs": {"images": json.dumps(wanted)}},
                         **{f"build-{i}": {"result": r, "outputs": {}} for i, r in results.items()}}
                with tempfile.NamedTemporaryFile("r") as out:
                    run = ["bash", "-eo", "pipefail", "-c", jobs["ready"]["steps"][0]["run"]]
                    subprocess.run(run, check=True, capture_output=True,
                                   env={"PATH": os.environ["PATH"], "NEEDS": json.dumps(needs), "GITHUB_OUTPUT": out.name})
                    self.assertEqual(json.loads(out.read().removeprefix("images=")), good, results)

    def test_the_large_ones_are_published_the_same_way(self):
        """publish-large.yml is publish.yml with the large images, their switch and their signer, and nothing else."""
        def text(name):
            lines = (ROOT / f".github/workflows/{name}.yml").read_text()
            return lines[lines.index("\non:\n"):]
        same = text("publish")
        # An image without a large version is left out: its job, its places in `needs` and in IMAGES.
        for image in sorted(set(FOLDERS) - {name.replace("-loaded", "-slim") for name in LARGE}):
            for gone in (rf"  build-{image}:\n(?:    .*\n)+\n", rf"      - build-{image}\n", rf"(?<=[ ]){image} "):
                same, count = re.subn(gone, "", same)
                self.assertTrue(count, (image, gone))
        for old, new in (("-slim", "-loaded"), ("PUBLISH_AND_SIGN", "PUBLISH_LARGE"), ("/build.yml", "/build-large.yml"), ("/publish.yml@", "/publish-large.yml@"),
                         ("group: publish\n", "group: publish-large\n"), ("changed.sh --published", "changed.sh --large --published"),
                         ("Which images changed\n", "Which large images changed\n    if: vars.PUBLISH_LARGE == 'yes'\n"),
                         ("timeout-minutes: 30\n", "timeout-minutes: 60\n")):
            self.assertIn(old, same)
            same = same.replace(old, new)
        self.assertEqual(text("publish-large"), same)
        self.assertEqual(sorted(FLOWS["publish-large"]["env"]["IMAGES"].split()), LARGE)

    def test_the_two_required_checks(self):
        jobs = FLOWS["build"]["jobs"]
        for name, title in (("checks", "Scripts, workflows and names"), ("image", "Build, start and scan the image")):
            self.assertEqual(jobs[name]["name"], title)
            self.assertNotIn("strategy", jobs[name])
        self.assertNotIn("if", jobs["checks"])
        self.assertEqual((jobs["image"]["if"], jobs["image"]["needs"]), ("always()", ["checks", "images", "build"]))
        run = jobs["image"]["steps"][0]["run"]
        for checks, images, wanted, build, good in (
                ("success", "success", '["a"]', "success", True), ("success", "success", "[]", "skipped", True),
                ("success", "success", '["a"]', "failure", False), ("success", "success", '["a"]', "cancelled", False),
                ("success", "success", '["a"]', "skipped", False), ("failure", "success", "[]", "skipped", False),
                ("failure", "success", '["a"]', "skipped", False), ("success", "failure", "", "skipped", False)):
            done = subprocess.run(["bash", "-eo", "pipefail", "-c", run], check=False, capture_output=True, env={
                "PATH": os.environ["PATH"], "CHECKS": checks, "LIST": images, "IMAGES": wanted, "BUILD": build})
            self.assertEqual(done.returncode == 0, good, (checks, images, wanted, build))


if __name__ == "__main__":
    unittest.main()

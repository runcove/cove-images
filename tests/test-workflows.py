#!/usr/bin/env python3
"""The workflows know every image, and no job has more rights than it needs. Needs PyYAML and bash."""
import copy
import datetime
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
FLOWS = {n: yaml.safe_load((ROOT / f".github/workflows/{n}.yml").read_text()) for n in ("build", "build-large", "publish", "publish-large", "take-back")}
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
                "needs": ["images", "versions"], "if": "!cancelled() && needs.images.result == 'success' && "
                "contains(fromJSON('[\"success\", \"skipped\"]'), needs.versions.result) && " f"contains(fromJSON(needs.images.outputs.images), '{f}')",
                "uses": "./.github/workflows/build.yml", "permissions": {"contents": "read"}, "with": {
                    "image": f, "versions": "${{ needs.versions.outputs.sha256 }}",
                    "compare": f"${{{{ !contains(fromJSON(needs.images.outputs.changed), '{f}') }}}}"}}:
            out.append(f"build-{f} is not like the others")
    for name, before in (("ready", ["images"]), *((name, ["ready", "versions", *LAST[:n]]) for n, name in enumerate(LAST))):
        if set(jobs[name]["needs"]) != {*before, *builds}:
            out.append(f"{name} waits for {jobs[name]['needs']}")
    if jobs["publish"]["outputs"] != {f: f"${{{{ steps.copy.outputs.{f} }}}}" for f in folders}:
        out.append("publish does not say of each image that it was copied")
    return out



def text_of(name):
    lines = (ROOT / f".github/workflows/{name}.yml").read_text()
    return lines[lines.index("\non:\n"):]


AFTER = """  # The end of a run of publish.yml, for the nights: then a loaded image is built on the small one of the same night.
  workflow_run: # zizmor: ignore[dangerous-triggers] the job "images" says which runs count, and nothing is taken from one
    workflows: [publish]
    types: [completed]
    branches: [main]
"""
COUNTS = """    # Of publish.yml's runs only a night's counts, by the file's path, as any workflow can take the name.
    if: >-
      vars.PUBLISH_LARGE == 'yes' && (github.event_name == 'push' ||
      (github.event.workflow_run.event == 'schedule' && github.event.workflow_run.path == '.github/workflows/publish.yml' &&
      github.event.workflow_run.head_branch == 'main' && github.event.workflow_run.head_repository.full_name == github.repository))
"""
LATEST = """      - name: Move "latest"
        # Last of all, so whoever looks at it finds a signed image. Never back to an older one.
        env:
          DIGEST: ${{ needs[format('build-{0}', matrix.image)].outputs.digest }}
          VERSION: ${{ needs[format('build-{0}', matrix.image)].outputs.version }}
          FOLDER: ${{ matrix.image }}
          OWNER: ${{ github.repository_owner }}
        run: |
          image="ghcr.io/${OWNER,,}/cove-$FOLDER"
          newest="$("$RUNNER_TEMP/oras" repo tags "$image" | grep -xE '[0-9]{4}-[0-9]{2}-[0-9]{2}(\\.[0-9]+)?' | sort -V | tail -n 1)"
          [ "$newest" = "$VERSION" ] || { echo "$newest is newer"; exit 0; }
          "$RUNNER_TEMP/oras" tag "$image@$DIGEST" latest
"""


def as_large(same):
    """publish.yml's text as publish-large.yml has it."""
    # An image without a large version is left out: its job, its places in `needs`, in the outputs and in IMAGES.
    for image in sorted(set(FOLDERS) - {name.replace("-loaded", "-slim") for name in LARGE}):
        for gone in (rf"  build-{image}:\n(?:    .*\n)+\n", rf"      - build-{image}\n", rf"      {image}: .*\n", rf"(?<=[ ]){image} "):
            same, count = re.subn(gone, "", same)
            assert count, (image, gone)
    start, end = same.index("  schedule:\n"), same.index("\npermissions: {}\n")
    same = same[:start] + AFTER + same[end:]
    for old, new in (("-slim", "-loaded"), ("PUBLISH_AND_SIGN", "PUBLISH_LARGE"), ("/build.yml", "/build-large.yml"), ("/publish.yml@", "/publish-large.yml@"),
                     ("group: publish-${{ github.event_name }}\n", "group: publish-large-${{ github.event_name }}-${{ github.event.workflow_run.event }}\n"), ("changed.sh --published", "changed.sh --large --published"),
                     ("Which images changed\n", "Which large images changed\n" + COUNTS), ("SIDE: slim\n", "SIDE: large\n"),
                     ("github.event_name == 'schedule'", "github.event_name == 'workflow_run'"), ("timeout-minutes: 30\n", "timeout-minutes: 60\n")):
        assert old in same, old
        same = same.replace(old, new)
    return same + LATEST


class Workflows(unittest.TestCase):
    def test_every_image_has_its_place(self):
        self.assertGreater(len(FOLDERS), 1)
        self.assertEqual(wrong(FOLDERS, FLOWS["publish"]), [])

    def test_a_missing_place_is_found(self):
        new = sorted([*FOLDERS, "x-1"])
        self.assertEqual(len(wrong(new, FLOWS["publish"])), 4 + len(LAST))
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
        write = {"images": {"contents": "read", "actions": "read"}, "ready": {}, "publish": {"packages": "write"}, "sign": {"id-token": "write", "packages": "write"}, "label": {"packages": "write"}}
        for name, job in FLOWS["publish"]["jobs"].items():
            self.assertEqual(job["permissions"], write.get(name, {"contents": "read"}), name)
        for name, job in FLOWS["build-large"]["jobs"].items():
            self.assertEqual(job["permissions"], {} if name == "join" else {"contents": "read"}, name)
        for name, job in FLOWS["build"]["jobs"].items():
            self.assertEqual(job["permissions"], {} if name in ("image", "join") else {"contents": "read"}, name)

    def test_the_large_images(self):
        flow = FLOWS["build-large"]
        # A pull request, a person, or publish-large.yml. Only for the last one, after a push or a night, the image is kept.
        self.assertEqual(set(flow[True]), {"pull_request", "workflow_dispatch", "workflow_call"})
        for step in flow["jobs"]["build"]["steps"]:
            if step.get("name") in ("List its files, to compare two builds", "Keep the list"):
                self.assertEqual(step["if"], """contains(fromJSON('["pull_request", "workflow_dispatch"]'), github.event_name)""")
            elif "upload-artifact" in step.get("uses", "") or step.get("id") == "result":
                self.assertEqual(step["if"], """contains(fromJSON('["push", "workflow_run"]'), github.event_name)""")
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
        first = next(s["run"] for s in steps if s.get("name") == "Build machine")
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

    def test_each_test_has_a_limit(self):
        """One that hangs is stopped and named, and doesn't take the job with it."""
        for name, step in (("build", "Tests"), ("build-large", "Tests that need no image")):
            [run] = [s["run"] for j in FLOWS[name]["jobs"].values() for s in j.get("steps", ()) if s.get("name") == step]
            tests = [line for line in run.splitlines() if re.search(r"tests/|--check", line) and not line.startswith("#")]
            self.assertGreater(len(tests), 15)
            self.assertEqual([t for t in tests if not re.match(r"tests/limit\.sh 120 \S", t)], ["tests/test-limit.sh"] * (name == "build"))

    def test_the_disk_is_searched_before_the_image_leaves_the_machine(self):
        for name, job in (("build", "build"), ("build", "build-arm64"), ("build-large", "build"), ("build-large", "build-arm64")):
            build = FLOWS[name]["jobs"][job]
            steps, words = build["steps"], {"$BUILD_CONTAINER", "$(hostname)", "$RUNNER_TEMP", "$STATE"}
            [at] = [n for n, s in enumerate(steps) if "disk-check.py" in s.get("run", "")]
            self.assertFalse({"if", "continue-on-error"} & set(steps[at]), name)
            self.assertEqual(set(re.findall(r'--trace "(.+?)"(?= )', steps[at]["run"])), words, name)
            self.assertRegex(steps[at]["run"], r"/image/golden\.raw\s*$")
            self.assertGreater(at, max(n for n, s in enumerate(steps) if s.get("name") in ("Build", "Start test", "Checks in a VM")), name)
            leaves = [n for n, s in enumerate(steps) if "upload-artifact" in s.get("uses", "") or "cache/save" in s.get("uses", "") or s.get("id") == "result"]
            self.assertTrue(leaves and at < min(leaves), name)
        self.assertIn(f"--hostname {FLOWS['build-large']['jobs']['build']['env']['BUILD_CONTAINER']} ", (ROOT / "shared/large/layer.sh").read_text())

    def test_updates_are_tried_in_a_vm(self):
        """The start test has no network, so this step is the only one that sees a package manager at work."""
        for name in ("build", "build-large"):
            [step] = [s for s in FLOWS[name]["jobs"]["build"]["steps"] if "boot-test.sh --updates" in s.get("run", "")]
            self.assertNotIn("continue-on-error", step)
            self.assertNotIn("--network none", step["run"])
            self.assertEqual(step.get("if", "env.TYPE != 'arm64'"), "env.TYPE != 'arm64'")

    def test_who_can_start_what(self):
        """Never workflow_call: any repository could then sign with these files' names."""
        on = FLOWS["publish"][True]  # YAML 1.1 reads "on" as true
        self.assertEqual((set(on), on["push"]), ({"push", "schedule"}, {"branches": ["main"]}))
        # GitHub may leave a time out, so there are three, far enough apart, and none when everybody's start.
        times = [re.fullmatch(r"(\d+) (\d) \* \* \*", c["cron"]) for c in on["schedule"]]
        minutes = [int(t[2]) * 60 + int(t[1]) for t in times]
        self.assertEqual((len(times), minutes), (3, sorted(minutes)))
        self.assertTrue(all(m % 30 for m in minutes), minutes)
        self.assertTrue(all(b - a >= 60 for a, b in zip(minutes, minutes[1:])), minutes)
        self.assertEqual(FLOWS["publish-large"][True], {"push": {"branches": ["main"]}, "workflow_run": {"workflows": ["publish"], "types": ["completed"], "branches": ["main"]}})
        first = " ".join(FLOWS["publish-large"]["jobs"]["images"]["if"].split())
        self.assertRegex(first, r"^vars\.PUBLISH_LARGE == 'yes' && \(github\.event_name == 'push' \|\| \(github\.event\.workflow_run\.event == 'schedule' && ")
        for part in ("workflow_run.path == '.github/workflows/publish.yml'", "head_branch == 'main'", "head_repository.full_name == github.repository"):
            self.assertIn(" && github.event.workflow_run." + part.removeprefix("workflow_run."), first)
        self.assertEqual(first.count("||"), 1)

    def test_latest_goes_back(self):
        flow = FLOWS["take-back"]
        self.assertEqual(flow[True], {"push": {"branches": ["main"], "paths": ["shared/night/taken-back.tsv"]}})
        which, move = flow["jobs"]["which"], flow["jobs"]["move"]
        self.assertEqual((which["permissions"], move["permissions"], move["environment"]), ({"contents": "read"}, {"packages": "write"}, "publish"))
        self.assertFalse(any("uses" in s for s in move["steps"]), "the job that may write runs nothing of this repository")
        # An image that can't go back does not stop the others: the first job stays green, and a last one without rights ends red.
        last = flow["jobs"]["stuck"]
        self.assertEqual((last["needs"], last["permissions"]), (["which", "move"], {}))
        self.assertEqual(last["if"], "${{ !cancelled() && needs.which.result == 'success' && needs.which.outputs.stuck != '[]' }}")
        self.assertEqual((move["needs"], "stuck" in move["if"]), ("which", False))
        first = which["steps"][-1]["run"]
        for stuck in ([], [{"image": "x-1-loaded", "why": "none is left"}]):
            found = json.dumps({"move": [{"image": "x-2-loaded"}], "stuck": stuck})
            with tempfile.TemporaryDirectory() as t:
                ran = subprocess.run(["bash", "-eo", "pipefail", "-c", "python3() { echo '" + found + "'; }\n" + first.replace(".github/cosign.sh", "true")], check=False, capture_output=True,
                                     env={"PATH": os.environ["PATH"], "RUNNER_TEMP": t, "GITHUB_OUTPUT": f"{t}/out", "OWNER": "o"})
                self.assertEqual((ran.returncode, dict(line.split("=", 1) for line in pathlib.Path(t, "out").read_text().splitlines())),
                                 (0, {"images": '[{"image":"x-2-loaded"}]', "stuck": json.dumps(stuck, separators=(",", ":"))}))
        told = subprocess.run(["bash", "-eo", "pipefail", "-c", last["steps"][0]["run"]], check=False, capture_output=True, text=True, env={"PATH": os.environ["PATH"], "STUCK": json.dumps(stuck)})
        self.assertEqual((told.returncode, told.stdout), (1, "::error::latest of x-1-loaded is still the one that was taken back: none is left\n"))
        label = next(s for s in FLOWS["publish-large"]["jobs"]["label"]["steps"] if s["name"] == "Label")["env"]
        env, run = move["steps"][0]["env"], move["steps"][0]["run"]
        for name in ("COSIGN", "COSIGN_SHA256", "ORAS", "ORAS_SHA256", "IDENTITY"):
            self.assertEqual(env[name], label[name])
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            (t / "oras").write_text(f"""#!/bin/bash
case "$1" in login) ;; tag) echo "$2 $3" >> {t}/moved ;; resolve) if [[ "$2" != *:latest ]]; then echo "$THERE"; elif [ -e {t}/moved ]; then tail -n1 {t}/moved | grep -o 'sha256:[0-9a-f]*'; else echo "$LATEST"; fi ;; esac""")
            (t / "cosign").write_text('#!/bin/bash\n[ "$SIGNED" = yes ]')
            for f in ("oras", "cosign"):
                (t / f).chmod(0o755)
            subprocess.run(["tar", "-czf", t / "oras.tar", "-C", t, "oras"], check=True)
            sha = lambda f: hashlib.sha256((t / f).read_bytes()).hexdigest()
            (t / "run").mkdir()
            good = {"PATH": os.environ["PATH"], "RUNNER_TEMP": f"{t}/run", "GITHUB_STEP_SUMMARY": f"{t}/s", "FOLDER": "x-1-loaded", "LABEL": "2027-01-01", "DIGEST": "sha256:" + "a" * 64, "OWNER": "O", "FROM": "sha256:" + "c" * 64, "LATEST": "sha256:" + "c" * 64,
                    "TOKEN": "t", "IDENTITY": "i", "THERE": "sha256:" + "a" * 64, "SIGNED": "yes", "COSIGN": "cosign", "COSIGN_SHA256": sha("cosign"), "ORAS": "oras.tar", "ORAS_SHA256": sha("oras.tar")}
            fake = f'curl() {{ local a=("$@"); cp "{t}/${{a[-1]}}" "${{a[-2]}}"; }}\n'
            for change, moves in (({}, True), ({"SIGNED": "no"}, False), ({"THERE": "sha256:" + "b" * 64}, False), ({"FOLDER": "x-1-slim"}, False), ({"FOLDER": "../x-loaded"}, False),
                                  ({"LABEL": "latest"}, False), ({"DIGEST": "latest"}, False), ({"FROM": ""}, False), ({"COSIGN_SHA256": "0" * 64}, False), ({"ORAS_SHA256": "0" * 64}, False)):
                (t / "moved").unlink(missing_ok=True)
                done = subprocess.run(["bash", "-eo", "pipefail", "-c", fake + run.replace('"$ORAS"\n', '"$RUNNER_TEMP/oras.tar.gz" "$ORAS"\n').replace('"$COSIGN"\n', '"$RUNNER_TEMP/cosign" "$COSIGN"\n')],
                                      env=good | change, check=False, capture_output=True, text=True)
                self.assertEqual((done.returncode == 0, (t / "moved").exists()), (moves, moves), (change, done.stderr))
            # A good new one is there in the meantime: nothing to do, and nothing wrong.
            (t / "moved").unlink(missing_ok=True)
            done = subprocess.run(["bash", "-eo", "pipefail", "-c", fake + run.replace('"$ORAS"\n', '"$RUNNER_TEMP/oras.tar.gz" "$ORAS"\n').replace('"$COSIGN"\n', '"$RUNNER_TEMP/cosign" "$COSIGN"\n')],
                                  env=good | {"LATEST": "sha256:" + "d" * 64}, check=False, capture_output=True, text=True)
            self.assertEqual((done.returncode, (t / "moved").exists()), (0, False), done.stderr)

    def test_a_night_that_has_been_already_builds_nothing(self):
        """The first job asks before anything else, and then gives an empty list, with which all that follows is left out."""
        turn = (ROOT / "shared/night/turn.py").read_text()
        for name, event, side in (("publish", "schedule", "slim"), ("publish-large", "workflow_run", "large")):
            flow = FLOWS[name]
            # One group for all nights, or two would work at the same time.
            group = {"publish": "publish-${{ github.event_name }}", "publish-large": "publish-large-${{ github.event_name }}-${{ github.event.workflow_run.event }}"}[name]
            self.assertEqual(flow["concurrency"], {"group": group, "cancel-in-progress": False})
            job = flow["jobs"]["images"]
            self.assertNotIn("needs", job)
            _, ask, done, pick = job["steps"]
            self.assertIn(f'ASKED, DONE = "{ask["name"]}", "{done["name"]}"\n', turn)
            self.assertEqual((ask["id"], ask["if"], ask["run"], ask["env"]), ("turn", f"github.event_name == '{event}'", 'python3 shared/night/turn.py "$SIDE"',
                             {"SIDE": side, "TOKEN": "${{ github.token }}", "AFTER": "${{ github.event.workflow_run.id }}"}))
            self.assertEqual((done["id"], done["if"], pick["id"], pick["if"]), ("done", "steps.turn.outputs.done == 'true'", "images", "steps.turn.outputs.done != 'true'"))
            self.assertFalse([s for s in job["steps"] if "continue-on-error" in s])
            self.assertEqual(job["outputs"], {o: f"${{{{ steps.done.outputs.{o} || steps.images.outputs.{o} }}}}" for o in ("images", "changed")})
            with tempfile.TemporaryDirectory() as t:
                ran = subprocess.run(["bash", "-eo", "pipefail", "-c", done["run"]], check=True, capture_output=True, text=True,
                                     env={"PATH": os.environ["PATH"], "WHY": "it's been", "GITHUB_OUTPUT": f"{t}/out", "GITHUB_STEP_SUMMARY": f"{t}/told"})
                self.assertEqual(pathlib.Path(t, "out").read_text(), "images=[]\nchanged=[]\n")
                self.assertEqual((ran.stdout, pathlib.Path(t, "told").read_text()), ("::notice title=already done::it's been\n", "**Already done:** it's been\n"))
            self.assertTrue(flow["jobs"]["versions"]["if"].startswith("needs.images.outputs.images != '[]' && ("))
            for last in LAST:
                self.assertIn(" && needs.ready.outputs.images != '[]' && ", flow["jobs"][last]["if"])

    def test_a_push_does_not_wait_for_a_night(self):
        for name in ("publish", "publish-large", "build", "build-large"):
            self.assertIn("${{ github.event_name }}", FLOWS[name]["concurrency"]["group"], name)
        # The end of a push's run starts one of publish-large too, which does nothing. It must not take a night's place in the queue.
        self.assertIn("${{ github.event.workflow_run.event }}", FLOWS["publish-large"]["concurrency"]["group"])
        self.assertEqual(FLOWS["publish-large"]["concurrency"]["cancel-in-progress"], False)

    def test_the_versions_on_their_way(self):
        """Whoever takes the file compares it with the output of the job that made it, before anything else."""
        for name in ("build", "build-large"):
            for job in ("build", "build-arm64"):
                if job in FLOWS[name]["jobs"]:
                    steps = FLOWS[name]["jobs"][job]["steps"]
                    at = next(i for i, s in enumerate(steps) if s.get("name") == "Take them")
                    self.assertEqual(steps[at]["env"], {"VERSIONS": "${{ inputs.versions }}"})
                    self.assertLess(steps[at]["run"].index("sha256sum -c"), steps[at]["run"].index("bundle.py take"))
                    self.assertEqual([s.get("uses", "").split("@")[0] for s in steps[:at]], ["actions/checkout", "actions/download-artifact"])
        base = next(s for s in FLOWS["build-large"]["jobs"]["build"]["steps"] if "fetch-base.sh" in s.get("run", ""))
        self.assertEqual(base["env"]["VERSIONS"], "${{ inputs.versions }}")
        self.assertRegex(base["run"], r'(?m)^\[ -z "\$VERSIONS" \] \|\| python3 shared/night/published.py recent "\$OWNER" "\$IMAGE"\n.*fetch-base.sh')
        for name in ("publish", "publish-large"):
            jobs = FLOWS[name]["jobs"]
            self.assertEqual(jobs["versions"]["permissions"], {"contents": "read"})
            for job in ("publish", "sign"):
                step = next(s for s in jobs[job]["steps"] if "run" in s)
                self.assertEqual(step["env"]["VERSIONS"], "${{ needs.versions.outputs.sha256 }}")
            self.assertLess(step["run"].index("recipe_commit == $commit"), step["run"].index('cosign" sign'))
            copy = next(s["run"] for s in jobs["publish"]["steps"] if "run" in s)
            self.assertLess(copy.index("versions.tar\" | sha256sum -c"), copy.index('oras" push'))

    def test_what_is_not_from_these_versions_is_not_signed(self):
        run = next(s["run"] for s in FLOWS["publish"]["jobs"]["sign"]["steps"] if "run" in s)
        part = run[run.index("basic="):run.index("# The next night starts")]
        types = {1: "amd64", 2: "amd64+arm64"}
        sha = lambda text: "sha256:" + hashlib.sha256(text.encode()).hexdigest()
        def signs(*records, broken=False, versions="v" * 64):
            """Does the check let an image through whose halves have these records?"""
            with tempfile.TemporaryDirectory() as t:
                store, halves = pathlib.Path(t) / "store", []
                store.mkdir()
                def put(value):
                    text = json.dumps(value)
                    (store / sha(text)).write_text(text + ("x" if broken else ""))
                    return sha(text)
                for record in records:
                    halves.append({"digest": put({"config": {"digest": put({"sources": record})}}), "platform": {"architecture": ("amd64", "arm64")[len(halves)]}})
                digest = put({"manifests": halves})
                fake = f"""curl() {{ local out=/dev/stdout url="${{*: -1}}"; while [ $# -gt 0 ]; do [ "$1" != -o ] || out="$2"; shift; done
                    case "$url" in *token*) echo '{{"token":"t"}}' > "$out" ;; *) cat "{store}/${{url##*/}}" > "$out" ;; esac; }}"""
                return subprocess.run(["bash", "-eo", "pipefail", "-c", f"{fake}\nname=cove-x-1\n{part}\n: signs"], check=False, capture_output=True, env={
                    "PATH": os.environ["PATH"], "RUNNER_TEMP": t, "OWNER": "o", "TOKEN": "t", "DIGEST": digest, "TYPES": types.get(len(records), "amd64"),
                    "GITHUB_SHA": "c" * 40, "VERSIONS": versions}).returncode == 0
        good = {"recipe_commit": "c" * 40, "versions_sha256": "v" * 64}
        self.assertTrue(signs(good))
        self.assertTrue(signs(good, good))
        self.assertTrue(signs({"recipe_commit": "c" * 40}, versions=""))
        for halves in ([good, good | {"versions_sha256": "w" * 64}], [good | {"recipe_commit": "d" * 40}], [good | {"recipe_commit": "c" * 40 + "+changes"}],
                       [{"recipe_commit": "c" * 40}], []):
            self.assertFalse(signs(*halves), halves)
        self.assertFalse(signs(good, versions=""))
        self.assertFalse(signs(good, broken=True))

    def test_an_image_is_signed_only_after_all_of_its_copy(self):
        """The whole steps of "publish" and then "sign", with stand-ins for curl, oras and cosign."""
        steps = {name: next(s for s in FLOWS["publish"]["jobs"][name]["steps"] if "run" in s) for name in ("publish", "sign", "label")}
        self.assertEqual(steps["publish"]["id"], "copy")
        self.assertEqual(steps["sign"]["env"]["COPIED"], "${{ needs.publish.outputs[matrix.image] }}")
        for name in steps:
            self.assertEqual(steps[name]["env"]["VERSIONS"], "${{ needs.versions.outputs.sha256 }}")
        for name in ("publish", "sign"):
            self.assertEqual(steps[name]["env"]["LABEL"], "${{ needs.versions.outputs.label }}")
        today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
        sha = lambda data: hashlib.sha256(data).hexdigest()

        def walk(fails="", trust=False, night=True, other="", **says):
            """What oras and cosign were asked for. `fails`: an oras command that does. `trust`: "sign" is told that the copy went well.
            `other`: the versions file that is in the registry instead."""
            with tempfile.TemporaryDirectory() as t:
                t = pathlib.Path(t)
                blobs = t / "layout/blobs/sha256"
                blobs.mkdir(parents=True)
                def put(value):
                    data = json.dumps(value).encode()
                    (blobs / sha(data)).write_bytes(data)
                    return f"sha256:{sha(data)}"
                (t / "versions.tar").write_text("versions")
                versions = sha(b"versions") if night else ""
                config = put({"sources": {"recipe_commit": "c" * 40} | ({"versions_sha256": versions} if night else {})})
                digest = put({"mediaType": "application/vnd.oci.image.index.v1+json",
                              "manifests": [{"digest": put({"config": {"digest": config}}), "platform": {"architecture": "amd64"}}]})
                def program(path, text):
                    path.write_text(f"#!/bin/bash\n{text}\n")
                    path.chmod(0o755)
                program(t / "oras", f'''echo "oras $1" >> {t}/asked; [ "$1" != "{fails}" ] || exit 1
                    case "$1" in
                        push) [ "{fails}" = silently ] || echo '{json.dumps({"layers": [{"digest": f"sha256:{other or versions}"}]})}' > {t}/there ;;
                        manifest) cat {t}/there ;;
                        tag) touch {t}/tagged ;;
                        resolve) [ -e {t}/tagged ] && echo {digest} || {{ echo "x: not found" >&2; exit 1; }} ;;
                    esac''')
                program(t / "cosign", f'echo "cosign $1" >> {t}/asked')
                subprocess.run(["tar", "-czf", t / "oras.tar", "-C", t, "oras"], check=True)
                fake = f"""curl() {{ local from out=/dev/stdout url="${{*: -1}}"; while [ $# -gt 0 ]; do [ "$1" != -o ] || out="$2"; shift; done
                    case "$url" in https://oras) from={t}/oras.tar ;; https://cosign) from={t}/cosign ;; *token*) from={t}/token ;; *manifests/versions-*) from={t}/there ;;
                    *) from={blobs}/${{url##*:}} ;; esac; cat "$from" > "$out"; }}"""
                (t / "token").write_text('{"token":"t"}')
                (t / "asked").touch()
                env = {"PATH": os.environ["PATH"], "RUNNER_TEMP": f"{t}/run", "GITHUB_OUTPUT": f"{t}/out", "GITHUB_STEP_SUMMARY": f"{t}/s", "IMAGES": "x-1 x-2",
                       "FOLDER": "x-1", "DIGEST": digest, "TYPES": "amd64", "VERSION": today, "LABEL": today if night else "", "VERSIONS": versions, "OWNER": "o", "TOKEN": "t",
                       "GITHUB_SHA": "c" * 40, "IDENTITY": "i", "ORAS": "https://oras", "ORAS_SHA256": sha((t / "oras.tar").read_bytes()),
                       "COSIGN": "https://cosign", "COSIGN_SHA256": sha((t / "cosign").read_bytes())} | says
                (t / "run").mkdir()
                (t / "out").touch()
                codes = []
                for name in steps:
                    copied = dict(line.split("=", 1) for line in (t / "out").read_text().splitlines())
                    env["COPIED"] = digest if trust else copied.get("x-1", "")
                    codes.append(subprocess.run(["bash", "-eo", "pipefail", "-c", f"{fake}\n{steps[name]['run']}"], cwd=t, env=env,
                                                check=False, capture_output=True).returncode == 0)
                return codes, (t / "asked").read_text().splitlines()

        before, copied = ["oras login", "oras resolve"], ["oras login", "oras resolve", "oras cp"]
        both = [*before, "oras push", "oras cp"]
        signed = ["cosign login", "cosign sign", "cosign verify"]
        ready = ["oras login", "cosign login", "cosign verify"]
        label = ["oras resolve", "oras tag", "oras resolve"]
        self.assertEqual(walk(), ([True] * 3, [*both, *signed, *ready, "oras manifest", *label]))
        self.assertEqual(walk(night=False), ([True] * 3, [*copied, *signed, *ready, *label]))
        # The versions go first: no image without them. And whatever fails, nothing is signed.
        self.assertEqual(walk("push")[0][:2], [False, False])
        self.assertNotIn("oras cp", walk("push")[1])
        for how in ({"fails": "push"}, {"fails": "cp"}, {"fails": "silently"}, {"other": "0" * 64}):
            self.assertNotIn("cosign sign", walk(**how)[1], how)
            # "sign" and "label" look for the versions themselves. (The image they ask the registry for, under its checksum.)
            if how != {"fails": "cp"}:
                codes, asked = walk(trust=True, **how)
                self.assertEqual((codes[1:], "cosign sign" in asked, "oras tag" in asked), ([False, False], False, False), how)
        # What a build says of its own image is looked at before the copy, and by "sign" for itself.
        for says in ({"VERSION": "2099-01-01"}, {"VERSION": "2026-01-01"}, {"VERSION": f"{today}.2"}, {"VERSION": "2099-01-01", "LABEL": "2099-01-01"},
                     {"VERSION": "2099-01-01", "night": False}, {"TYPES": "amd64+arm64"}):
            codes, asked = walk(**says)
            self.assertEqual((codes[:2], [a for a in asked if a in ("oras cp", "oras push", "cosign sign")]), ([False, False], []), says)
            codes, asked = walk(trust=True, **says)
            self.assertEqual((codes[:2], "cosign sign" in asked), ([False, False], False), says)

    def test_only_main_publishes_and_at_night_only_with_its_switch(self):
        for name in LAST:
            job = FLOWS["publish"]["jobs"][name]
            self.assertEqual(job["if"].split(" && "), [
                "!cancelled()", "needs.ready.result == 'success'", "needs.ready.outputs.images != '[]'",
                *(f"needs.{before}.result != 'skipped'" for before in LAST[:LAST.index(name)]), "vars.PUBLISH_AND_SIGN == 'yes'",
                "(github.event_name == 'push' || vars.PUBLISH_NIGHTLY == 'yes')", "github.ref == 'refs/heads/main'",
                "github.event.repository.visibility == 'public'"], name)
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
                    # One in which nothing is new.
                    ([a, b], {a: "success same", b: "success"}, [b]), ([a], {a: "skipped"}, []), ([a, b], {a: "success"}, [a]), ([], {}, []),
                    # A build that nobody asked for does not go on either.
                    ([a], {a: "success", b: "success"}, [a])):
                needs = {"images": {"result": "success", "outputs": {"images": json.dumps(wanted)}},
                         **{f"build-{i}": {"result": r.split()[0], "outputs": {"same": "true"} if " " in r else {"same": ""}} for i, r in results.items()}}
                with tempfile.NamedTemporaryFile("r") as out:
                    run = ["bash", "-eo", "pipefail", "-c", jobs["ready"]["steps"][0]["run"]]
                    subprocess.run(run, check=True, capture_output=True,
                                   env={"PATH": os.environ["PATH"], "NEEDS": json.dumps(needs), "GITHUB_OUTPUT": out.name})
                    self.assertEqual(json.loads(out.read().removeprefix("images=")), good, results)

    def test_the_large_ones_are_published_the_same_way(self):
        """publish-large.yml is publish.yml with the large images, their switch, their signer, their trigger and `latest`, and nothing else."""
        self.assertEqual(text_of("publish-large"), as_large(text_of("publish")))
        self.assertEqual(sorted(FLOWS["publish-large"]["env"]["IMAGES"].split()), LARGE)

    def test_the_two_required_checks(self):
        jobs = FLOWS["build"]["jobs"]
        for name, title in (("checks", "Scripts, workflows and names"), ("image", "Build, start and scan the image")):
            self.assertEqual(jobs[name]["name"], title)
            self.assertNotIn("strategy", jobs[name])
        self.assertNotIn("if", jobs["checks"])
        self.assertEqual((jobs["image"]["if"], jobs["image"]["needs"]), ("always()", ["checks", "images", "build", "build-arm64", "join"]))
        run = jobs["image"]["steps"][0]["run"]
        for checks, images, wanted, build, good in (
                ("success", "success", '["a"]', "success", True), ("success", "success", "[]", "skipped", True),
                ("success", "success", '["a"]', "failure", False), ("success", "success", '["a"]', "cancelled", False),
                ("success", "success", '["a"]', "skipped", False), ("failure", "success", "[]", "skipped", False),
                ("failure", "success", '["a"]', "skipped", False), ("success", "failure", "", "skipped", False)):
            done = subprocess.run(["bash", "-eo", "pipefail", "-c", run], check=False, capture_output=True, env={
                "PATH": os.environ["PATH"], "CHECKS": checks, "LIST": images, "IMAGES": wanted, "BUILD": build,
                "ARM64_IMAGES": "[]", "ARM64": "skipped skipped", "ARM64_COUNTS": "true"})
            self.assertEqual(done.returncode == 0, good, (checks, images, wanted, build))
        # arm64 counts only once it is switched on.
        for results, counts, good in (("success success", "true", True), ("failure skipped", "true", False), ("success failure", "true", False),
                                      ("skipped skipped", "true", False), ("failure skipped", "false", True)):
            done = subprocess.run(["bash", "-eo", "pipefail", "-c", run], check=False, capture_output=True, env={
                "PATH": os.environ["PATH"], "CHECKS": "success", "LIST": "success", "IMAGES": '["a"]', "BUILD": "success",
                "ARM64_IMAGES": '["a"]', "ARM64": results, "ARM64_COUNTS": counts})
            self.assertEqual(done.returncode == 0, good, (results, counts))

    def test_arm64(self):
        jobs = FLOWS["build"]["jobs"]
        arm, join = jobs["build-arm64"], jobs["join"]
        self.assertEqual((arm["permissions"], arm["runs-on"], join["permissions"]), ({"contents": "read"}, "ubuntu-24.04-arm", {}))
        both = [f for f in FOLDERS if re.search("^ARM64=yes$", (ROOT / f / "image.env").read_text(), re.M)]
        self.assertTrue(both)
        for job in ("build", "build-arm64"):
            text = yaml.safe_dump(jobs[job])
            self.assertEqual([k for k in jobs[job]["outputs"] if k not in ("digest", "version", "same")], both, job)
            for word in ("secrets.", "github.token", "docker push", "id-token"):
                self.assertNotIn(word, text, job)
        # Nothing of the repository runs where the halves are joined: no checkout, and only these two actions.
        self.assertEqual([s["uses"].split("@")[0] for s in join["steps"] if "uses" in s],
                         ["actions/download-artifact"] * 2 + ["actions/upload-artifact"])
        run = next(s["run"] for s in join["steps"] if "run" in s)
        for word in ("shared/", ".github/", "tests/", "licences/", "docker", "curl", "git "):
            self.assertNotIn(word, run)
        # Main builds arm64 only with the switch.
        pick = next(s for s in jobs["images"]["steps"] if s.get("id") == "images")
        self.assertEqual(pick["env"]["ARM64"], "${{ github.event_name == 'pull_request' || vars.PUBLISH_ARM64 == 'yes' }}")
        for name in ("build-arm64", "join"):
            self.assertEqual(jobs[name]["if"], "needs.images.outputs.arm64 != '[]'")
        for on, found in (("true", '["ubuntu-2604-slim"]'), ("false", "[]")):
            with tempfile.TemporaryDirectory() as t:
                subprocess.run(["bash", "-eo", "pipefail", "-c", pick["run"]], cwd=ROOT, check=True, capture_output=True,
                               env={"PATH": os.environ["PATH"], "IMAGE": "ubuntu-2604-slim", "ARM64": on, "GITHUB_OUTPUT": f"{t}/out"})
                self.assertEqual(pathlib.Path(t, "out").read_text(), f'images=["ubuntu-2604-slim"]\narm64={found}\n')

    def test_a_red_arm64_half_holds_back_only_its_image(self):
        """With arm64 switched on an image goes out with both halves or not at all, and the other images go out."""
        flow, digest = FLOWS["build"], "sha256:" + "a" * 64
        # The checksum that publish.yml gets is the join's, or that of a build which says "digest". One half never says it.
        self.assertEqual(flow[True]["workflow_call"]["outputs"]["digest"]["value"], "${{ jobs.join.outputs.digest || jobs.build.outputs.digest }}")
        run = next(s["run"] for s in flow["jobs"]["build"]["steps"] if s.get("id") == "result")
        for half, says in (("true", "ubuntu-2604-slim"), ("false", "digest")):
            with tempfile.TemporaryDirectory() as t:
                pathlib.Path(t, "layout").mkdir()
                pathlib.Path(t, "digest").write_text(digest)
                pathlib.Path(t, "layout/index.json").write_text(json.dumps({"manifests": [{"annotations": {"org.opencontainers.image.ref.name": "2027-01-01.2"}}]}))
                subprocess.run(["bash", "-eo", "pipefail", "-c", run], check=True, capture_output=True, env={
                    "PATH": os.environ["PATH"], "STATE": t, "HALF": half, "IMAGE": "ubuntu-2604-slim", "GITHUB_OUTPUT": f"{t}/out", "GITHUB_STEP_SUMMARY": f"{t}/s"})
                self.assertEqual(pathlib.Path(t, "out").read_text(), f"{says}={digest}\nversion=2027-01-01.2\n")
        # The join needs both builds, and a red job makes the image's whole build red, which "ready" leaves out (above).
        self.assertLessEqual({"build", "build-arm64"}, set(flow["jobs"]["join"]["needs"]))
        for job in ("build", "build-arm64", "join"):
            self.assertNotIn("continue-on-error", flow["jobs"][job])

    def test_arm64_of_the_large_images(self):
        """Each type has a job of its own with the same steps, and the halves are joined as in build.yml, by the same steps."""
        flow = FLOWS["build-large"]
        jobs, halves = flow["jobs"], {"amd64": "${{ needs.build.outputs.amd64 }}", "arm64": "${{ needs.build-arm64.outputs.arm64 }}"}
        x86, arm = jobs["build"], jobs["build-arm64"]
        self.assertEqual(x86["steps"], arm["steps"])
        # Neither machine can name the other's half, nor the ARM one the whole image: a job hands out only what is listed here.
        self.assertEqual((set(x86["outputs"]), set(arm["outputs"])), ({"digest", "version", "amd64", "same"}, {"arm64", "same"}))
        self.assertEqual((x86["runs-on"], arm["runs-on"]), ("ubuntu-24.04", "ubuntu-24.04-arm"))
        self.assertEqual((x86["env"]["TYPE"], arm["env"]["TYPE"]), ("amd64", "arm64"))
        self.assertEqual([j["strategy"]["matrix"] for j in (x86, arm)],
                         [{"image": f"${{{{ fromJSON(needs.images.outputs.{o}) }}}}"} for o in ("images", "arm64")])
        self.assertEqual(set(jobs["join"]["needs"]), {"images", "build", "build-arm64"})
        steps = copy.deepcopy(FLOWS["build"]["jobs"]["join"]["steps"])
        next(s for s in steps if "run" in s)["env"] = {t.upper(): v for t, v in halves.items()}
        steps[-1]["with"]["retention-days"] = 1
        self.assertEqual(jobs["join"]["steps"], steps)
        self.assertEqual(jobs["join"]["if"], "needs.images.outputs.arm64 != '[]' && contains(fromJSON('[\"push\", \"workflow_run\"]'), github.event_name)")
        # A night publishes, so it needs the switch as a push does. Nothing is "the same" while one half is new.
        same = flow[True]["workflow_call"]["outputs"]["same"]["value"]
        self.assertEqual(same, FLOWS["build"][True]["workflow_call"]["outputs"]["same"]["value"])
        self.assertEqual(next(s for s in arm["steps"] if s.get("id") == "same")["env"]["ARCH"], "${{ env.TYPE }}")
        pick = jobs["images"]["steps"][-1]
        self.assertEqual(pick["env"]["ARM64"], "${{ !contains(fromJSON('[\"push\", \"workflow_run\"]'), github.event_name) || vars.PUBLISH_ARM64 == 'yes' }}")
        for says, on, types in (("yes", "true", ["amd64", "arm64"]), ("yes", "false", ["amd64"]), ("no", "true", ["amd64"])):
            with tempfile.TemporaryDirectory() as t:
                pathlib.Path(t, "x-loaded").mkdir()
                pathlib.Path(t, "x-loaded/image.env").write_text(f"ARM64={says}\n")
                subprocess.run(["bash", "-eo", "pipefail", "-c", pick["run"]], cwd=t, check=True, capture_output=True,
                               env={"PATH": os.environ["PATH"], "IMAGE": "x-loaded", "ARM64": on, "GITHUB_OUTPUT": f"{t}/out"})
                out = dict(line.split("=", 1) for line in pathlib.Path(t, "out").read_text().splitlines())
                self.assertEqual(json.loads(out["images"]), ["x-loaded"])
                self.assertEqual(json.loads(out["arm64"]), ["x-loaded"] if "arm64" in types else [])

    def test_the_join(self):
        run = next(s["run"] for s in FLOWS["build"]["jobs"]["join"]["steps"] if "run" in s)

        def joined(change=lambda t, d: None):
            """The join's exit code and layout, of two small images that pack.py made."""
            with tempfile.TemporaryDirectory() as t:
                digest, image = {}, pathlib.Path(t, "image")
                image.mkdir()
                files = {"rootfs": "golden.raw", "kernel": "vmlinuz", "initrd": "initrd.img"}
                (image / "boot_cmdline").write_text("root=/dev/vda1\n")
                for arch in ("amd64", "arm64"):
                    for f in files.values():
                        (image / f).write_text(f + arch)
                    (image / "sources.json").write_text(json.dumps({"recipe_commit": "a" * 40, "agent_version": "1.2.3", "agent_sha256": "b" * 64} | {
                        f"{k}_sha256": hashlib.sha256((image / f).read_bytes()).hexdigest() for k, f in files.items()}))
                    digest[arch] = subprocess.run([
                        sys.executable, ROOT / "shared/tools/pack.py", "--image", image, "--name", "x-1", "--version", "2026-01-02", "--os-version", "1", "--created", "0",
                        "--arch", arch, "--description", "a", "--licences", "b", "--source", "c", "--out", f"{t}/{arch}"], check=True, capture_output=True, text=True).stdout.strip()
                change(pathlib.Path(t), digest)
                done = subprocess.run(["bash", "-eo", "pipefail", "-c", run], cwd=t, check=False, capture_output=True, text=True, env={
                    "PATH": os.environ["PATH"], "AMD64": digest["amd64"], "ARM64": digest["arm64"], "GITHUB_OUTPUT": f"{t}/out", "GITHUB_STEP_SUMMARY": f"{t}/s"})
                if done.returncode:
                    return done.returncode, None, None
                return 0, pathlib.Path(t, "out").read_text(), {p.name: p.read_bytes() for p in pathlib.Path(t, "layout").rglob("*") if p.is_file()}

        code, out, files = joined()
        self.assertEqual(code, 0)
        digest, types = re.fullmatch(r"digest=sha256:([0-9a-f]{64})\ntypes=(.*)\n", out).groups()
        index = json.loads(files[digest])
        top = json.loads(files["index.json"])["manifests"][0]
        self.assertEqual((types, top["digest"], top["size"]), ("amd64+arm64", f"sha256:{digest}", len(files[digest])))
        self.assertEqual([(m["platform"]["architecture"], m["annotations"]["dev.runcove.box.vmm"]) for m in index["manifests"]],
                         [("amd64", "cloud-hypervisor"), ("arm64", "vz")])
        for name, data in files.items():
            if len(name) == 64:
                self.assertEqual(hashlib.sha256(data).hexdigest(), name)
        for m in index["manifests"]:
            for part in ((manifest := json.loads(files[m["digest"][7:]]))["config"], *manifest["layers"]):
                self.assertEqual(len(files[part["digest"][7:]]), part["size"])
        largest = lambda t, a: max((t / a / "blobs/sha256").iterdir(), key=lambda p: p.stat().st_size)
        for change in (lambda t, d: d.update(arm64="sha256:" + "0" * 64), lambda t, d: d.update(arm64=""), lambda t, d: d.update(arm64=d["amd64"]),
                       lambda t, d: largest(t, "arm64").write_bytes(b"x"), lambda t, d: largest(t, "amd64").unlink(),
                       lambda t, d: (t / "arm64/blobs/sha256/more").write_text("x"),
                       lambda t, d: ((t / "amd64").rename(t / "x"), (t / "arm64").rename(t / "amd64"), (t / "x").rename(t / "arm64"), d.update(amd64=d["arm64"], arm64=d["amd64"]))):
            self.assertNotEqual(joined(change)[0], 0)


if __name__ == "__main__":
    unittest.main()

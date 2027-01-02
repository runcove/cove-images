#!/usr/bin/env python3
"""turn.py: is this run the night, or has the night been already? GitHub doesn't promise to start a schedule, so publish.yml
names several times, and only the first run that comes builds. The first job of publish.yml and publish-large.yml asks.

Usage: turn.py slim|large       writes done=true or done=false into GITHUB_OUTPUT, and says why

slim   A scheduled run goes on if none went on in the 12 hours before it. After a red one the next time tries again, once.
       One that was cancelled counts as red: GitHub calls it that too when a job reached its time limit. A push doesn't count.
large  The end of EVERY scheduled run of publish.yml starts publish-large.yml, also of one that had nothing to do. It goes on if
       the newest night of the small images has had no run of the loaded ones yet, and again, once, if that one was red. It doesn't look
       only at the run that started it: GitHub lets one run wait for the one at work, and a newer one takes its place.

Whoever starts a run again by hand wants it: that always goes on. Without an answer from GitHub this stops, so the run is red,
does not count as a night, and the next time tries again.

Needs GITHUB_REPOSITORY, GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, GITHUB_OUTPUT, and TOKEN, which may only read; large also AFTER, the run that
ended. Two runs never ask at the same time: both files have a concurrency group.
"""
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.request

SMALL, LARGE = "publish.yml", "publish-large.yml"
# These two steps of the first job say what a run was. Our watch reads them too, so their names stay.
ASKED, DONE = "Is it this run's turn", "Already done"
NIGHT = datetime.timedelta(hours=12)
# A run that ended a moment ago can still look as if it were at work.
WAIT, TIMES = 20, 15


def die(why):
    sys.exit(f"turn: ERROR: {why}")


def ask(path):
    """GitHub's answer, three times if need be."""
    url = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/actions/{path}"
    head = {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {os.environ['TOKEN']}"}
    for left in (2, 1, 0):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=30) as r:
                return json.load(r)
        except (OSError, ValueError) as e:
            if not left:
                die(f"no answer from GitHub to {path}: {e}")
            time.sleep(WAIT)


def moment(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def runs(flow, event):
    """The newest runs, newest first."""
    return sorted(ask(f"workflows/{flow}/runs?event={event}&branch=main&per_page=100")["workflow_runs"], key=lambda r: -r["run_number"])


def jobs(run):
    """All jobs of the run's last attempt."""
    out, page = [], 1
    while True:
        part = ask(f"runs/{run['id']}/jobs?per_page=100&page={page}")
        out += part["jobs"]
        if not part["jobs"] or len(out) >= part["total_count"]:
            return out
        page += 1


def went_on(found):
    """Was it a night? Not one that had nothing to do, that never began, or that got no answer here."""
    steps = {s["name"]: s["conclusion"] for j in found for s in j.get("steps") or []}
    return steps.get(ASKED) == "success" and steps.get(DONE) != "success"


def ended(flow, event, which):
    """The runs, once those that `which` picks have ended; the concurrency group says that they have."""
    for left in range(TIMES, -1, -1):
        found = runs(flow, event)
        if not left or all(r["status"] == "completed" for r in found if which(r)):
            return found
        time.sleep(WAIT)


def verdict(nights, what, tries):
    """(done, why) after these runs for the same night. `tries`: how many there were, those before a newer night of the small ones too."""
    for r in nights:
        if r["status"] != "completed":
            return True, f"{what} is still at work: {r['html_url']}"
        if r["conclusion"] == "success":
            return True, f"{what} has been: {r['html_url']}"
    if nights and tries > 1:
        return True, f"{what} was red and was tried again already: {nights[0]['html_url']}"
    return False, f"{what} was red, so this tries it again: {nights[0]['html_url']}" if nights else f"{what} has not been yet"


def slim(me):
    since = moment(me["created_at"]) - NIGHT
    before = lambda r: r["run_number"] < me["run_number"] and moment(r["run_started_at"]) >= since
    nights = [r for r in ended(SMALL, "schedule", before) if before(r) and (r["status"] != "completed" or went_on(jobs(r)))]
    return verdict(nights, "the night", len(nights))


def large(me, after):
    since = moment(me["created_at"]) - NIGHT
    small = ended(SMALL, "schedule", lambda r: r["id"] == after)
    [last] = [r["run_number"] for r in small if r["id"] == after] or [0]
    if not last:
        die(f"run {after}, which started this one, is not among the scheduled runs of {SMALL}")
    for r in small:
        if r["run_number"] <= last and r["status"] == "completed" and moment(r["updated_at"]) >= since and went_on(found := jobs(r)):
            # Not updated_at, which something else may move later.
            end = max(moment(j["completed_at"]) for j in found if j["completed_at"])
            break
    else:
        return True, "there was no new night of the small images"
    before = lambda r: r["run_number"] < me["run_number"] and moment(r["created_at"]) >= since and r["conclusion"] != "skipped"
    nights = [r for r in ended(LARGE, "workflow_run", before) if before(r) and (r["status"] != "completed" or went_on(jobs(r)))]
    # The two times are from different clocks.
    follow = [r for r in nights if moment(r["created_at"]) >= end - datetime.timedelta(minutes=1)]
    return verdict(follow, "the loaded images' night", len(nights))


def main(side):
    if os.environ["GITHUB_RUN_ATTEMPT"] != "1":
        done, why = False, "somebody started this run again by hand"
    else:
        me = ask(f"runs/{os.environ['GITHUB_RUN_ID']}")
        done, why = large(me, int(os.environ["AFTER"])) if side == "large" else slim(me)
    print(f"turn: {'nothing to do' if done else 'this run goes on'}: {why}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"done={str(done).lower()}\nwhy={why}\n")


if __name__ == "__main__":
    if sys.argv[1:] not in (["slim"], ["large"]):
        sys.exit(__doc__)
    main(sys.argv[1])

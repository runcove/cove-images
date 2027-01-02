#!/usr/bin/env python3
"""One night is built once, whatever GitHub starts and when; a red one is tried again once. With a stand-in for GitHub."""
import contextlib
import datetime
import importlib.util
import io
import os
import pathlib
import subprocess
import tempfile
import unittest
import unittest.mock
import urllib.error

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("turn", ROOT / "shared/night/turn.py")
turn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(turn)
DAY = datetime.datetime(2027, 1, 3, tzinfo=datetime.timezone.utc)
DID_IT, NOTHING, NO_ANSWER = ("success", "skipped"), ("success", "success"), ("failure", "skipped")


def at(clock):
    """"1:17" of that day, "25:17" of the next one, "-3:00" of the one before."""
    hours, minutes = clock.split(":")
    return DAY + datetime.timedelta(hours=int(hours), minutes=int(minutes))


def text(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


class GitHub:
    """Its two lists of runs and their jobs, as the API gives them."""

    def __init__(self):
        self.runs, self.jobs, self.asked, self.slow = {turn.SMALL: [], turn.LARGE: []}, {}, [], 0

    def add(self, flow, start, end=None, conclusion="success", steps=DID_IT, event=None, attempt=1):
        number = len(self.runs[flow]) + 1
        run = {"id": number * 10 + (flow == turn.LARGE), "run_number": number, "run_attempt": attempt, "status": "completed" if end else "in_progress", "html_url": f"https://x/{flow}/{number}",
               "conclusion": conclusion if end else None, "created_at": text(at(start)), "run_started_at": text(at(start)), "updated_at": text(at(end or start)), "event": event or ("workflow_run" if flow == turn.LARGE else "schedule")}
        self.runs[flow].append(run)
        first = [{"name": "Set up job", "conclusion": "success"}, *({"name": n, "conclusion": c} for n, c in zip((turn.ASKED, turn.DONE), steps or ()))]
        # One that was waiting and was put aside has no job with a step.
        self.jobs[run["id"]] = [{"name": "Which images changed", "conclusion": conclusion, "completed_at": text(at(start)), "steps": first if steps else []},
                                {"name": "The last", "conclusion": conclusion, "completed_at": text(at(end)) if end else None, "steps": []}]
        return run

    def ask(self, path):
        self.asked.append(path)
        for flow, event in ((turn.SMALL, "schedule"), (turn.LARGE, "workflow_run")):
            if path == f"workflows/{flow}/runs?event={event}&branch=main&per_page=100":
                found = [dict(r) for r in self.runs[flow] if r["event"] == event]
                if self.slow:
                    self.slow -= 1
                    found = [r | {"status": "in_progress", "conclusion": None} for r in found]
                return {"workflow_runs": found}
        number = int(path.split("/")[1].split("?")[0])
        if "/jobs?" in path:
            page = int(path.rpartition("=")[2])
            return {"total_count": len(self.jobs[number]), "jobs": self.jobs[number][(page - 1) * 100:page * 100]}
        return next(r for flow in self.runs.values() for r in flow if r["id"] == number)


class Turn(unittest.TestCase):
    def setUp(self):
        self.github, self.slept = GitHub(), []
        for name, new in (("ask", self.github.ask), ("WAIT", 0), ("time", unittest.mock.Mock(sleep=self.slept.append))):
            patch = unittest.mock.patch.object(turn, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def ask(self, side, run, after=None):
        with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()):
            env = {"GITHUB_RUN_ID": str(run["id"]), "GITHUB_RUN_ATTEMPT": str(run["run_attempt"]), "GITHUB_OUTPUT": f"{t}/out", "AFTER": str(after["id"]) if after else ""}
            with unittest.mock.patch.dict(os.environ, env):
                turn.main(side)
            out = dict(line.split("=", 1) for line in pathlib.Path(t, "out").read_text().splitlines())
        self.assertEqual(set(out), {"done", "why"})
        return out["done"] == "false"

    def slim(self, start, **more):
        return self.ask("slim", self.github.add(turn.SMALL, start, **more))

    def large(self, start, after, **more):
        return self.ask("large", self.github.add(turn.LARGE, start, **more), after)

    def test_the_first_that_comes_is_the_night(self):
        self.assertTrue(self.slim("1:17"))

    def test_after_a_good_night_nothing_more(self):
        self.github.add(turn.SMALL, "1:17", "2:00")
        self.assertFalse(self.slim("2:47"))
        self.assertFalse(self.slim("4:17"))

    def test_one_that_had_nothing_to_do_is_no_night(self):
        self.github.add(turn.SMALL, "-20:00", "-19:00")
        self.github.add(turn.SMALL, "-10:00", "-10:01", steps=NOTHING)
        self.assertTrue(self.slim("1:17"))

    def test_the_night_before_does_not_count(self):
        self.github.add(turn.SMALL, "-20:13", "-19:30")
        self.assertTrue(self.slim("1:17"))

    def test_twelve_hours(self):
        self.github.add(turn.SMALL, "1:17", "2:00")
        self.assertFalse(self.slim("13:16"))
        self.github.runs[turn.SMALL].pop()
        self.assertTrue(self.slim("13:18"))

    def test_one_at_work_is_enough(self):
        self.github.add(turn.SMALL, "1:17")
        self.assertFalse(self.slim("1:18"))
        self.assertGreaterEqual(len(self.slept), turn.TIMES)

    def test_two_at_almost_the_same_time(self):
        """Each sees the other. The one that waits must not stop the one that works, or nobody builds."""
        first, second = self.github.add(turn.SMALL, "1:17"), self.github.add(turn.SMALL, "1:17")
        second["status"] = "pending"
        self.assertTrue(self.ask("slim", first))
        self.assertEqual(self.slept, [])
        first.update(status="completed", conclusion="success")
        second["status"] = "in_progress"
        self.assertFalse(self.ask("slim", second))

    def test_a_list_that_is_behind_is_asked_again(self):
        """Else a red night that ended a moment ago would look as if it were at work, and nobody would try it again."""
        self.github.add(turn.SMALL, "1:17", "2:47", "failure")
        self.github.slow = 3
        self.assertTrue(self.slim("2:47"))

    def test_a_red_night_is_tried_again_once(self):
        for red in ("failure", "cancelled", "timed_out"):
            self.github.runs[turn.SMALL].clear()
            self.github.add(turn.SMALL, "1:17", "2:00", red)
            self.assertTrue(self.slim("2:47"), red)
            self.github.runs[turn.SMALL].pop()
            self.github.add(turn.SMALL, "2:47", "3:30", red)
            self.assertFalse(self.slim("4:17"), red)

    def test_good_at_the_second_try(self):
        self.github.add(turn.SMALL, "1:17", "2:00", "failure")
        self.github.add(turn.SMALL, "2:47", "3:30")
        self.assertFalse(self.slim("4:17"))

    def test_a_waiting_one_whose_place_was_taken_was_no_try(self):
        self.github.add(turn.SMALL, "1:17", "4:30", "failure")
        self.github.add(turn.SMALL, "2:47", "4:17", "cancelled", steps=None)
        self.assertTrue(self.slim("4:17"))

    def test_a_push_is_no_night(self):
        self.github.add(turn.SMALL, "0:30", "1:10", event="push", steps=("skipped", "skipped"))
        self.assertTrue(self.slim("1:17"))

    def test_by_hand_it_always_goes_on(self):
        self.github.add(turn.SMALL, "1:17", "2:00")
        self.assertTrue(self.slim("2:47", attempt=2))
        end = self.github.add(turn.SMALL, "4:17", "4:18", steps=NOTHING)
        self.github.add(turn.LARGE, "2:00", "2:30")
        self.assertTrue(self.large("4:18", end, attempt=2))

    def test_without_an_answer_it_is_no_night(self):
        self.github.add(turn.SMALL, "1:17", "1:20", "failure", steps=NO_ANSWER)
        self.github.add(turn.SMALL, "2:47", "2:50", "failure", steps=NO_ANSWER)
        self.assertTrue(self.slim("4:17"))

    def test_the_loaded_ones_follow(self):
        for how in ("success", "failure", "cancelled"):
            self.github.runs[turn.SMALL].clear()
            self.assertTrue(self.large("2:00", self.github.add(turn.SMALL, "1:17", "2:00", how)), how)
            self.github.runs[turn.LARGE].clear()

    def test_the_loaded_ones_do_not_follow_what_did_nothing(self):
        self.github.add(turn.SMALL, "1:17", "2:00")
        self.github.add(turn.LARGE, "2:00", "2:40")
        for start, end in (("2:47", "2:48"), ("4:17", "4:18")):
            self.assertFalse(self.large(end, self.github.add(turn.SMALL, start, end, steps=NOTHING)))
            self.github.runs[turn.LARGE].pop()

    def test_no_night_of_the_small_ones_none_of_the_loaded_ones(self):
        self.github.add(turn.SMALL, "-20:13", "-19:30")
        self.assertFalse(self.large("1:20", self.github.add(turn.SMALL, "1:17", "1:20", "failure", steps=NO_ANSWER)))

    def test_the_loaded_ones_follow_the_second_try_too(self):
        self.github.add(turn.SMALL, "1:17", "2:00", "failure")
        self.github.add(turn.LARGE, "2:00", "2:40")
        self.assertTrue(self.large("3:30", self.github.add(turn.SMALL, "2:47", "3:30")))

    def test_the_loaded_ones_night_is_not_lost_when_its_place_is_taken(self):
        """GitHub lets one wait. The end of a run that did nothing then takes the place of the night's own."""
        self.github.add(turn.SMALL, "1:17", "2:00", "failure")
        self.github.add(turn.LARGE, "2:00", "4:30")
        self.github.add(turn.SMALL, "2:47", "3:30")
        self.github.add(turn.LARGE, "3:30", "4:18", "cancelled", steps=None)
        self.assertTrue(self.large("4:18", self.github.add(turn.SMALL, "4:17", "4:18", steps=NOTHING)))

    def test_red_loaded_ones_are_tried_again_once(self):
        self.github.add(turn.SMALL, "1:17", "2:00")
        self.github.add(turn.LARGE, "2:00", "2:40", "failure")
        self.assertTrue(self.large("2:48", self.github.add(turn.SMALL, "2:47", "2:48", steps=NOTHING)))
        self.github.runs[turn.LARGE].pop()
        self.github.add(turn.LARGE, "2:48", "3:20", "failure")
        self.assertFalse(self.large("4:18", self.github.add(turn.SMALL, "4:17", "4:18", steps=NOTHING)))

    def test_red_loaded_ones_after_both_tries_of_the_small_ones(self):
        self.github.add(turn.SMALL, "1:17", "2:00", "failure")
        self.github.add(turn.LARGE, "2:00", "2:40", "failure")
        self.github.add(turn.SMALL, "2:47", "3:30")
        self.github.add(turn.LARGE, "3:30", "4:10", "failure")
        self.assertFalse(self.large("4:18", self.github.add(turn.SMALL, "4:17", "4:18", steps=NOTHING)))

    def test_the_end_of_a_push_is_no_run_of_the_loaded_ones(self):
        self.github.add(turn.SMALL, "1:17", "2:00")
        self.github.add(turn.LARGE, "2:00", "2:40")
        self.github.add(turn.LARGE, "2:45", "2:45", "skipped", steps=None)
        self.assertFalse(self.large("2:48", self.github.add(turn.SMALL, "2:47", "2:48", steps=NOTHING)))
        self.assertNotIn("runs/21/jobs?per_page=100&page=1", self.github.asked)

    def test_the_end_that_started_it_can_still_look_at_work(self):
        end = self.github.add(turn.SMALL, "1:17", "2:00")
        self.github.slow = 2
        self.assertTrue(self.large("2:00", end))

    def test_all_pages_of_jobs(self):
        run = self.github.add(turn.SMALL, "1:17", "2:00")
        self.github.jobs[run["id"]][:0] = [{"name": str(n), "conclusion": "success", "completed_at": text(at("1:30")), "steps": []} for n in range(250)]
        self.assertFalse(self.slim("2:47"))

    def test_another_run_than_a_scheduled_one_stops_it(self):
        with self.assertRaises(SystemExit):
            self.large("2:00", self.github.add(turn.SMALL, "1:17", "2:00", event="push"))


class Asking(unittest.TestCase):
    def setUp(self):
        for name, new in (("WAIT", 0), ("time", unittest.mock.Mock())):
            patch = unittest.mock.patch.object(turn, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def test_three_times_and_then_it_stops(self):
        seen = []

        def busy(request, timeout):
            seen.append((request.full_url, request.get_header("Authorization"), timeout))
            if len(seen) < good:
                raise urllib.error.HTTPError(request.full_url, 502, "busy", None, None)
            return io.BytesIO(b'{"a": 1}')
        with unittest.mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/r", "TOKEN": "t"}), unittest.mock.patch.object(turn.urllib.request, "urlopen", busy):
            good = 3
            self.assertEqual(turn.ask("runs/1"), {"a": 1})
            self.assertEqual(seen, [("https://api.github.com/repos/o/r/actions/runs/1", "Bearer t", 30)] * 3)
            seen.clear()
            good = 9
            with self.assertRaisesRegex(SystemExit, "no answer from GitHub to runs/1"):
                turn.ask("runs/1")
            self.assertEqual(len(seen), 3)

    def test_how_it_is_called(self):
        for wrong in ([], ["both"], ["slim", "large"]):
            self.assertEqual(subprocess.run(["python3", ROOT / "shared/night/turn.py", *wrong], check=False, capture_output=True).returncode, 1)


if __name__ == "__main__":
    unittest.main()

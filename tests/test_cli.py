"""The command line, exercised the way a shell would exercise it."""

from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

from treaty.cli import main

ROOT = pathlib.Path(__file__).resolve().parent.parent


def run(*argv: str) -> tuple[int, str, str]:
    """Call the CLI as if from a shell; return code, stdout, stderr."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(["--color", "never", *argv])
    return code, out.getvalue(), err.getvalue()


WORKING = """
pkg app
  1.0.0
    needs http ^2.0
pkg http
  2.0.0
  2.1.0
"""

BROKEN = """
pkg app
  1.0.0
    needs left ^1.0
    needs right ^1.0
pkg left
  1.0.0
    needs base ^1.0
pkg right
  1.0.0
    needs base ^2.0
pkg base
  1.0.0
"""


class Scratch(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def file(self, name: str, text: str) -> str:
        path = os.path.join(self.dir.name, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path


class NoArguments(unittest.TestCase):
    def test_it_prints_help_rather_than_crashing(self):
        code, out, _ = run()
        self.assertEqual(code, 0)
        self.assertIn("usage: treaty", out)
        self.assertIn("solve", out)

    def test_version_is_printed_on_one_line(self):
        code, out, _ = run("version")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("treaty "))
        self.assertEqual(len(out.strip().splitlines()), 1)


class Solve(Scratch):
    def test_a_working_registry_exits_zero(self):
        path = self.file("r.treaty", WORKING)
        code, out, _ = run("solve", path, "app")
        self.assertEqual(code, 0)
        self.assertIn("a treaty", out)
        self.assertIn("http", out)
        self.assertIn("2.1.0", out)

    def test_the_newest_acceptable_version_is_chosen(self):
        path = self.file("r.treaty", WORKING)
        _, out, _ = run("solve", path, "app")
        self.assertIn("2.1.0", out)
        self.assertNotIn("2.0.0", out)

    def test_the_root_range_narrows_which_root_is_allowed(self):
        path = self.file(
            "r.treaty", "pkg app\n  1.0.0\n  1.1.0\n    needs http ^2.0\npkg http\n  2.0.0\n  2.1.0\n"
        )
        _, out, _ = run("solve", path, "app", "--range", "<1.1.0")
        self.assertIn("1.0.0", out)
        self.assertNotIn("2.1.0", out)

    def test_an_impossible_root_range_is_a_conflict_not_a_crash(self):
        path = self.file("r.treaty", WORKING)
        code, out, _ = run("solve", path, "app", "--range", "^9.0")
        self.assertEqual(code, 1)
        self.assertIn("app", out)

    def test_a_conflict_exits_one_and_names_the_package(self):
        path = self.file("r.treaty", BROKEN)
        code, out, _ = run("solve", path, "app")
        self.assertEqual(code, 1)
        self.assertIn("no version of base can be chosen", out)
        self.assertIn("the requirements leave nothing", out)

    def test_the_stats_line_is_present_so_the_work_is_visible(self):
        path = self.file("r.treaty", WORKING)
        _, out, _ = run("solve", path, "app")
        self.assertIn("choices tried", out)
        self.assertIn("backjumps", out)

    def test_json_output_is_parseable(self):
        path = self.file("r.treaty", WORKING)
        code, out, _ = run("solve", path, "app", "--json")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["versions"]["http"], "2.1.0")

    def test_json_conflict_exits_one_and_is_still_parseable(self):
        path = self.file("r.treaty", BROKEN)
        code, out, _ = run("solve", path, "app", "--json")
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertEqual(payload["target"], "base")

    def test_output_file_gets_the_json_and_stdout_stays_quiet(self):
        path = self.file("r.treaty", WORKING)
        target = os.path.join(self.dir.name, "answer.json")
        code, out, _ = run("solve", path, "app", "--json", "-o", target)
        self.assertEqual(code, 0)
        self.assertIn("wrote", out)
        self.assertNotIn("{", out)
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["versions"]["http"], "2.1.0")

    def test_a_missing_registry_is_a_usage_error_not_a_traceback(self):
        code, _, err = run("solve", "nowhere.treaty", "app")
        self.assertEqual(code, 2)
        self.assertIn("treaty:", err)

    def test_a_broken_registry_names_the_line(self):
        path = self.file("bad.treaty", "pkg app\n  1.0\n")
        code, _, err = run("solve", path, "app")
        self.assertEqual(code, 2)
        self.assertIn("bad.treaty", err)


class CheckAndAudit(Scratch):
    def test_a_real_solution_passes(self):
        path = self.file("r.treaty", WORKING)
        answer = os.path.join(self.dir.name, "answer.json")
        run("solve", path, "app", "--json", "-o", answer)
        code, out, _ = run("check", path, answer)
        self.assertEqual(code, 0)
        self.assertIn("installable", out)

    def test_a_tampered_solution_is_caught(self):
        path = self.file("r.treaty", WORKING)
        answer = os.path.join(self.dir.name, "answer.json")
        run("solve", path, "app", "--json", "-o", answer)
        with open(answer, encoding="utf-8") as handle:
            payload = json.load(handle)
        payload["versions"]["http"] = "9.9.9"
        with open(answer, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        code, out, _ = run("check", path, answer)
        self.assertEqual(code, 1)
        self.assertIn("not installable", out)

    def test_a_real_conflict_audits_sound(self):
        path = self.file("r.treaty", BROKEN)
        proof = os.path.join(self.dir.name, "proof.json")
        run("solve", path, "app", "--json", "-o", proof)
        code, out, _ = run("audit", path, proof)
        self.assertEqual(code, 0)
        self.assertIn("sound", out)

    def test_the_wrong_file_in_the_wrong_command_is_refused(self):
        path = self.file("r.treaty", WORKING)
        proof = os.path.join(self.dir.name, "proof.json")
        run("solve", self.file("b.treaty", BROKEN), "app", "--json", "-o", proof)
        code, out, _ = run("check", path, proof)
        self.assertEqual(code, 1)
        self.assertIn("not installable", out)


class Repair(Scratch):
    def test_the_diamond_gets_one_named_change(self):
        path = self.file("r.treaty", BROKEN)
        code, out, _ = run("repair", path, "app")
        self.assertEqual(code, 0)
        self.assertIn("1 change", out)
        self.assertIn("also accept", out)

    def test_a_working_registry_reports_nothing_to_do(self):
        path = self.file("r.treaty", WORKING)
        code, out, _ = run("repair", path, "app")
        self.assertEqual(code, 0)
        self.assertIn("nothing to repair", out)


class Versions(Scratch):
    def test_versions_are_listed_newest_first(self):
        path = self.file("r.treaty", WORKING)
        code, out, _ = run("versions", path, "http")
        self.assertEqual(code, 0)
        self.assertLess(out.index("2.1.0"), out.index("2.0.0"))

    def test_yanked_versions_are_marked(self):
        path = self.file("r.treaty", "pkg http\n  2.0.0 yanked\n")
        _, out, _ = run("versions", path, "http")
        self.assertIn("yanked", out)

    def test_an_unknown_package_is_an_error(self):
        path = self.file("r.treaty", WORKING)
        code, out, _ = run("versions", path, "ghost")
        self.assertEqual(code, 1)
        self.assertIn("no package called ghost", out)


class Graph(Scratch):
    def test_the_tree_shows_parent_and_child(self):
        path = self.file("r.treaty", WORKING)
        code, out, _ = run("graph", path, "app")
        self.assertEqual(code, 0)
        self.assertIn("app 1.0.0", out)
        self.assertIn("http 2.1.0", out)


class Lock(Scratch):
    def test_a_lockfile_is_written_and_says_how_many_packages(self):
        path = self.file("r.treaty", WORKING)
        target = os.path.join(self.dir.name, "treaty.lock")
        code, out, _ = run("lock", path, "app", "-o", target)
        self.assertEqual(code, 0)
        self.assertIn("2 packages", out)
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["versions"]["http"], "2.1.0")

    def test_a_locked_solve_prefers_the_old_version(self):
        path = self.file("r.treaty", "pkg app\n  1.0.0\n    needs http ^2.0\npkg http\n  2.0.0\n  2.1.0\n")
        target = os.path.join(self.dir.name, "treaty.lock")
        with open(target, "w", encoding="utf-8") as handle:
            json.dump({"treaty": 1, "root": "app", "versions": {"http": "2.0.0"}}, handle)
        code, out, _ = run("solve", path, "app", "--lock", target, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["versions"]["http"], "2.0.0")

    def test_locking_a_conflict_exits_one_and_writes_nothing(self):
        path = self.file("r.treaty", BROKEN)
        target = os.path.join(self.dir.name, "treaty.lock")
        code, _, _ = run("lock", path, "app", "-o", target)
        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(target))


class Fmt(Scratch):
    def test_canonical_output_is_parseable_again(self):
        path = self.file("scruffy.treaty", "pkg  app\n    1.0.0\n        needs   http ^2.0\npkg http\n  2.1.0\n")
        code, out, _ = run("fmt", path)
        self.assertEqual(code, 0)
        self.assertIn("pkg app", out)
        # canonical means one spelling of a range, so ^2.0 comes back expanded
        self.assertIn("    needs http >=2.0.0, <3.0.0", out)

    def test_write_puts_it_back_in_the_file(self):
        path = self.file("scruffy.treaty", "pkg  app\n    1.0.0\npkg http\n  2.1.0\n")
        code, out, _ = run("fmt", path, "--write")
        self.assertEqual(code, 0)
        self.assertIn("rewrote", out)
        with open(path, encoding="utf-8") as handle:
            self.assertIn("pkg app", handle.read())

    def test_a_second_pass_says_it_is_already_canonical(self):
        path = self.file("clean.treaty", "pkg app\n  1.0.0\n")
        code, out, _ = run("fmt", path, "--write")
        self.assertEqual(code, 0)
        self.assertIn("already canonical", out)


class LineEndings(Scratch):
    def test_a_real_pipe_gets_plain_newlines_even_on_windows(self):
        # A transcript of a run should be the same bytes on every platform, so
        # this goes through a real process and inspects the bytes rather than
        # trusting the test harness's own stream.
        path = self.file("r.treaty", WORKING)
        result = subprocess.run(
            [sys.executable, str(ROOT / "run.py"), "--color", "never", "solve", path, "app"],
            capture_output=True,
            cwd=str(ROOT),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(b"\r\n", result.stdout)
        self.assertIn(b"a treaty\n", result.stdout)


class Demo(Scratch):
    def test_every_built_in_scenario_passes(self):
        code, out, _ = run("demo")
        self.assertEqual(code, 0, out)
        self.assertNotIn("FAIL", out)


if __name__ == "__main__":
    unittest.main()

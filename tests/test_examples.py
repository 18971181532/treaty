"""The example files are documentation that can fail.

Every registry under ``examples/`` is solved here, and ``tamper.py`` is run as a
program rather than imported, because its exit code is the claim it makes.
"""

from __future__ import annotations

import pathlib
import subprocess
import sys
import unittest

from treaty.audit import check_solution, audit_conflict
from treaty.explain import solution_to_wire, to_wire
from treaty.range import Range
from treaty.registry import Registry
from treaty.solver import solve
from treaty.version import Version

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def load(name: str) -> Registry:
    return Registry.parse((EXAMPLES / name).read_text(encoding="utf-8"), name)


class TheFiles(unittest.TestCase):
    def test_there_are_examples_to_look_at(self):
        found = sorted(path.name for path in EXAMPLES.glob("*.treaty"))
        self.assertGreaterEqual(len(found), 3)

    def test_every_example_parses_and_round_trips(self):
        for path in sorted(EXAMPLES.glob("*.treaty")):
            with self.subTest(example=path.name):
                text = path.read_text(encoding="utf-8")
                registry = Registry.parse(text, path.name)
                again = Registry.parse(registry.to_text(), path.name)
                self.assertEqual(registry.to_text(), again.to_text())

    def test_every_example_says_how_to_run_it(self):
        for path in sorted(EXAMPLES.glob("*.treaty")):
            with self.subTest(example=path.name):
                self.assertIn("python run.py", path.read_text(encoding="utf-8"))

    def test_canonical_form_survives_a_second_pass(self):
        # The example files use shorthand and carry comments, so writing them
        # out is a change; what must not change is the meaning.
        for path in sorted(EXAMPLES.glob("*.treaty")):
            with self.subTest(example=path.name):
                once = Registry.parse(path.read_text(encoding="utf-8")).to_text()
                twice = Registry.parse(once).to_text()
                self.assertEqual(once, twice)


class Plain(unittest.TestCase):
    def test_it_resolves_to_four_packages(self):
        outcome, _ = solve(load("plain.treaty"), "app", Range.any())
        self.assertTrue(outcome.ok)
        self.assertEqual(len(outcome.versions), 4)

    def test_the_newest_of_each_is_chosen(self):
        outcome, _ = solve(load("plain.treaty"), "app", Range.any())
        self.assertEqual(outcome.versions["http"], Version(2, 1, 0))
        self.assertEqual(outcome.versions["tls"], Version(1, 1, 0))

    def test_the_solution_audits_clean(self):
        registry = load("plain.treaty")
        outcome, _ = solve(registry, "app", Range.any())
        wire = solution_to_wire(outcome.versions, "app", Range.any())
        self.assertEqual(check_solution(registry, wire), [])


class Studio(unittest.TestCase):
    def test_it_resolves_to_five_packages(self):
        outcome, _ = solve(load("studio.treaty"), "studio", Range.any())
        self.assertTrue(outcome.ok)
        self.assertEqual(len(outcome.versions), 5)

    def test_the_yanked_release_is_not_the_answer(self):
        outcome, _ = solve(load("studio.treaty"), "studio", Range.any())
        self.assertNotEqual(outcome.versions["plugin"], Version(0, 5, 0))
        self.assertEqual(outcome.versions["plugin"], Version(0, 4, 1))

    def test_the_release_candidate_is_not_the_answer_either(self):
        outcome, _ = solve(load("studio.treaty"), "studio", Range.any())
        self.assertFalse(outcome.versions["plugin"].is_prerelease)

    def test_the_shared_package_is_one_version_for_everybody(self):
        outcome, _ = solve(load("studio.treaty"), "studio", Range.any())
        registry = load("studio.treaty")
        maths = outcome.versions["maths"]
        for name, version in outcome.versions.items():
            span = registry.release(name, version).needs("maths")
            if span is not None:
                self.assertTrue(span.admits(maths), name)

    def test_the_tree_mentions_every_package(self):
        from treaty.explain import render_tree

        registry = load("studio.treaty")
        outcome, _ = solve(registry, "studio", Range.any())
        text = render_tree(outcome.versions, "studio", registry)
        for name in outcome.versions:
            self.assertIn(name, text)


class Diamond(unittest.TestCase):
    def test_it_is_a_genuine_conflict_and_the_proof_audits(self):
        registry = load("diamond.treaty")
        outcome, _ = solve(registry, "app", Range.any())
        self.assertFalse(outcome.ok)
        assert outcome.conflict is not None
        wire = to_wire(outcome.conflict, "app", Range.any())
        self.assertEqual(audit_conflict(registry, wire), [])

    def test_the_repair_is_a_single_change(self):
        from treaty.repair import search

        result = search(load("diamond.treaty"), "app", Range.any())
        self.assertTrue(result.found)
        self.assertEqual(len(result.edits), 1)


class Tamper(unittest.TestCase):
    def test_every_lie_is_refused(self):
        result = subprocess.run(
            [sys.executable, str(EXAMPLES / "tamper.py")],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("ACCEPTED", result.stdout)

    def test_it_says_how_many_it_tried(self):
        result = subprocess.run(
            [sys.executable, str(EXAMPLES / "tamper.py")],
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )
        self.assertIn("lies were refused", result.stdout)


if __name__ == "__main__":
    unittest.main()

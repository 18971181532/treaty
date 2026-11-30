"""The search, on the shapes it will actually meet."""

from __future__ import annotations

import unittest

from treaty.errors import InternalError
from treaty.range import parse_range
from treaty.registry import Registry
from treaty.solver import ROOT, Solver, solve


def registry(text: str) -> Registry:
    return Registry.parse(text)


def versions(outcome) -> dict[str, str]:
    return {name: str(version) for name, version in outcome.versions.items()}


PLAIN = """
pkg app
  1.0.0
    needs http ^2.0
    needs json ^1.0
pkg http
  2.0.0
  2.1.0
    needs tls ^1.0
pkg json
  1.4.0
pkg tls
  1.0.0
"""


class Solutions(unittest.TestCase):
    def test_a_plain_tree(self):
        outcome, _ = solve(registry(PLAIN), "app")
        self.assertTrue(outcome.ok)
        self.assertEqual(
            versions(outcome),
            {"app": "1.0.0", "http": "2.1.0", "json": "1.4.0", "tls": "1.0.0"},
        )

    def test_the_newest_version_that_fits_wins(self):
        outcome, _ = solve(
            registry("pkg app\n  1.0.0\n    needs lib ^1.0\npkg lib\n  1.0.0\n  1.3.0\n  2.0.0"),
            "app",
        )
        self.assertEqual(outcome.versions["lib"].__str__(), "1.3.0")

    def test_the_root_range_is_respected(self):
        outcome, _ = solve(registry("pkg app\n  1.0.0\n  2.0.0\n"), "app", parse_range("^1.0"))
        self.assertEqual(str(outcome.versions["app"]), "1.0.0")

    def test_a_cycle_is_not_a_problem(self):
        outcome, _ = solve(
            registry(
                "pkg app\n  1.0.0\n    needs a ^1.0\n"
                "pkg a\n  1.0.0\n    needs b ^1.0\n"
                "pkg b\n  1.0.0\n    needs a ^1.0\n"
            ),
            "app",
        )
        self.assertTrue(outcome.ok)
        self.assertEqual(set(outcome.versions), {"app", "a", "b"})

    def test_a_package_that_nothing_needs_is_not_installed(self):
        outcome, _ = solve(registry(PLAIN + "\npkg spare\n  1.0.0\n"), "app")
        self.assertNotIn("spare", outcome.versions)

    def test_the_older_release_is_tried_when_the_newer_one_fails(self):
        outcome, _ = solve(
            registry(
                "pkg app\n  1.0.0\n    needs lib ^1.0\n  2.0.0\n    needs lib ^2.0\n"
                "pkg lib\n  1.0.0\n    needs core ^1.0\n  2.0.0\n    needs core ^9.0\n"
                "pkg core\n  1.0.0\n"
            ),
            "app",
        )
        self.assertTrue(outcome.ok)
        self.assertEqual(str(outcome.versions["app"]), "1.0.0")
        self.assertEqual(str(outcome.versions["lib"]), "1.0.0")

    def test_a_yanked_version_is_skipped(self):
        outcome, _ = solve(
            registry("pkg app\n  1.0.0\n    needs lib ^1.0\npkg lib\n  1.0.0\n  1.2.0 yanked"),
            "app",
        )
        self.assertEqual(str(outcome.versions["lib"]), "1.0.0")

    def test_a_lock_is_preferred_over_the_newest(self):
        outcome, _ = solve(
            registry("pkg app\n  1.0.0\n    needs lib ^1.0\npkg lib\n  1.0.0\n  1.5.0"),
            "app",
            locked={"lib": __import__("treaty.version", fromlist=["x"]).Version(1, 0, 0)},
        )
        self.assertEqual(str(outcome.versions["lib"]), "1.0.0")

    def test_a_lock_does_not_override_a_requirement(self):
        outcome, _ = solve(
            registry("pkg app\n  1.0.0\n    needs lib ^1.5\npkg lib\n  1.0.0\n  1.5.0"),
            "app",
            locked={"lib": __import__("treaty.version", fromlist=["x"]).Version(1, 0, 0)},
        )
        self.assertEqual(str(outcome.versions["lib"]), "1.5.0")


class DeadEnds(unittest.TestCase):
    def test_two_branches_disagree(self):
        outcome, _ = solve(
            registry(
                "pkg app\n  1.0.0\n    needs left ^1.0\n    needs right ^1.0\n"
                "pkg left\n  1.0.0\n    needs base ^1.0\n"
                "pkg right\n  1.0.0\n    needs base ^2.0\n"
                "pkg base\n  1.0.0\n"
            ),
            "app",
        )
        self.assertFalse(outcome.ok)
        self.assertEqual(outcome.conflict.target, "base")
        self.assertEqual(outcome.conflict.kind, "disjoint")
        self.assertEqual(len(outcome.conflict.demands), 2)
        self.assertTrue(outcome.conflict.combined.is_empty())
        self.assertEqual(outcome.conflict.blame, frozenset({"left", "right"}))

    def test_a_missing_package(self):
        outcome, _ = solve(registry("pkg app\n  1.0.0\n    needs ghost ^1.0\n"), "app")
        self.assertEqual(outcome.conflict.kind, "missing")
        self.assertEqual(outcome.conflict.target, "ghost")

    def test_every_candidate_is_yanked(self):
        outcome, _ = solve(
            registry("pkg app\n  1.0.0\n    needs lib ^1.2\npkg lib\n  1.2.0 yanked"), "app"
        )
        self.assertEqual(outcome.conflict.kind, "absent")

    def test_a_prerelease_is_not_a_last_resort(self):
        outcome, _ = solve(
            registry("pkg app\n  1.0.0\n    needs lib ^2.0\npkg lib\n  2.0.0-rc.1"), "app"
        )
        self.assertEqual(outcome.conflict.kind, "absent")

    def test_the_conflict_names_only_the_requirements_in_force(self):
        outcome, _ = solve(
            registry(
                "pkg app\n  1.0.0\n    needs a ^1.0\n    needs b ^1.0\n"
                "pkg a\n  1.0.0\n    needs c ^1.0\n"
                "pkg b\n  1.0.0\n    needs c ^2.0\npkg c\n  1.0.0\n"
            ),
            "app",
        )
        self.assertEqual(outcome.conflict.target, "c")
        self.assertEqual(
            sorted(d.package for d in outcome.conflict.demands), ["a", "b"]
        )

    def test_the_root_demand_is_recorded(self):
        source = registry("pkg app\n  1.0.0\n    needs ghost ^1.0\n")
        solver = Solver(source, "app")
        solver.run()
        self.assertIn("app", solver.levels)
        self.assertEqual(solver.levels[ROOT], 0)

    def test_the_search_counts_what_it_did(self):
        outcome, solver = solve(registry(PLAIN), "app")
        self.assertGreater(solver.stats["nodes"], 0)
        self.assertEqual(solver.stats["conflicts"], 0)

    def test_a_dishonest_budget_is_reported_not_swallowed(self):
        with self.assertRaises(InternalError):
            solve(registry(PLAIN), "app", budget=1)


if __name__ == "__main__":
    unittest.main()

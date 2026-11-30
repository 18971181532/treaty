"""The built-in scenarios are the program's own opinion of itself.

If one of these ever fails, either the resolver regressed or the documentation
is wrong; both are worth a red test.
"""

from __future__ import annotations

import unittest

from treaty.range import Range, parse_range
from treaty.registry import Registry
from treaty.scenarios import CASES, run_case
from treaty.solver import solve


def case(slug: str):
    for item in CASES:
        if item.slug == slug:
            return item
    raise AssertionError(f"no scenario called {slug}")


class EveryCase(unittest.TestCase):
    def test_there_are_enough_of_them_to_mean_something(self):
        self.assertGreaterEqual(len(CASES), 10)

    def test_every_case_behaves_as_documented(self):
        for item in CASES:
            with self.subTest(scenario=item.slug):
                ok, detail = run_case(item)
                self.assertTrue(ok, f"{item.slug}: {detail}")

    def test_the_slugs_are_unique(self):
        slugs = [item.slug for item in CASES]
        self.assertEqual(len(slugs), len(set(slugs)))

    def test_every_case_has_a_title_worth_reading(self):
        for item in CASES:
            with self.subTest(scenario=item.slug):
                self.assertGreater(len(item.title), 10)

    def test_an_ok_case_says_which_versions_it_expects(self):
        for item in CASES:
            if item.expect == "ok":
                with self.subTest(scenario=item.slug):
                    self.assertTrue(item.versions)

    def test_a_conflict_case_says_where_and_why(self):
        for item in CASES:
            if item.expect == "conflict":
                with self.subTest(scenario=item.slug):
                    self.assertTrue(item.target)
                    self.assertIn(item.kind, {"disjoint", "absent", "missing", "stale"})


class TheCasesThemselves(unittest.TestCase):
    def test_the_registry_of_each_case_parses(self):
        for item in CASES:
            with self.subTest(scenario=item.slug):
                Registry.parse(item.registry, item.slug)

    def test_a_conflict_case_really_produces_that_conflict(self):
        for item in CASES:
            if item.expect != "conflict":
                continue
            with self.subTest(scenario=item.slug):
                registry = Registry.parse(item.registry, item.slug)
                outcome, _ = solve(registry, item.root, Range.any())
                self.assertIsNotNone(outcome.conflict)
                self.assertEqual(outcome.conflict.target, item.target)
                self.assertEqual(outcome.conflict.kind, item.kind)

    def test_an_ok_case_really_produces_those_versions(self):
        for item in CASES:
            if item.expect != "ok":
                continue
            with self.subTest(scenario=item.slug):
                registry = Registry.parse(item.registry, item.slug)
                outcome, _ = solve(registry, item.root, Range.any())
                self.assertTrue(outcome.ok)
                self.assertEqual(
                    {name: str(version) for name, version in outcome.versions.items()},
                    dict(item.versions),
                )


class ThePointOfEach(unittest.TestCase):
    def test_plain_walks_the_whole_tree(self):
        ok, detail = run_case(case("plain"))
        self.assertTrue(ok)
        for expected in ("app 1.0.0", "http 2.1.0", "json 1.4.0", "tls 1.0.0"):
            self.assertIn(expected, detail)

    def test_newest_beats_older_within_the_range(self):
        registry = Registry.parse(case("newest").registry)
        outcome, _ = solve(registry, "app", parse_range("*"))
        self.assertEqual(str(outcome.versions["lib"]), "1.3.0")
        self.assertNotEqual(str(outcome.versions["lib"]), "2.0.0")

    def test_the_diamond_really_is_a_diamond(self):
        item = case("diamond")
        self.assertEqual(item.expect, "conflict")
        self.assertEqual(item.target, "base")

    def test_yanked_versions_are_skipped_not_chosen(self):
        registry = Registry.parse(case("yanked").registry)
        outcome, _ = solve(registry, "app", parse_range("*"))
        self.assertTrue(outcome.ok)
        for version in outcome.versions.values():
            package = registry.package(next(n for n, v in outcome.versions.items() if v is version))
            self.assertFalse(package.releases[version].yanked)

    def test_a_prerelease_is_not_chosen_by_a_stable_range(self):
        registry = Registry.parse(case("prerelease").registry)
        outcome, _ = solve(registry, "app", parse_range("*"))
        self.assertTrue(outcome.ok)
        self.assertFalse(any(v.is_prerelease for v in outcome.versions.values()))

    def test_backtracking_changes_its_mind_and_wins(self):
        registry = Registry.parse(case("backtrack").registry)
        outcome, solver = solve(registry, "app", parse_range("*"))
        self.assertTrue(outcome.ok)
        # app 2.0.0 was tried first and abandoned, so more than one node was
        # visited and the answer is the older root.
        self.assertGreater(solver.stats["nodes"], 1)
        self.assertEqual(str(outcome.versions["app"]), "1.0.0")
        self.assertEqual(str(outcome.versions["lib"]), "1.0.0")

    def test_a_cycle_terminates(self):
        registry = Registry.parse(case("cycle").registry)
        outcome, _ = solve(registry, "app", parse_range("*"))
        self.assertTrue(outcome.ok)


class Reporting(unittest.TestCase):
    def test_the_detail_line_is_not_empty(self):
        for item in CASES:
            with self.subTest(scenario=item.slug):
                _, detail = run_case(item)
                self.assertTrue(detail.strip())

    def test_a_broken_expectation_is_caught_rather_than_papered_over(self):
        from dataclasses import replace

        lying = replace(case("plain"), versions=(("app", "9.9.9"),))
        ok, detail = run_case(lying)
        self.assertFalse(ok)
        self.assertIn("expected", detail)


if __name__ == "__main__":
    unittest.main()

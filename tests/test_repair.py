"""Repair: does it find the smallest change, and is it really one edit?"""

from __future__ import annotations

import unittest


from treaty.range import Range, parse_range
from treaty.registry import Registry, Release
from treaty.repair import Edit, apply_all, candidates, search
from treaty.solver import solve
from treaty.version import Version

DIAMOND = """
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

FINE = """
pkg app
  1.0.0
    needs http ^2.0
pkg http
  2.1.0
"""

YANKED = """
pkg app
  1.0.0
    needs lib ^1.0
pkg lib
  1.0.0 yanked
"""

ABSENT = """
pkg app
  1.0.0
    needs lib ^1.0
pkg other
  1.0.0
"""


def conflict_of(source: str):
    registry = Registry.parse(source)
    outcome, _ = solve(registry, "app", Range.any())
    assert outcome.conflict is not None, "this fixture was supposed to fail"
    return registry, outcome.conflict


class NothingToDo(unittest.TestCase):
    def test_a_working_registry_needs_no_repair(self):
        result = search(Registry.parse(FINE), "app", Range.any())
        self.assertTrue(result.found)
        self.assertEqual(result.edits, ())
        self.assertEqual(result.tried, 0)

    def test_the_outcome_is_the_original_solution(self):
        result = search(Registry.parse(FINE), "app", Range.any())
        self.assertIsNotNone(result.outcome)
        self.assertEqual(result.outcome.versions["http"], Version(2, 1, 0))


class TheSmallestChange(unittest.TestCase):
    def test_the_diamond_is_fixed_by_one_relaxation(self):
        result = search(Registry.parse(DIAMOND), "app", Range.any())
        self.assertTrue(result.found)
        self.assertEqual(len(result.edits), 1)
        edit = result.edits[0]
        self.assertEqual(edit.kind, "relax")
        self.assertEqual(edit.package, "right")
        self.assertEqual(edit.target, "base")

    def test_the_widened_range_actually_accepts_the_old_version(self):
        result = search(Registry.parse(DIAMOND), "app", Range.any())
        self.assertIsNotNone(result.edits[0].new)
        self.assertTrue(result.edits[0].new.admits(Version(1, 0, 0)))
        self.assertTrue(result.edits[0].new.admits(Version(2, 0, 0)))

    def test_the_repaired_registry_resolves(self):
        registry = Registry.parse(DIAMOND)
        result = search(registry, "app", Range.any())
        patched = apply_all(registry, result.edits)
        outcome, _ = solve(patched, "app", Range.any())
        self.assertTrue(outcome.ok)
        self.assertEqual(outcome.versions["base"], Version(1, 0, 0))

    def test_one_edit_wins_before_two(self):
        result = search(Registry.parse(DIAMOND), "app", Range.any(), max_edits=1)
        self.assertTrue(result.found)
        self.assertEqual(len(result.edits), 1)

    def test_refusing_to_look_past_one_edit_reports_failure(self):
        # No single demand includes 2.0.0, and 2.0.0 is the only version there
        # is: one side widening is never enough, so this really is a two-edit
        # problem rather than a slow search.
        blocked = """
pkg app
  1.0.0
    needs left ^1.0
    needs right ^1.0
pkg left
  1.0.0
    needs p ^1.0
pkg right
  1.0.0
    needs p ^3.0
pkg p
  2.0.0
"""
        registry = Registry.parse(blocked)
        one = search(registry, "app", Range.any(), max_edits=1)
        self.assertFalse(one.found)
        self.assertTrue(one.complete)
        two = search(registry, "app", Range.any(), max_edits=2)
        self.assertTrue(two.found)
        self.assertEqual(len(two.edits), 2)


class KindsOfAmendment(unittest.TestCase):
    def test_a_yanked_version_is_offered_back(self):
        registry, conflict = conflict_of(YANKED)
        kinds = [edit.kind for edit in candidates(registry, conflict)]
        self.assertIn("unyank", kinds)

    def test_un_yanking_is_enough_to_resolve(self):
        result = search(Registry.parse(YANKED), "app", Range.any())
        self.assertTrue(result.found)
        self.assertEqual([edit.kind for edit in result.edits], ["unyank"])

    def test_an_absent_package_is_suggested_for_publication(self):
        registry, conflict = conflict_of(ABSENT)
        edits = candidates(registry, conflict)
        self.assertEqual([edit.kind for edit in edits], ["publish"])
        self.assertIsNotNone(edits[0].version)
        self.assertTrue(conflict.combined.admits(edits[0].version))

    def test_publishing_resolves_the_case(self):
        result = search(Registry.parse(ABSENT), "app", Range.any())
        self.assertTrue(result.found)
        self.assertEqual(result.edits[0].kind, "publish")
        self.assertEqual(result.edits[0].version, Version(1, 0, 0))

    def test_dropping_a_dependency_is_offered(self):
        registry, conflict = conflict_of(DIAMOND)
        drops = [edit for edit in candidates(registry, conflict) if edit.kind == "drop"]
        self.assertTrue(drops)
        self.assertEqual(drops[0].target, "base")

    def test_a_drop_removes_only_the_named_dependency(self):
        registry = Registry.parse(DIAMOND)
        edit = Edit("drop", "drop", package="right", version=Version(1, 0, 0), target="base")
        patched = edit.apply(registry)
        release = patched.release("right", Version(1, 0, 0))
        self.assertIsNotNone(release)
        self.assertIsNone(release.needs("base"))
        self.assertIsNotNone(registry.release("right", Version(1, 0, 0)).needs("base"))

    def test_unyank_keeps_everything_else_about_the_release(self):
        registry = Registry.parse(
            "pkg lib\n  1.0.0 yanked\n    needs other ^1.0\npkg other\n  1.0.0\n"
        )
        edit = Edit("unyank", "unyank", package="lib", version=Version(1, 0, 0))
        release = edit.apply(registry).release("lib", Version(1, 0, 0))
        self.assertFalse(release.yanked)
        self.assertEqual(len(release.dependencies), 1)


class Immutability(unittest.TestCase):
    def test_applying_an_edit_leaves_the_original_alone(self):
        registry = Registry.parse(DIAMOND)
        before = registry.to_text()
        edit = Edit("relax", "relax", package="right", version=Version(1, 0, 0),
                    target="base", new=parse_range(">=1.0.0, <3.0.0"))
        edit.apply(registry)
        self.assertEqual(registry.to_text(), before)

    def test_apply_all_is_in_order_and_returns_a_fresh_registry(self):
        registry = Registry.parse(DIAMOND)
        first = Edit("publish", "publish", package="extra", version=Version(1, 0, 0))
        second = Edit("unyank", "unyank", package="base", version=Version(1, 0, 0))
        patched = apply_all(registry, (first, second))
        self.assertIn("extra", patched.names())
        self.assertNotIn("extra", registry.names())


class CandidateHygiene(unittest.TestCase):
    def test_no_duplicate_amendments(self):
        registry, conflict = conflict_of(DIAMOND)
        texts = [edit.text for edit in candidates(registry, conflict)]
        self.assertEqual(len(texts), len(set(texts)))

    def test_the_order_prefers_the_least_destructive(self):
        registry, conflict = conflict_of(DIAMOND)
        kinds = [edit.kind for edit in candidates(registry, conflict)]
        rank = {"unyank": 0, "relax": 1, "publish": 2, "drop": 3}
        self.assertEqual(kinds, sorted(kinds, key=lambda kind: rank[kind]))

    def test_an_unknown_edit_kind_is_loud(self):
        with self.assertRaises(ValueError):
            Edit("bribe", "bribe", package="x").apply(Registry.parse("pkg x\n  1.0.0\n"))


class GuardRails(unittest.TestCase):
    def test_editing_a_release_that_does_not_exist_is_an_error(self):
        registry = Registry.parse("pkg x\n  1.0.0\n")
        edit = Edit("unyank", "u", package="x", version=Version(2, 0, 0))
        with self.assertRaises(KeyError):
            edit.apply(registry)

    def test_a_release_is_a_release(self):
        self.assertIsInstance(Release(Version(1, 0, 0), ()), Release)


if __name__ == "__main__":
    unittest.main()

"""The checker, on honest files and on files that lie."""

from __future__ import annotations

import copy
import unittest

from treaty.audit import audit_conflict, check_solution, require_conflict, require_solution
from treaty.errors import ProofError
from treaty.explain import solution_to_wire, to_wire
from treaty.range import Range, parse_range
from treaty.registry import Registry
from treaty.solver import solve

CONFLICT = """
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

SOLUTION = """
pkg app
  1.0.0
    needs http ^2.0
pkg http
  2.0.0
  2.1.0
pkg spare
  1.0.0
"""


def certificates():
    conflict_registry = Registry.parse(CONFLICT)
    outcome, _ = solve(conflict_registry, "app", Range.any())
    conflict = to_wire(outcome.conflict, "app", Range.any())

    solution_registry = Registry.parse(SOLUTION)
    outcome, _ = solve(solution_registry, "app", Range.any())
    solution = solution_to_wire(outcome.versions, "app", Range.any())
    return conflict_registry, conflict, solution_registry, solution


class HonestFiles(unittest.TestCase):
    def test_a_real_conflict_audits_clean(self):
        registry, conflict, _, _ = certificates()
        self.assertEqual(audit_conflict(registry, conflict), [])

    def test_a_real_solution_checks_clean(self):
        _, _, registry, solution = certificates()
        self.assertEqual(check_solution(registry, solution), [])

    def test_require_does_not_raise_on_an_honest_file(self):
        registry, conflict, _, _ = certificates()
        require_conflict(registry, conflict)


class DishonestFiles(unittest.TestCase):
    def setUp(self):
        self.registry, self.conflict, self.solution_registry, self.solution = certificates()

    def audit(self, mutate):
        raw = copy.deepcopy(self.conflict)
        mutate(raw)
        return audit_conflict(self.registry, raw)

    def check(self, mutate):
        raw = copy.deepcopy(self.solution)
        mutate(raw)
        return check_solution(self.solution_registry, raw)

    def test_widening_a_requirement(self):
        problems = self.audit(lambda raw: raw["demands"][0].__setitem__("range", ">=1.0.0, <3.0.0"))
        self.assertTrue(any("not >=" in p for p in problems), problems)

    def test_dropping_a_requirement(self):
        problems = self.audit(lambda raw: raw["demands"].pop())
        self.assertTrue(any("but the file says" in p for p in problems), problems)

    def test_changing_the_verdict(self):
        problems = self.audit(lambda raw: raw.__setitem__("verdict", "absent"))
        self.assertTrue(any("disjoint" in p for p in problems), problems)

    def test_moving_the_target(self):
        problems = self.audit(lambda raw: raw.__setitem__("target", "maths"))
        self.assertTrue(any("is about base" in p for p in problems), problems)

    def test_rewriting_the_remainder(self):
        problems = self.audit(lambda raw: raw.__setitem__("combined", ">=1.0.0, <3.0.0"))
        self.assertTrue(any("leave" in p for p in problems), problems)

    def test_citing_a_version_that_does_not_exist(self):
        problems = self.audit(lambda raw: raw["demands"][0].__setitem__("version", "1.9.9"))
        self.assertTrue(any("not in the registry" in p for p in problems), problems)

    def test_a_solution_that_breaks_a_requirement(self):
        problems = self.check(lambda raw: raw["versions"].__setitem__("http", "2.0.0"))
        self.assertEqual(problems, [])

    def test_a_solution_missing_a_package(self):
        problems = self.check(lambda raw: raw["versions"].pop("http"))
        self.assertTrue(any("does not include" in p for p in problems), problems)

    def test_a_solution_citing_a_release_that_does_not_exist(self):
        problems = self.check(lambda raw: raw["versions"].__setitem__("http", "9.0.0"))
        self.assertTrue(any("not in the registry" in p for p in problems), problems)

    def test_the_wrong_kind_of_file(self):
        self.assertTrue(audit_conflict(self.registry, self.solution))
        self.assertTrue(check_solution(self.solution_registry, self.conflict))

    def test_require_raises_with_a_list(self):
        raw = copy.deepcopy(self.conflict)
        raw["verdict"] = "absent"
        with self.assertRaises(ProofError) as caught:
            require_conflict(self.registry, raw)
        self.assertIn("  - ", caught.exception.render())
        self.assertTrue(caught.exception.notes)

    def test_require_solution_raises(self):
        raw = copy.deepcopy(self.solution)
        raw["versions"]["http"] = "9.0.0"
        with self.assertRaises(ProofError):
            require_solution(self.solution_registry, raw)


if __name__ == "__main__":
    unittest.main()

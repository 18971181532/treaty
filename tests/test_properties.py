"""Laws, checked over hundreds of cases rather than argued for in a comment.

Two things have to hold for this program to be worth anything:

* the range algebra agrees with set arithmetic, and
* every answer the solver gives survives the independent checker.

Neither is provable by example, so both are tested against a model.
"""

from __future__ import annotations

import random
import unittest

from treaty.audit import audit_conflict, check_solution
from treaty.explain import solution_to_wire, to_wire
from treaty.range import Range, Span, parse_range
from treaty.registry import Registry
from treaty.solver import solve
from treaty.version import Version, parse_version

NAMES = ["a", "b", "c", "d", "e"]
VERSIONS = ["1.0.0", "1.1.0", "2.0.0"]
DEMANDS = ["^1.0", "^2.0", ">=1.0", "*", "^1.1", "<2.0.0", ">=1.1, <2.0.0"]

# Bounds are drawn from these; the midpoints make sure a gap that lies
# strictly between two bounds still has a witness.
BOUNDS = ["0.9.0", "1.0.0", "1.2.0", "1.5.0", "2.0.0", "2.5.0", "3.0.0", "10.0.0"]
MIDPOINTS = ["0.1.0", "0.9.5", "1.1.0", "1.3.0", "1.6.0", "2.2.0", "2.6.0", "3.5.0", "5.0.0"]
OUTSIDE = ["99.0.0"]
UNIVERSE = sorted(parse_version(text) for text in BOUNDS + MIDPOINTS + OUTSIDE)


def random_span(rng: random.Random) -> Span:
    low = rng.choice([None] + [parse_version(text) for text in BOUNDS])
    high = rng.choice([None] + [parse_version(text) for text in BOUNDS])
    return Span(low, rng.random() < 0.6, high, rng.random() < 0.6)


def random_range(rng: random.Random) -> Range:
    return Range.of([random_span(rng) for _ in range(rng.randint(0, 3))])


def members(span_range: Range) -> set[Version]:
    return {version for version in UNIVERSE if span_range.contains(version)}


class RangeLaws(unittest.TestCase):
    def setUp(self):
        self.rng = random.Random(20261130)

    def test_intersection_is_the_intersection(self):
        for _ in range(120):
            left, right = random_range(self.rng), random_range(self.rng)
            self.assertEqual(
                members(left.intersect(right)), members(left) & members(right)
            )

    def test_union_is_the_union(self):
        for _ in range(120):
            left, right = random_range(self.rng), random_range(self.rng)
            self.assertEqual(
                members(left.union(right)), members(left) | members(right)
            )

    def test_complement_is_the_complement(self):
        for _ in range(120):
            span_range = random_range(self.rng)
            self.assertEqual(members(span_range.complement()), set(UNIVERSE) - members(span_range))

    def test_difference_is_the_difference(self):
        for _ in range(120):
            left, right = random_range(self.rng), random_range(self.rng)
            self.assertEqual(
                members(left.difference(right)), members(left) - members(right)
            )

    def test_subset_agrees_with_membership(self):
        for _ in range(120):
            left, right = random_range(self.rng), random_range(self.rng)
            self.assertEqual(
                left.is_subset_of(right), members(left) <= members(right)
            )

    def test_disjoint_agrees_with_membership(self):
        for _ in range(120):
            left, right = random_range(self.rng), random_range(self.rng)
            self.assertEqual(
                left.is_disjoint(right), not (members(left) & members(right))
            )

    def test_printing_and_reading_agree(self):
        for _ in range(120):
            span_range = random_range(self.rng)
            with self.subTest(text=str(span_range)):
                self.assertEqual(parse_range(str(span_range)), span_range)

    def test_intersection_is_idempotent(self):
        for _ in range(60):
            span_range = random_range(self.rng)
            self.assertEqual(span_range.intersect(span_range), span_range)


class SolverLaws(unittest.TestCase):
    def setUp(self):
        self.rng = random.Random(424242)

    def random_registry(self) -> Registry:
        rng = self.rng
        lines: list[str] = []
        for name in NAMES[: rng.randint(2, 5)]:
            lines.append(f"pkg {name}")
            for version in VERSIONS[: rng.randint(1, 3)]:
                lines.append(f"  {version}")
                for target in NAMES:
                    if target == name:
                        continue
                    if rng.random() < 0.25:
                        lines.append(f"    needs {target} {rng.choice(DEMANDS)}")
        return Registry.parse("\n".join(lines))

    def test_every_answer_survives_the_independent_checker(self):
        for _ in range(80):
            registry = self.random_registry()
            outcome, _ = solve(registry, "a", parse_range("*"))
            if outcome.ok:
                wire = solution_to_wire(outcome.versions, "a", parse_range("*"))
                self.assertEqual(check_solution(registry, wire), [], registry.to_text())
            else:
                wire = to_wire(outcome.conflict, "a", parse_range("*"))
                self.assertEqual(audit_conflict(registry, wire), [], registry.to_text())

    def test_a_solution_names_only_reachable_packages(self):
        for _ in range(40):
            registry = self.random_registry()
            outcome, _ = solve(registry, "a", parse_range("*"))
            if not outcome.ok:
                continue
            reachable = {"a"}
            changed = True
            while changed:
                changed = False
                for name in list(reachable):
                    version = outcome.versions.get(name)
                    release = registry.release(name, version) if version else None
                    if release is None:
                        continue
                    for dependency in release.dependencies:
                        if dependency.package not in reachable:
                            reachable.add(dependency.package)
                            changed = True
            self.assertEqual(set(outcome.versions), reachable)


if __name__ == "__main__":
    unittest.main()

"""What the failure looks like on screen."""

from __future__ import annotations

import unittest

from treaty.explain import (
    render_conflict,
    render_solution,
    render_tree,
    solution_to_wire,
    to_wire,
    verdict,
)
from treaty.range import Range, parse_range
from treaty.registry import Registry
from treaty.solver import solve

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

PLAIN = """
pkg app
  1.0.0
    needs http ^2.0
pkg http
  2.1.0
    needs tls ^1.0
pkg tls
  1.0.0
"""


def conflict_of(text: str):
    registry = Registry.parse(text)
    outcome, _ = solve(registry, "app", Range.any())
    assert outcome.conflict is not None
    return registry, outcome.conflict


class ConflictText(unittest.TestCase):
    def setUp(self):
        self.registry, self.conflict = conflict_of(DIAMOND)

    def test_the_header_names_the_package(self):
        text = render_conflict(self.conflict, self.registry)
        self.assertIn("no version of base can be chosen", text)

    def test_both_requirements_are_shown(self):
        text = render_conflict(self.conflict, self.registry)
        self.assertIn("left 1.0.0", text)
        self.assertIn("right 1.0.0", text)
        self.assertIn(">=1.0.0, <2.0.0", text)
        self.assertIn(">=2.0.0, <3.0.0", text)

    def test_the_remainder_is_called_nothing(self):
        text = render_conflict(self.conflict, self.registry)
        self.assertIn("what remains", text)
        self.assertIn("nothing", text)

    def test_the_chain_back_to_the_root_is_shown(self):
        text = render_conflict(self.conflict, self.registry)
        self.assertIn("how those versions were chosen", text)
        self.assertIn("the root needs app", text)

    def test_verdicts_read_as_sentences(self):
        for kind, fragment in (
            ("disjoint", "nothing"),
            ("absent", "nothing published"),
            ("missing", "no such package"),
            ("stale", "was chosen before"),
        ):
            self.conflict.kind = kind
            with self.subTest(kind=kind):
                self.assertIn(fragment, verdict(self.conflict))

    def test_a_missing_package_lists_what_exists(self):
        registry, conflict = conflict_of("pkg app\n  1.0.0\n    needs ghost ^1.0\n")
        text = render_conflict(conflict, registry)
        self.assertIn("not in this registry", text)


class SolutionText(unittest.TestCase):
    def setUp(self):
        self.registry = Registry.parse(PLAIN)
        self.outcome, _ = solve(self.registry, "app", Range.any())

    def test_every_package_is_listed(self):
        text = render_solution(self.outcome.versions, "app", self.registry)
        for name in ("app", "http", "tls"):
            self.assertIn(name, text)

    def test_the_root_is_marked(self):
        text = render_solution(self.outcome.versions, "app", self.registry)
        self.assertIn("(root)", text)

    def test_the_tree_shows_the_edges(self):
        text = render_tree(self.outcome.versions, "app", self.registry)
        self.assertIn("http 2.1.0", text)
        self.assertIn("tls 1.0.0", text)
        self.assertIn("└─", text)

    def test_a_cycle_is_marked_not_followed(self):
        registry = Registry.parse(
            "pkg app\n  1.0.0\n    needs a ^1.0\npkg a\n  1.0.0\n    needs app ^1.0\n"
        )
        outcome, _ = solve(registry, "app", Range.any())
        text = render_tree(outcome.versions, "app", registry)
        self.assertIn("shown above", text)


class Wire(unittest.TestCase):
    def test_a_solution_round_trips_its_packages(self):
        registry = Registry.parse(PLAIN)
        outcome, _ = solve(registry, "app", Range.any())
        wire = solution_to_wire(outcome.versions, "app", Range.any())
        self.assertEqual(wire["kind"], "solution")
        self.assertEqual(wire["versions"]["http"], "2.1.0")

    def test_a_conflict_carries_its_demands(self):
        registry, conflict = conflict_of(DIAMOND)
        wire = to_wire(conflict, "app", parse_range("*"))
        self.assertEqual(wire["kind"], "conflict")
        self.assertEqual(wire["target"], "base")
        self.assertEqual(len(wire["demands"]), 2)
        self.assertEqual(wire["combined"], "<none>")


if __name__ == "__main__":
    unittest.main()

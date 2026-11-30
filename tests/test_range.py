"""Range arithmetic, which is where a resolver is usually quietly wrong."""

from __future__ import annotations

import unittest

from treaty.errors import RangeError
from treaty.range import Range, Span, parse_range
from treaty.version import Version, parse_version


def v(text: str) -> Version:
    return parse_version(text)


class Parsing(unittest.TestCase):
    def check(self, text: str, expected: str) -> None:
        self.assertEqual(str(parse_range(text)), expected, text)

    def test_caret(self):
        self.check("^1.2.3", ">=1.2.3, <2.0.0")
        self.check("^1.2", ">=1.2.0, <2.0.0")
        self.check("^1", ">=1.0.0, <2.0.0")

    def test_caret_below_one(self):
        self.check("^0.2.3", ">=0.2.3, <0.3.0")
        self.check("^0.0.3", ">=0.0.3, <0.0.4")
        self.check("^0.0", ">=0.0.0, <0.1.0")
        self.check("^0", ">=0.0.0, <1.0.0")
        self.check("^0.0.0", ">=0.0.0, <0.0.1")

    def test_tilde(self):
        self.check("~1.2.3", ">=1.2.3, <1.3.0")
        self.check("~1.2", ">=1.2.0, <1.3.0")
        self.check("~1", ">=1.0.0, <2.0.0")

    def test_bare_versions(self):
        self.check("1.2.3", "=1.2.3")
        self.check("1.2", ">=1.2.0, <1.3.0")
        self.check("1", ">=1.0.0, <2.0.0")
        self.check("1.2.x", ">=1.2.0, <1.3.0")
        self.check("1.*", ">=1.0.0, <2.0.0")

    def test_comparators(self):
        self.check(">=1.2.3", ">=1.2.3")
        self.check(">1.2.3", ">1.2.3")
        self.check("<2.0.0", "<2.0.0")
        self.check("<=2.0.0", "<=2.0.0")
        self.check("=1.2.3", "=1.2.3")

    def test_partial_versions_with_comparators(self):
        self.check(">=1.2", ">=1.2.0")
        self.check(">1.2", ">=1.3.0")
        self.check("<1.2", "<1.2.0")
        self.check("<=1.2", "<1.3.0")

    def test_conjunction_with_space_or_comma(self):
        self.check(">=1.0.0 <2.0.0", ">=1.0.0, <2.0.0")
        self.check(">=1.0.0, <2.0.0", ">=1.0.0, <2.0.0")

    def test_hyphen_range(self):
        self.check("1.2.3 - 2.0.0", ">=1.2.3, <=2.0.0")
        self.check("1.2 - 2.0", ">=1.2.0, <2.1.0")

    def test_disjunction(self):
        self.check("^1.0 || ^2.0", ">=1.0.0, <3.0.0")
        self.check("<1.0.0 || >=3.0.0", "<1.0.0 || >=3.0.0")

    def test_wildcard(self):
        self.check("*", "*")
        self.check("x", "*")

    def test_prerelease_bounds(self):
        self.check(">=2.0.0-rc.1", ">=2.0.0-rc.1")
        self.check("2.0.0-rc.1", "=2.0.0-rc.1")

    def test_the_empty_range_can_be_read_back(self):
        self.assertEqual(parse_range("<none>"), Range.none())

    def test_errors(self):
        for text in ("", ">=", "1.2.3.4", "abc", ">=1.0.0 <", "1.2.3-"):
            with self.subTest(text=text):
                with self.assertRaises(RangeError):
                    parse_range(text)


class Membership(unittest.TestCase):
    def test_contains(self):
        span = parse_range("^1.2.3")
        self.assertFalse(span.contains(v("1.2.2")))
        self.assertTrue(span.contains(v("1.2.3")))
        self.assertTrue(span.contains(v("1.9.0")))
        self.assertFalse(span.contains(v("2.0.0")))

    def test_a_prerelease_needs_a_prerelease_bound(self):
        self.assertFalse(parse_range("^2.0").admits(v("2.1.0-beta.1")))
        self.assertTrue(parse_range("^2.0").admits(v("2.1.0")))
        self.assertTrue(parse_range(">=2.0.0-rc.1").admits(v("2.0.0-rc.2")))
        self.assertFalse(parse_range(">=2.0.0-rc.1").admits(v("2.1.0-rc.2")))

    def test_an_exact_prerelease_is_a_candidate(self):
        self.assertTrue(parse_range("=2.0.0-rc.1").admits(v("2.0.0-rc.1")))
        self.assertFalse(parse_range("=2.0.0-rc.1").admits(v("2.0.0-rc.2")))

    def test_version_in_range_operator(self):
        self.assertIn(v("1.5.0"), parse_range("^1.0"))


class Algebra(unittest.TestCase):
    def test_intersection_of_disjoint_ranges_is_empty(self):
        self.assertTrue(parse_range("^1.0").intersect(parse_range("^2.0")).is_empty())

    def test_intersection(self):
        self.assertEqual(
            str(parse_range(">=1.2").intersect(parse_range("<1.5"))), ">=1.2.0, <1.5.0"
        )

    def test_union_merges_touching_spans(self):
        self.assertEqual(
            str(parse_range("<1.0.0").union(parse_range(">=1.0.0"))), "*"
        )

    def test_union_keeps_a_hole(self):
        self.assertEqual(
            str(parse_range("<1.0.0").union(parse_range(">1.0.0"))),
            "<1.0.0 || >1.0.0",
        )

    def test_complement(self):
        self.assertEqual(str(parse_range("^1.0").complement()), "<1.0.0 || >=2.0.0")
        self.assertEqual(parse_range("*").complement(), Range.none())
        self.assertEqual(Range.none().complement(), parse_range("*"))

    def test_difference(self):
        self.assertEqual(str(parse_range("^1.0").difference(parse_range("^1.2"))),
                         ">=1.0.0, <1.2.0")

    def test_subset(self):
        self.assertTrue(parse_range("^1.2").is_subset_of(parse_range("^1.0")))
        self.assertFalse(parse_range("^1.0").is_subset_of(parse_range("^1.2")))
        self.assertTrue(Range.none().is_subset_of(parse_range("^1.0")))
        self.assertTrue(parse_range("^1.0").is_subset_of(parse_range("*")))

    def test_subset_at_a_shared_open_boundary(self):
        self.assertTrue(parse_range(">=1.0.0, <2.0.0").is_subset_of(parse_range(">=1.0.0")))
        self.assertFalse(parse_range(">1.0.0").is_subset_of(parse_range(">=1.0.0, <2.0.0")))

    def test_disjoint(self):
        self.assertTrue(parse_range("<1.0.0").is_disjoint(parse_range(">=1.0.0")))
        self.assertFalse(parse_range("<=1.0.0").is_disjoint(parse_range(">=1.0.0")))

    def test_exact(self):
        self.assertEqual(parse_range("=1.2.3").exact(), v("1.2.3"))
        self.assertIsNone(parse_range("^1.2.3").exact())

    def test_equality_is_structural(self):
        self.assertEqual(parse_range("^1.0"), parse_range(">=1.0.0, <2.0.0"))
        self.assertNotEqual(parse_range("^1.0"), parse_range("^1.1"))

    def test_empty_and_any(self):
        self.assertTrue(Range.none().is_empty())
        self.assertFalse(parse_range("*").is_empty())
        self.assertTrue(parse_range("*").is_any())
        self.assertFalse(parse_range("^1.0").is_any())

    def test_not_equal_is_a_hole(self):
        r = parse_range(">=1.0, <2.0, !=1.5.0")
        self.assertTrue(r.contains(v("1.5.1")))
        self.assertFalse(r.contains(v("1.5.0")))
        self.assertFalse(r.contains(v("2.0.0")))

    def test_not_equal_on_a_partial_version_removes_the_whole_series(self):
        r = parse_range("!=1.5")
        self.assertFalse(r.contains(v("1.5.0")))
        self.assertFalse(r.contains(v("1.5.9")))
        self.assertTrue(r.contains(v("1.6.0")))

    def test_not_equal_of_everything_is_nothing(self):
        self.assertTrue(parse_range("!=*").is_empty())

    def test_open_and_closed_bounds_are_not_merged(self):
        left = Range.of([Span(v("1.0.0"), True, v("2.0.0"), False)])
        right = Range.of([Span(v("2.0.0"), False, v("3.0.0"), True)])
        self.assertEqual(len(left.union(right).spans), 2)


if __name__ == "__main__":
    unittest.main()

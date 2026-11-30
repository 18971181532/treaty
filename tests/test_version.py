"""The version order is the foundation; if it is wrong, nothing above it means anything."""

from __future__ import annotations

import unittest

from treaty.errors import VersionError
from treaty.version import Version, parse_version


class Parsing(unittest.TestCase):
    def test_plain(self):
        version = parse_version("1.2.3")
        self.assertEqual((version.major, version.minor, version.patch), (1, 2, 3))
        self.assertEqual(version.prerelease, ())
        self.assertFalse(version.is_prerelease)

    def test_prerelease(self):
        version = parse_version("2.0.0-rc.1")
        self.assertEqual(version.prerelease, ("rc", "1"))
        self.assertTrue(version.is_prerelease)
        self.assertEqual(version.release, (2, 0, 0))

    def test_surrounding_space_is_not_part_of_it(self):
        self.assertEqual(parse_version("  1.0.0  "), Version(1, 0, 0))

    def test_zero_is_a_version(self):
        self.assertEqual(parse_version("0.0.0"), Version(0, 0, 0))

    def test_large_numbers_are_fine(self):
        self.assertEqual(parse_version("20260101.5.0").major, 20260101)

    def test_two_parts_is_not_a_version(self):
        with self.assertRaises(VersionError) as caught:
            parse_version("1.2")
        self.assertIn("three parts", caught.exception.hint)

    def test_a_leading_v_is_refused_with_advice(self):
        with self.assertRaises(VersionError) as caught:
            parse_version("v1.2.3")
        self.assertIn("1.2.3", caught.exception.hint)

    def test_build_metadata_is_refused_because_it_does_not_order(self):
        with self.assertRaises(VersionError) as caught:
            parse_version("1.2.3+build.7")
        self.assertIn("precedence", caught.exception.hint)

    def test_leading_zero_in_a_number_is_refused(self):
        with self.assertRaises(VersionError):
            parse_version("01.0.0")

    def test_leading_zero_in_a_numeric_prerelease_is_refused(self):
        with self.assertRaises(VersionError) as caught:
            parse_version("1.0.0-01")
        self.assertIn("leading zero", caught.exception.message)

    def test_empty_is_refused(self):
        with self.assertRaises(VersionError) as caught:
            parse_version("   ")
        self.assertIn("empty", caught.exception.message)

    def test_a_stray_dash_is_refused(self):
        with self.assertRaises(VersionError):
            parse_version("1.0.0-")


class Ordering(unittest.TestCase):
    def test_the_example_from_the_specification(self):
        chain = [
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-alpha.beta",
            "1.0.0-beta",
            "1.0.0-beta.2",
            "1.0.0-beta.11",
            "1.0.0-rc.1",
            "1.0.0",
        ]
        versions = [parse_version(text) for text in chain]
        self.assertEqual(versions, sorted(versions))
        for left, right in zip(versions, versions[1:]):
            self.assertLess(left, right)
            self.assertGreater(right, left)

    def test_numeric_tags_compare_as_numbers(self):
        self.assertLess(parse_version("1.0.0-beta.2"), parse_version("1.0.0-beta.11"))

    def test_numbers_sort_before_words(self):
        self.assertLess(parse_version("1.0.0-1"), parse_version("1.0.0-alpha"))

    def test_a_release_beats_its_own_prereleases(self):
        self.assertLess(parse_version("3.4.5-rc.9"), parse_version("3.4.5"))

    def test_more_tags_beat_fewer_when_the_prefix_matches(self):
        self.assertLess(parse_version("1.0.0-alpha"), parse_version("1.0.0-alpha.0"))

    def test_equality_is_structural(self):
        self.assertEqual(parse_version("1.2.3-rc.1"), parse_version("1.2.3-rc.1"))
        self.assertNotEqual(parse_version("1.2.3"), parse_version("1.2.4"))

    def test_versions_work_as_dictionary_keys(self):
        table = {parse_version("1.0.0"): "one", parse_version("1.0.1"): "two"}
        self.assertEqual(table[parse_version("1.0.1")], "two")

    def test_bumping_drops_the_prerelease(self):
        self.assertEqual(parse_version("1.2.3-rc.1").next_patch(), Version(1, 2, 4))
        self.assertEqual(parse_version("1.2.3").next_minor(), Version(1, 3, 0))
        self.assertEqual(parse_version("1.2.3").next_major(), Version(2, 0, 0))

    def test_printing_round_trips(self):
        for text in ("0.0.0", "1.2.3", "1.2.3-rc.1", "10.20.30-alpha.beta.7"):
            self.assertEqual(str(parse_version(text)), text)


if __name__ == "__main__":
    unittest.main()

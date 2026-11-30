"""Reading a registry, and refusing to guess when it does not make sense."""

from __future__ import annotations

import unittest

from treaty.errors import RegistryError
from treaty.range import parse_range
from treaty.registry import Registry
from treaty.version import Version

SAMPLE = """
# a comment on its own
pkg app
  1.0.0
    needs http ^2.0
    needs json ^1.0   # trailing comments are fine
  1.1.0
    needs http ^2.1

pkg http
  1.0.0
  2.0.0
  2.1.0 yanked

pkg json
  1.4.0
"""


class Reading(unittest.TestCase):
    def setUp(self):
        self.registry = Registry.parse(SAMPLE, "sample")

    def test_packages(self):
        self.assertEqual(self.registry.names(), ["app", "http", "json"])

    def test_versions_come_back_newest_first(self):
        self.assertEqual(
            [str(v) for v in self.registry.versions("app")], ["1.1.0", "1.0.0"]
        )

    def test_dependencies(self):
        release = self.registry.release("app", Version(1, 0, 0))
        self.assertIsNotNone(release)
        self.assertEqual([d.package for d in release.dependencies], ["http", "json"])
        self.assertEqual(release.needs("http"), parse_range("^2.0"))
        self.assertIsNone(release.needs("tls"))

    def test_yanked_flag(self):
        self.assertTrue(self.registry.release("http", Version(2, 1, 0)).yanked)
        self.assertFalse(self.registry.release("http", Version(2, 0, 0)).yanked)

    def test_line_numbers_are_recorded(self):
        self.assertEqual(self.registry.package("app").line, 3)

    def test_unknown_package_is_not_an_error(self):
        self.assertIsNone(self.registry.package("nope"))
        self.assertEqual(self.registry.versions("nope"), [])
        self.assertIsNone(self.registry.release("nope", Version(1, 0, 0)))


class Selecting(unittest.TestCase):
    def setUp(self):
        self.registry = Registry.parse(SAMPLE)

    def test_newest_first(self):
        self.assertEqual(
            [str(v) for v in self.registry.select("http", parse_range("^2.0"))],
            ["2.0.0"],
        )

    def test_yanked_versions_are_not_candidates(self):
        self.assertEqual(
            [str(v) for v in self.registry.select("http", parse_range("=2.1.0"))], []
        )

    def test_a_lock_can_keep_a_yanked_version(self):
        self.assertEqual(
            [
                str(v)
                for v in self.registry.select(
                    "http", parse_range("=2.1.0"), locked=Version(2, 1, 0)
                )
            ],
            ["2.1.0"],
        )

    def test_a_missing_package_selects_nothing(self):
        self.assertEqual(self.registry.select("nope", parse_range("*")), [])


class Refusing(unittest.TestCase):
    def broken(self, text: str) -> RegistryError:
        with self.assertRaises(RegistryError) as caught:
            Registry.parse(text, "broken")
        return caught.exception

    def test_indented_line_without_a_package(self):
        error = self.broken("  1.0.0")
        self.assertIn("broken:1", error.message)

    def test_a_package_needs_a_name(self):
        self.assertIn("needs a name", self.broken("pkg ").message)

    def test_a_bad_name_is_refused(self):
        self.assertIn("not allowed", self.broken("pkg app/1").message)

    def test_a_package_declared_twice(self):
        error = self.broken("pkg app\n  1.0.0\npkg app\n  2.0.0")
        self.assertIn("twice", error.message)
        self.assertIn("line 1", error.hint)

    def test_a_version_published_twice(self):
        self.assertIn("twice", self.broken("pkg app\n  1.0.0\n  1.0.0").message)

    def test_a_requirement_before_any_version(self):
        self.assertIn("before any version", self.broken("pkg app\n    needs x ^1.0").message)

    def test_two_requirements_on_one_package(self):
        error = self.broken(
            "pkg app\n  1.0.0\n    needs x ^1.0\n    needs x ^2.0"
        )
        self.assertIn("already has a requirement", error.message)

    def test_a_requirement_without_a_package(self):
        self.assertIn("needs a package", self.broken("pkg app\n  1.0.0\n    needs").message)

    def test_a_requirement_with_a_bad_range(self):
        self.assertIn("too many parts", self.broken("pkg app\n  1.0.0\n    needs x 1.2.3.4").message)

    def test_a_requirement_that_can_never_be_met(self):
        self.assertIn("never be met", self.broken("pkg app\n  1.0.0\n    needs x >1.0.0, <1.0.0").message)

    def test_a_line_that_is_neither_version_nor_requirement(self):
        self.assertIn("expected a version", self.broken("pkg app\n  1.0.0 1.0.1").message)

    def test_a_line_at_the_margin_that_is_not_a_package(self):
        self.assertIn("package header", self.broken("app\n  1.0.0").message)


class Writing(unittest.TestCase):
    def test_round_trip(self):
        original = Registry.parse(SAMPLE)
        again = Registry.parse(original.to_text())
        self.assertEqual(again.names(), original.names())
        for name in original.names():
            for version in original.versions(name):
                left = original.release(name, version)
                right = again.release(name, version)
                self.assertEqual(left.dependencies, right.dependencies)
                self.assertEqual(left.yanked, right.yanked)

    def test_output_is_canonical(self):
        registry = Registry.parse("pkg b\n  1.0.0\npkg a\n  2.0.0\n  1.0.0")
        self.assertEqual(registry.to_text(), "pkg a\n  1.0.0\n  2.0.0\n\npkg b\n  1.0.0\n")

    def test_copy_is_independent(self):
        registry = Registry.parse(SAMPLE)
        clone = registry.copy()
        clone.packages["app"].releases[Version(9, 9, 9)] = None
        self.assertNotIn(Version(9, 9, 9), registry.packages["app"].releases)


if __name__ == "__main__":
    unittest.main()

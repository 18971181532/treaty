"""The lockfile: a decision written down, not a constraint imposed."""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from treaty.errors import TreatyError
from treaty.range import Range
from treaty.registry import Registry
from treaty.solver import solve
from treaty.version import Version

import treaty.lock as lock

REGISTRY = """
pkg app
  1.0.0
    needs http ^2.0
pkg http
  2.0.0
  2.1.0
  2.2.0
"""


class RoundTrip(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "treaty.lock")

    def tearDown(self):
        self.dir.cleanup()

    def test_write_then_read_gives_back_the_same_versions(self):
        versions = {"app": Version(1, 0, 0), "http": Version(2, 1, 0)}
        lock.write(self.path, "app", versions)
        self.assertEqual(lock.read(self.path), versions)

    def test_the_file_records_the_format_and_the_root(self):
        lock.write(self.path, "app", {"app": Version(1, 0, 0)})
        with open(self.path, encoding="utf-8") as handle:
            raw = json.load(handle)
        self.assertEqual(raw["treaty"], lock.FORMAT)
        self.assertEqual(raw["root"], "app")

    def test_the_names_are_sorted_so_the_diff_is_stable(self):
        lock.write(self.path, "app", {"z": Version(1, 0, 0), "a": Version(1, 0, 0)})
        with open(self.path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertLess(text.index('"a"'), text.index('"z"'))

    def test_the_file_ends_with_a_newline(self):
        lock.write(self.path, "app", {})
        with open(self.path, encoding="utf-8") as handle:
            self.assertTrue(handle.read().endswith("\n"))


class Refusals(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "treaty.lock")

    def tearDown(self):
        self.dir.cleanup()

    def test_a_missing_lockfile_says_so(self):
        with self.assertRaises(TreatyError) as caught:
            lock.read(self.path)
        self.assertIn("no lockfile", caught.exception.message)

    def test_broken_json_names_the_line(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write('{"treaty": 1,')
        with self.assertRaises(TreatyError) as caught:
            lock.read(self.path)
        self.assertIn("not valid JSON", caught.exception.message)

    def test_a_json_file_that_is_not_a_lockfile_is_refused(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"dependencies": []}, handle)
        with self.assertRaises(TreatyError) as caught:
            lock.read(self.path)
        self.assertIn("not a treaty lockfile", caught.exception.message)

    def test_a_future_format_is_refused_rather_than_guessed(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"treaty": lock.FORMAT + 1, "versions": {}}, handle)
        with self.assertRaises(TreatyError):
            lock.read(self.path)

    def test_an_unparsable_version_is_refused(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"treaty": lock.FORMAT, "versions": {"http": "two"}}, handle)
        with self.assertRaises(TreatyError):
            lock.read(self.path)


class APinIsNotAnOrder(unittest.TestCase):
    def test_the_locked_version_is_preferred_when_it_still_fits(self):
        registry = Registry.parse(REGISTRY)
        pinned, _ = solve(registry, "app", Range.any(), locked={"http": Version(2, 0, 0)})
        self.assertEqual(pinned.versions["http"], Version(2, 0, 0))

    def test_a_stale_pin_loses_to_a_new_requirement(self):
        registry = Registry.parse(
            "pkg app\n  1.0.0\n    needs http ^2.2\npkg http\n  2.0.0\n  2.2.0\n"
        )
        pinned, _ = solve(registry, "app", Range.any(), locked={"http": Version(2, 0, 0)})
        self.assertEqual(pinned.versions["http"], Version(2, 2, 0))

    def test_a_pin_for_a_package_nobody_asks_for_changes_nothing(self):
        registry = Registry.parse(REGISTRY)
        pinned, _ = solve(registry, "app", Range.any(), locked={"ghost": Version(9, 0, 0)})
        self.assertNotIn("ghost", pinned.versions)

    def test_a_pin_naming_a_version_that_does_not_exist_is_ignored(self):
        registry = Registry.parse(REGISTRY)
        pinned, _ = solve(registry, "app", Range.any(), locked={"http": Version(7, 0, 0)})
        self.assertEqual(pinned.versions["http"], Version(2, 2, 0))


if __name__ == "__main__":
    unittest.main()

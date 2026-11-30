#!/usr/bin/env python3
"""Run the whole suite from a checkout, with nothing installed.

    python run_tests.py
    python run_tests.py -v
"""

from __future__ import annotations

import sys
import unittest


def main() -> int:
    loader = unittest.TestLoader()
    suite = loader.discover("tests", top_level_dir=".")
    runner = unittest.TextTestRunner(verbosity=2 if "-v" in sys.argv else 1)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())

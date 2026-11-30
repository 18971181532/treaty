#!/usr/bin/env python3
"""Run every built-in scenario and check the answers against the table.

    python run_demos.py

Exit code 0 means the resolver still agrees with what the README claims.
"""

from __future__ import annotations

import sys

from treaty.cli import main

if __name__ == "__main__":
    sys.exit(main(["demo", *sys.argv[1:]]))

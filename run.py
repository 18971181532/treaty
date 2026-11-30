#!/usr/bin/env python3
"""Run treaty from a checkout, with nothing installed.

    python run.py solve examples/plain.treaty app
"""

from __future__ import annotations

import sys

from treaty.cli import main

if __name__ == "__main__":
    sys.exit(main())

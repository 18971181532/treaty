#!/usr/bin/env python3
"""How much work a resolution takes, on registries nobody hand-tuned.

The point is not a benchmark score.  It is that the numbers in the README are
numbers somebody can reproduce, on a generator that is written down rather than
described: five versions per package, two dependencies per version, ranges that
usually fit and sometimes do not.

    python examples/bench.py
    python examples/bench.py 100
"""

from __future__ import annotations

import pathlib
import random
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from treaty.range import Range  # noqa: E402
from treaty.registry import Registry  # noqa: E402
from treaty.solver import solve  # noqa: E402


def build(packages: int, seed: int = 7) -> Registry:
    """A random but reproducible registry: p0 depends on later packages only."""
    rng = random.Random(seed)
    lines: list[str] = []
    for index in range(packages):
        lines.append(f"pkg p{index}")
        for version in range(1, 6):
            lines.append(f"  {version}.0.0")
            later = list(range(index + 1, packages))
            for target in rng.sample(later, min(2, len(later))):
                low = rng.randint(1, version)
                lines.append(f"    needs p{target} >={low}.0.0, <={low + 1}.0.0")
    return Registry.parse("\n".join(lines))


def main(argv: list[str]) -> int:
    sizes = [int(argv[1])] if len(argv) > 1 else [20, 40, 60, 100]
    print("  packages   result     choices   dead ends   backjumps      time")
    for size in sizes:
        registry = build(size)
        start = time.perf_counter()
        outcome, solver = solve(registry, "p0", Range.any())
        elapsed = (time.perf_counter() - start) * 1000
        print(
            f"  {size:>8}   {'solved' if outcome.ok else 'conflict':<8}"
            f" {solver.stats['nodes']:>9} {solver.stats['conflicts']:>11}"
            f" {solver.stats['backjumps']:>11}  {elapsed:>7.1f} ms"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

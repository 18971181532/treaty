"""treaty -- resolve a dependency graph, or explain why it cannot be resolved.

The pieces, in the order the data flows:

    version   one release, in the SemVer order
    range     a set of releases, and the arithmetic on those sets
    registry  what exists, parsed from a plain text file
    solver    the search, the dead ends it finds, and what it blames
    explain   a dead end as a table of demands and a chain of choices
    audit     a check that the dead end really is one
    repair    the smallest amendment that would have avoided it
"""

from .range import Range, parse_range
from .registry import Dependency, Package, Registry, Release
from .solver import Conflict, Demand, Outcome, Solver, solve
from .version import Version, parse_version

__all__ = [
    "Conflict",
    "Demand",
    "Dependency",
    "Outcome",
    "Package",
    "Range",
    "Registry",
    "Release",
    "Solver",
    "Version",
    "parse_range",
    "parse_version",
    "solve",
]

__version__ = "1.0.0"

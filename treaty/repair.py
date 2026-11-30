"""The smallest amendment that would have avoided the whole argument.

A failed resolution tells you what is wrong but not what to do about it.  The
usual advice -- "loosen a constraint" -- is useless without saying which one,
and the usual guess -- "use an older version of something" -- is how people
end up with three-year-old dependencies.

So this module treats repair as a search in the same way the solver treats
resolution as a search.  The candidates come from the conflict itself: every
requirement in it is a sentence that could have been written differently.
Each candidate is applied, the resolver is run again, and only an amendment
that actually produces a working set of versions is reported.

The order is the point.  One edit is tried before two, and every single edit
is tried before any pair, so "the smallest change" is not an opinion.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, replace

from .range import Range
from .registry import Package, Registry, Release
from .solver import ROOT, Conflict, Demand, Outcome, solve
from .version import Version

MAX_CANDIDATES = 48
PER_DEMAND = 4
KINDS = ("unyank", "relax", "publish", "drop")


@dataclass(frozen=True)
class Edit:
    kind: str  # unyank | relax | publish | drop
    text: str
    package: str
    version: Version | None = None
    target: str = ""
    new: Range | None = None

    def apply(self, registry: Registry) -> Registry:
        if self.kind not in KINDS:
            raise ValueError(f"unknown edit {self.kind!r}")

        clone = registry.copy()
        if self.kind == "publish":
            # The whole point of this edit is that the package is not there, so
            # the package has to be conjured as well as the release.
            package = clone.packages.get(self.package)
            if package is None:
                package = Package(self.package)
                clone.packages[self.package] = package
            package.releases[self.version] = Release(self.version, ())
            return clone

        package = clone.packages[self.package]
        release = package.releases[self.version]
        if self.kind == "unyank":
            package.releases[self.version] = replace(release, yanked=False)
            return clone

        if self.kind == "relax":
            dependencies = tuple(
                replace(dependency, span=self.new)
                if dependency.package == self.target
                else dependency
                for dependency in release.dependencies
            )
            package.releases[self.version] = replace(release, dependencies=dependencies)
            return clone

        if self.kind == "drop":
            dependencies = tuple(
                dependency
                for dependency in release.dependencies
                if dependency.package != self.target
            )
            package.releases[self.version] = replace(release, dependencies=dependencies)
            return clone


@dataclass
class Repair:
    edits: tuple[Edit, ...]
    outcome: Outcome | None
    tried: int
    complete: bool
    candidates: int = 0

    @property
    def found(self) -> bool:
        return self.outcome is not None


def _rank(edit: Edit) -> tuple[int, str]:
    order = {"unyank": 0, "relax": 1, "publish": 2, "drop": 3}
    return (order.get(edit.kind, 9), edit.text)


def _sentences(registry: Registry, conflict: Conflict) -> list:
    """Every requirement on the disputed package that could be reworded.

    The conflict lists the requirements the resolver had seen when it gave up,
    which for an ``absent`` dead end is only the first one it tripped over.
    Whoever else in the registry asks for the same package is just as much part
    of the argument, so they are gathered too -- otherwise the search would
    "repair" a conflict by loosening a requirement that was never the problem
    and then fail for a reason it never looked at.
    """
    target = conflict.target
    seen: set[tuple[str, Version]] = set()
    out: list[Demand] = []

    def take(demand: Demand) -> None:
        key = (demand.package, demand.version)
        if demand.package == ROOT or key in seen:
            return
        seen.add(key)
        out.append(demand)

    for demand in conflict.demands:
        take(demand)

    for name in sorted(registry.names()):
        package = registry.package(name)
        assert package is not None
        for release in package.ordered(reverse=True):
            span = release.needs(target)
            if span is not None:
                take(Demand(name, release.version, target, span))
    return out


def candidates(registry: Registry, conflict: Conflict) -> list[Edit]:
    target = conflict.target
    demands = _sentences(registry, conflict)
    out: list[Edit] = []

    package = registry.package(target)
    if package is None:
        suggested = _suggest(conflict.combined)
        if suggested is not None:
            out.append(
                Edit(
                    "publish",
                    f"publish {target} {suggested}",
                    package=target,
                    version=suggested,
                )
            )
        return out

    yanked = [
        version
        for version in sorted(package.releases, reverse=True)
        if package.releases[version].yanked and conflict.combined.admits(version)
    ]
    for version in yanked[:PER_DEMAND]:
        out.append(
            Edit(
                "unyank",
                f"{target} {version}: un-yank it",
                package=target,
                version=version,
            )
        )

    versions = sorted(package.releases, reverse=True)
    for demand in demands:
        release = registry.release(demand.package, demand.version)
        if release is None:
            continue
        outside = [version for version in versions if not demand.span.admits(version)]
        if outside:
            outside.sort(reverse=True)
            outside.sort(
                key=lambda version: sum(
                    1 for other in conflict.demands if other.span.admits(version)
                ),
                reverse=True,
            )
            for version in outside[:PER_DEMAND]:
                widened = demand.span.union(Range.point(version))
                out.append(
                    Edit(
                        "relax",
                        f"{demand.package} {demand.version}: also accept {target} {version}",
                        package=demand.package,
                        version=demand.version,
                        target=target,
                        new=widened,
                    )
                )
        if len(release.dependencies) > 0:
            out.append(
                Edit(
                    "drop",
                    f"{demand.package} {demand.version}: stop requiring {target}",
                    package=demand.package,
                    version=demand.version,
                    target=target,
                )
            )

    seen: set[str] = set()
    unique: list[Edit] = []
    for edit in sorted(out, key=_rank):
        if edit.text in seen:
            continue
        seen.add(edit.text)
        unique.append(edit)
    return unique[:MAX_CANDIDATES]


def _suggest(span: Range) -> Version | None:
    for candidate in (Version(1, 0, 0),):
        if span.admits(candidate):
            return candidate
    for piece in span.spans:
        if piece.low is not None and span.admits(piece.low):
            return piece.low
    return None


def search(
    registry: Registry,
    root: str,
    span: Range,
    *,
    max_edits: int = 2,
    limit: int = 600,
) -> Repair:
    base, _ = solve(registry, root, span)
    if base.ok:
        return Repair((), base, 0, True, 0)

    assert base.conflict is not None
    options = candidates(registry, base.conflict)
    for size in range(1, max_edits + 1):
        tried = 0
        for combination in itertools.combinations(options, size):
            if tried >= limit:
                return Repair((), None, tried, False, len(options))
            tried += 1
            patched = registry
            for edit in combination:
                patched = edit.apply(patched)
            result, _ = solve(patched, root, span)
            if result.ok:
                return Repair(tuple(combination), result, tried, True, len(options))
    return Repair((), None, len(options), True, len(options))


def apply_all(registry: Registry, edits: tuple[Edit, ...]) -> Registry:
    patched = registry
    for edit in edits:
        patched = edit.apply(patched)
    return patched

"""The search: try versions, notice when two demands cannot both be met.

The problem is small enough to state in one line -- pick one version per
package so that every requirement is satisfied -- and hard enough that the
interesting part is not the answer but the dead end.  So the search is a plain
depth-first walk over versions with two additions:

* **Early detection.**  The moment a requirement is added, the package it
  names is re-checked.  If its requirements no longer overlap, or no published
  version fits what is left, the branch dies there rather than three decisions
  later.

* **Backjumping.**  Every dead end names the packages whose choices caused it.
  If the choice just made is not among them, trying its other versions is
  pointless, and the search returns immediately to a choice that matters.

What comes out of a failure is a ``Conflict``: one package, the requirements
in force on it, and the reason they cannot all hold.  That object is small
enough to check by hand and precise enough to repair from.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .errors import InternalError
from .range import Range
from .registry import Registry
from .version import Version

ROOT = "(root)"


@dataclass(frozen=True)
class Demand:
    """One package, at one version, asking for a range of another."""

    package: str
    version: Version | None
    target: str
    span: Range

    @property
    def from_root(self) -> bool:
        return self.version is None

    def text(self) -> str:
        if self.from_root:
            if self.span.is_any():
                return f"the root needs {self.target}"
            return f"the root needs {self.target} {self.span}"
        return f"{self.package} {self.version} needs {self.target} {self.span}"


@dataclass
class Conflict:
    """Why one package cannot be given a version."""

    target: str
    kind: str  # disjoint | absent | missing | stale
    demands: tuple[Demand, ...]
    combined: Range
    blame: frozenset[str]
    decided: Version | None = None
    context: dict[str, tuple[Demand, ...]] = field(default_factory=dict)
    decisions: dict[str, Version] = field(default_factory=dict)

    def reblame(self, blame: frozenset[str]) -> "Conflict":
        return Conflict(
            self.target,
            self.kind,
            self.demands,
            self.combined,
            blame,
            self.decided,
            self.context,
            self.decisions,
        )

    def without(self, package: str) -> "Conflict":
        return Conflict(
            self.target,
            self.kind,
            self.demands,
            self.combined,
            frozenset(name for name in self.blame if name != package),
            self.decided,
            self.context,
            self.decisions,
        )


@dataclass
class State:
    decisions: dict[str, Version] = field(default_factory=dict)
    demands: dict[str, tuple[Demand, ...]] = field(default_factory=dict)
    depth: int = 0

    def range_of(self, package: str) -> Range:
        span = Range.any()
        for demand in self.demands.get(package, ()):
            span = span.intersect(demand.span)
        return span


@dataclass
class Outcome:
    ok: bool
    versions: dict[str, Version] = field(default_factory=dict)
    conflict: Conflict | None = None
    stats: dict[str, int] = field(default_factory=dict)


class BudgetExceeded(Exception):
    pass


class Solver:
    def __init__(
        self,
        registry: Registry,
        root: str,
        root_span: Range | None = None,
        *,
        locked: dict[str, Version] | None = None,
        budget: int = 200_000,
    ) -> None:
        self.registry = registry
        self.root = root
        self.root_span = root_span if root_span is not None else Range.any()
        self.locked = dict(locked or {})
        self.budget = budget
        self.levels: dict[str, int] = {ROOT: 0}
        self.found: list[Conflict] = []
        self.stats = {"nodes": 0, "conflicts": 0, "backjumps": 0}

    # -- entry point ---------------------------------------------------

    def run(self) -> Outcome:
        demand = Demand(ROOT, None, self.root, self.root_span)
        state = State({}, {self.root: (demand,)}, 0)
        try:
            result = self._search(state, [self.root])
        except BudgetExceeded:
            raise InternalError(
                f"the search examined {self.budget} choices without deciding",
                hint="this registry is larger than the search budget; "
                "raise it with --budget if you believe the answer is close",
            ) from None
        if isinstance(result, State):
            return Outcome(True, dict(result.decisions), None, dict(self.stats))
        return Outcome(False, {}, self._reported(result), dict(self.stats))

    def _reported(self, failure: Conflict) -> Conflict:
        """The most general dead end the search found.

        Reblaming during backjumping hands blame upwards until it disappears;
        that is what makes the search fast, but it also empties the
        explanation.  For the reader, the dead end with the fewest culprits is
        the one worth printing -- it names real versions rather than saying
        "something, somewhere".
        """

        best: Conflict | None = None
        for conflict in self.found:
            if best is None:
                best = conflict
                continue
            key = (len(conflict.blame), -len(conflict.demands))
            other = (len(best.blame), -len(best.demands))
            if key < other:
                best = conflict
        return best if best is not None else failure

    # -- the walk ------------------------------------------------------

    def _search(self, state: State, pending: list[str]) -> "State | Conflict":
        if not pending:
            return state

        package = self._pick(state, pending)
        span = state.range_of(package)
        demands = state.demands.get(package, ())

        if span.is_empty():
            self.stats["conflicts"] += 1
            return self._conflict(package, "disjoint", demands, span, state)

        candidates = self.registry.select(package, span, self.locked.get(package))
        if not candidates:
            self.stats["conflicts"] += 1
            kind = "missing" if self.registry.package(package) is None else "absent"
            return self._conflict(package, kind, demands, span, state)

        ordered = list(candidates)
        preferred = self.locked.get(package)
        if preferred in ordered:
            ordered.remove(preferred)
            ordered.insert(0, preferred)

        last: Conflict | None = None
        for version in ordered:
            self.stats["nodes"] += 1
            if self.stats["nodes"] > self.budget:
                raise BudgetExceeded()

            nxt, targets = self._decide(state, package, version)
            clash = self._clash(nxt, targets)
            if clash is not None:
                self.stats["conflicts"] += 1
                last = clash
                if package not in clash.blame:
                    self.stats["backjumps"] += 1
                    return clash
                continue

            outcome = self._search(nxt, self._pending(pending, package, targets, nxt))
            if isinstance(outcome, State):
                return outcome
            last = outcome
            if self._deepest(outcome) != package:
                self.stats["backjumps"] += 1
                return outcome

        if last is None:
            raise InternalError(f"no candidate for {package} but the list was not empty")
        # Every version of this package has now been tried, so the package is
        # no longer a candidate for blame; whatever demanded it is.
        sources = frozenset(
            demand.package
            for demand in state.demands.get(package, ())
            if demand.package != ROOT
        )
        return last.reblame((last.blame - {package}) | sources)

    def _pending(
        self, pending: list[str], package: str, targets: list[str], state: State
    ) -> list[str]:
        out = [name for name in pending if name != package]
        for target in targets:
            if target not in state.decisions and target not in out:
                out.append(target)
        return out

    def _pick(self, state: State, pending: list[str]) -> str:
        """Fewest candidates first: the branch most likely to die, dies first."""

        best = ""
        best_count: int | None = None
        for name in sorted(pending):
            count = len(self.registry.select(name, state.range_of(name)))
            if best_count is None or count < best_count:
                best, best_count = name, count
        return best

    # -- bookkeeping ---------------------------------------------------

    def _decide(self, state: State, package: str, version: Version) -> tuple[State, list[str]]:
        decisions = dict(state.decisions)
        decisions[package] = version
        demands = dict(state.demands)
        targets: list[str] = []

        release = self.registry.release(package, version)
        if release is not None:
            for dependency in release.dependencies:
                demand = Demand(package, version, dependency.package, dependency.span)
                demands[dependency.package] = demands.get(dependency.package, ()) + (demand,)
                targets.append(dependency.package)

        self.levels[package] = state.depth + 1
        return State(decisions, demands, state.depth + 1), targets

    def _clash(self, state: State, targets: list[str]) -> Conflict | None:
        """Look only where the new decision could have hurt."""

        for target in targets:
            span = state.range_of(target)
            demands = state.demands.get(target, ())
            if span.is_empty():
                return self._conflict(target, "disjoint", demands, span, state)
            decided = state.decisions.get(target)
            if decided is not None and decided not in span:
                return self._conflict(target, "stale", demands, span, state, decided)
            if not self.registry.select(target, span, self.locked.get(target)):
                kind = "missing" if self.registry.package(target) is None else "absent"
                return self._conflict(target, kind, demands, span, state)
        return None

    def _conflict(
        self,
        target: str,
        kind: str,
        demands: tuple[Demand, ...],
        span: Range,
        state: State,
        decided: Version | None = None,
    ) -> Conflict:
        blame = frozenset(demand.package for demand in demands if demand.package != ROOT)
        conflict = Conflict(
            target, kind, demands, span, blame, decided,
            dict(state.demands), dict(state.decisions),
        )
        self.found.append(conflict)
        return conflict

    def _deepest(self, conflict: Conflict) -> str | None:
        best: str | None = None
        best_level = -1
        for name in conflict.blame:
            level = self.levels.get(name, -1)
            if level > best_level:
                best, best_level = name, level
        return best


def solve(
    registry: Registry,
    root: str,
    root_span: Range | None = None,
    *,
    locked: dict[str, Version] | None = None,
    budget: int = 200_000,
) -> tuple[Outcome, Solver]:
    solver = Solver(registry, root, root_span, locked=locked, budget=budget)
    return solver.run(), solver

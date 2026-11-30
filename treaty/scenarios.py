"""Nine small registries, each with one thing to say.

They exist so that ``treaty demo`` can fail.  A resolver that is only ever run
on problems it already solves is a resolver nobody can trust, so every case
here has a stated expectation, and the exit code of ``demo`` is the answer to
"does this program still know what it is doing".
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .range import parse_range
from .registry import Registry
from .solver import solve


@dataclass(frozen=True)
class Case:
    slug: str
    title: str
    registry: str
    root: str = "app"
    expect: str = "ok"  # ok | conflict
    versions: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    target: str = ""
    kind: str = ""


CASES: tuple[Case, ...] = (
    Case(
        slug="plain",
        title="a three-deep tree, every requirement satisfied",
        registry="""
pkg app
  1.0.0
    needs http ^2.0
    needs json ^1.0
pkg http
  2.0.0
  2.1.0
    needs tls ^1.0
pkg json
  1.4.0
pkg tls
  1.0.0
""",
        versions=(("app", "1.0.0"), ("http", "2.1.0"), ("json", "1.4.0"), ("tls", "1.0.0")),
    ),
    Case(
        slug="newest",
        title="of two versions that fit, the newer one wins",
        registry="""
pkg app
  1.0.0
    needs lib ^1.0
pkg lib
  1.0.0
  1.3.0
  2.0.0
""",
        versions=(("app", "1.0.0"), ("lib", "1.3.0")),
    ),
    Case(
        slug="diamond",
        title="two branches want different ranges of the same package",
        registry="""
pkg app
  1.0.0
    needs left ^1.0
    needs right ^1.0
pkg left
  1.0.0
    needs base ^1.0
pkg right
  1.0.0
    needs base ^2.0
pkg base
  1.0.0
""",
        expect="conflict",
        target="base",
        kind="disjoint",
    ),
    Case(
        slug="missing",
        title="a requirement on a package nobody publishes",
        registry="""
pkg app
  1.0.0
    needs nothing-here ^1.0
""",
        expect="conflict",
        target="nothing-here",
        kind="missing",
    ),
    Case(
        slug="yanked",
        title="the newest version was withdrawn, so the older one is chosen",
        registry="""
pkg app
  1.0.0
    needs lib ^1.0
pkg lib
  1.0.0
  1.2.0 yanked
""",
        versions=(("app", "1.0.0"), ("lib", "1.0.0")),
    ),
    Case(
        slug="yanked-only",
        title="every version that fits was withdrawn",
        registry="""
pkg app
  1.0.0
    needs lib ^1.2
pkg lib
  1.2.0 yanked
""",
        expect="conflict",
        target="lib",
        kind="absent",
    ),
    Case(
        slug="prerelease",
        title="a prerelease is not a candidate unless the range names it",
        registry="""
pkg app
  1.0.0
    needs lib ^2.0
pkg lib
  2.0.0-rc.1
  2.0.0
""",
        versions=(("app", "1.0.0"), ("lib", "2.0.0")),
    ),
    Case(
        slug="prerelease-only",
        title="nothing but a prerelease exists, so nothing can be chosen",
        registry="""
pkg app
  1.0.0
    needs lib ^2.0
pkg lib
  2.0.0-rc.1
""",
        expect="conflict",
        target="lib",
        kind="absent",
    ),
    Case(
        slug="cycle",
        title="two packages that need each other",
        registry="""
pkg app
  1.0.0
    needs a ^1.0
pkg a
  1.0.0
    needs b ^1.0
pkg b
  1.0.0
    needs a ^1.0
""",
        versions=(("a", "1.0.0"), ("app", "1.0.0"), ("b", "1.0.0")),
    ),
    Case(
        slug="backtrack",
        title="the newest release cannot be installed, the older one can",
        registry="""
pkg app
  1.0.0
    needs lib ^1.0
  2.0.0
    needs lib ^2.0
pkg lib
  1.0.0
    needs core ^1.0
  2.0.0
    needs core ^9.0
pkg core
  1.0.0
""",
        versions=(("app", "1.0.0"), ("core", "1.0.0"), ("lib", "1.0.0")),
    ),
)


def run_case(case: Case) -> tuple[bool, str]:
    from .explain import render_conflict, render_solution

    registry = Registry.parse(case.registry, f"scenario:{case.slug}")
    outcome, _ = solve(registry, case.root, parse_range("*"))
    if case.expect == "ok":
        if not outcome.ok:
            assert outcome.conflict is not None
            return False, f"expected a solution, got a conflict at {outcome.conflict.target}"
        actual = {name: str(version) for name, version in outcome.versions.items()}
        expected = dict(case.versions)
        if actual != expected:
            return False, f"expected {expected}, got {actual}"
        return True, ", ".join(f"{n} {v}" for n, v in sorted(actual.items()))

    if outcome.ok:
        return False, "expected a conflict, got a solution"
    assert outcome.conflict is not None
    conflict = outcome.conflict
    if conflict.target != case.target or conflict.kind != case.kind:
        return False, f"expected {case.target}/{case.kind}, got {conflict.target}/{conflict.kind}"
    return True, f"{conflict.target}: {conflict.kind}"

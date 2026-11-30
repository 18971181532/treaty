"""Checking an answer, or a dead end, without trusting whoever produced it.

Two different files, two different claims:

* A **solution** claims "these versions satisfy every requirement".  Checking
  it means opening every requirement of every cited release and confirming the
  cited version of its target fits.  That is a total check: a solution that
  passes needs no solver.

* A **conflict** claims "these requirements cannot all hold".  Checking it
  means confirming each cited requirement really is in the registry, that the
  ranges intersect to what the file says they do, and that the stated reason
  follows.  That is not a claim about the search -- the search is allowed to
  be as dumb as it likes -- it is a local claim about the registry, which is
  the only kind of claim worth writing down.

Neither check re-runs the solver.  That is the point.
"""

from __future__ import annotations

from .errors import ProofError
from .range import Range, parse_range
from .registry import Registry
from .solver import ROOT
from .version import Version, parse_version


def _version(text) -> Version | None:
    if text is None:
        return None
    return parse_version(str(text))


def check_solution(registry: Registry, wire: dict) -> list[str]:
    problems: list[str] = []

    if wire.get("kind") != "solution":
        return ["this file records a conflict, not a solution; use audit instead"]
    if wire.get("treaty") != 1:
        return [f"unknown file version {wire.get('treaty')!r}"]

    root = wire.get("root")
    span = parse_range(wire.get("range", "*"))
    raw = wire.get("versions") or {}
    chosen: dict[str, Version] = {}

    for name, text in raw.items():
        try:
            version = parse_version(str(text))
        except Exception as exc:
            problems.append(f"{name}: {text!r} is not a version ({exc})")
            continue
        release = registry.release(name, version)
        if release is None:
            problems.append(f"{name} {version} is not in the registry")
            continue
        if release.yanked:
            problems.append(f"{name} {version} is yanked")
        chosen[name] = version

    if root not in chosen:
        problems.append(f"the root {root} is missing from the solution")
    elif chosen[root] not in span:
        problems.append(f"{root} {chosen[root]} is outside the requested range {span}")

    for name, version in sorted(chosen.items()):
        release = registry.release(name, version)
        if release is None:
            continue
        for dependency in release.dependencies:
            picked = chosen.get(dependency.package)
            if picked is None:
                problems.append(
                    f"{name} {version} needs {dependency.package} {dependency.span}, "
                    f"but the solution does not include {dependency.package}"
                )
            elif not dependency.span.contains(picked):
                problems.append(
                    f"{name} {version} needs {dependency.package} {dependency.span}, "
                    f"but the solution picks {picked}"
                )

    return problems


def audit_conflict(registry: Registry, wire: dict) -> list[str]:
    problems: list[str] = []

    if wire.get("kind") != "conflict":
        return ["this file records a solution, not a conflict; use check instead"]
    if wire.get("treaty") != 1:
        return [f"unknown file version {wire.get('treaty')!r}"]

    root = wire.get("root")
    root_span = parse_range(wire.get("range", "*"))
    target = wire.get("target")
    verdict = wire.get("verdict")
    demands = wire.get("demands") or []
    if not demands:
        return ["the conflict cites no requirements, so it explains nothing"]

    spans: list[Range] = []
    for index, demand in enumerate(demands, start=1):
        package = demand.get("package")
        version = _version(demand.get("version"))
        claimed_target = demand.get("target")
        span = parse_range(demand.get("range", "*"))
        spans.append(span)

        if claimed_target != target:
            problems.append(
                f"requirement {index} is about {claimed_target}, not {target}"
            )
        if package == ROOT:
            if version is not None:
                problems.append(f"requirement {index} is from the root but names a version")
            if claimed_target != root or span != root_span:
                problems.append(
                    f"requirement {index} does not match the root's request "
                    f"({root} {root_span})"
                )
            continue
        if version is None:
            problems.append(f"requirement {index} names no version")
            continue
        release = registry.release(package, version)
        if release is None:
            problems.append(f"requirement {index}: {package} {version} is not in the registry")
            continue
        actual = release.needs(target)
        if actual is None:
            problems.append(
                f"requirement {index}: {package} {version} does not need {target} at all"
            )
        elif actual != span:
            problems.append(
                f"requirement {index}: {package} {version} needs {target} {actual}, "
                f"not {span}"
            )

    combined = Range.any()
    for span in spans:
        combined = combined.intersect(span)
    claimed_combined = parse_range(wire.get("combined", "*"))
    if combined != claimed_combined:
        problems.append(
            f"the requirements leave {combined}, but the file says {claimed_combined}"
        )

    decided = _version(wire.get("decided"))

    if verdict == "disjoint":
        if not combined.is_empty():
            problems.append(f"the requirements still leave {combined}, so they are not disjoint")
    elif verdict == "absent":
        if combined.is_empty():
            problems.append("the requirements are disjoint, not merely unsatisfied")
        available = registry.select(target, combined)
        if available:
            shown = ", ".join(str(v) for v in available[:3])
            problems.append(f"{target} does have a version in {combined}: {shown}")
    elif verdict == "missing":
        if registry.package(target) is not None:
            problems.append(f"{target} is in the registry after all")
    elif verdict == "stale":
        if decided is None:
            problems.append("a stale conflict must name the version that was already chosen")
        elif decided in combined:
            problems.append(f"{decided} is inside {combined}, so it is not stale")
    else:
        problems.append(f"unknown verdict {verdict!r}")

    return problems


def require_solution(registry: Registry, wire: dict) -> None:
    problems = check_solution(registry, wire)
    if problems:
        raise ProofError(
            f"this solution has {len(problems)} problem(s)",
            notes=[f"- {problem}" for problem in problems],
            hint="the file does not describe an installable set of versions",
        )


def require_conflict(registry: Registry, wire: dict) -> None:
    problems = audit_conflict(registry, wire)
    if problems:
        raise ProofError(
            f"this conflict has {len(problems)} problem(s)",
            notes=[f"- {problem}" for problem in problems],
            hint="it was edited, or it was recorded against another registry",
        )

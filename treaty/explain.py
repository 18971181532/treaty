"""Turning a search result into something a person can read.

A conflict is four things: one package, the requirements on it, the range they
leave behind, and why that range is unusable.  Everything here is arranged
around those four, because that is the whole of what the solver actually
knows.  Anything else -- which version was tried first, how many nodes were
visited -- is commentary and is kept in a footer.
"""

from __future__ import annotations

from .ink import Ink
from .range import Range
from .registry import Registry
from .solver import ROOT, Conflict, Demand
from .version import Version


def _who(demand: Demand) -> str:
    if demand.from_root:
        return "root"
    return f"{demand.package} {demand.version}"


def _published(registry: Registry, name: str) -> str:
    package = registry.package(name)
    if package is None:
        return "not in this registry"
    versions = sorted(package.releases, reverse=True)
    if not versions:
        return "declared but never published"
    alive = [v for v in versions if not package.releases[v].yanked]
    if not alive:
        return "every version is yanked"
    shown = ", ".join(str(v) for v in versions[:5])
    if len(versions) > 5:
        shown += ", ..."
    return "published: " + shown


def verdict(conflict: Conflict) -> str:
    if conflict.kind == "disjoint":
        return "the requirements leave nothing: no version is in all of those ranges at once"
    if conflict.kind == "absent":
        return f"nothing published is in {conflict.combined}"
    if conflict.kind == "missing":
        return "there is no such package in this registry"
    if conflict.kind == "stale":
        return (
            f"{conflict.decided} was chosen before {conflict.combined} was demanded, "
            f"and {conflict.decided} is outside it"
        )
    return "no version can be chosen"


def _reasons(
    package: str,
    context: dict[str, tuple[Demand, ...]],
    depth: int,
    seen: set[str],
) -> list[str]:
    lines: list[str] = []
    pad = "  " * depth
    if package in seen:
        return [f"{pad}{package} (shown above)"]
    seen.add(package)
    demands = context.get(package, ())
    if not demands:
        return [f"{pad}{package} (no requirement explains this)"]
    for demand in demands:
        if demand.from_root:
            lines.append(f"{pad}{demand.text()}")
        else:
            lines.append(f"{pad}{demand.text()}")
            lines.extend(_reasons(demand.package, context, depth + 1, seen))
    return lines


def render_conflict(
    conflict: Conflict,
    registry: Registry,
    ink: Ink | None = None,
    *,
    title: str | None = None,
) -> str:
    ink = ink or Ink(False)
    out: list[str] = []

    head = title or f"no version of {conflict.target} can be chosen"
    out.append("  " + ink.red(ink.bold(head)))
    out.append("")

    rows = [(_who(demand), demand.target + " " + str(demand.span)) for demand in conflict.demands]
    width = max((len(left) for left, _ in rows), default=4)
    for left, right in rows:
        out.append(f"  {ink.cyan(left.ljust(width))}  needs  {right}")

    if conflict.kind in ("absent", "missing"):
        out.append(f"  {' ' * width}  {ink.dim(_published(registry, conflict.target))}")

    out.append("")
    out.append("  " + ink.dim("what remains after every requirement is applied"))
    remaining = "nothing" if conflict.combined.is_empty() else str(conflict.combined)
    out.append(f"    {remaining}")
    out.append("")
    out.append("  " + verdict(conflict))

    if conflict.blame:
        out.append("")
        out.append("  " + ink.dim("how those versions were chosen"))
        for name in sorted(conflict.blame):
            chosen = conflict.decisions.get(name)
            label = f"{name} {chosen}" if chosen is not None else name
            out.append(f"    {ink.bold(label)}")
            for line in _reasons(name, conflict.context, 2, set()):
                out.append(f"  {line}")

    return "\n".join(out)


def render_solution(
    versions: dict[str, Version],
    root: str,
    registry: Registry,
    ink: Ink | None = None,
    *,
    title: str = "a treaty",
) -> str:
    ink = ink or Ink(False)
    out = ["  " + ink.green(ink.bold(title)), ""]
    width = max((len(name) for name in versions), default=4)
    for name in sorted(versions, key=lambda n: (n != root, n)):
        version = versions[name]
        release = registry.release(name, version)
        needs = ""
        if release is not None and release.dependencies:
            needs = ink.dim("  needs " + ", ".join(d.package for d in release.dependencies))
        marker = ink.dim("  (root)") if name == root else ""
        out.append(f"  {ink.bold(name.ljust(width))}  {version}{needs}{marker}")
    return "\n".join(out)


def render_tree(
    versions: dict[str, Version],
    root: str,
    registry: Registry,
    ink: Ink | None = None,
) -> str:
    ink = ink or Ink(False)
    rows: list[tuple[str, str]] = []

    def walk(
        name: str,
        prefix: str,
        connector: str,
        asked: str | None,
        seen: tuple[str, ...],
    ) -> None:
        version = versions.get(name)
        label = f"{prefix}{connector}{ink.bold(name)} {version}"
        note = f"asked {asked}" if asked is not None else ""
        repeated = name in seen
        if repeated:
            note = (note + ", " if note else "") + "shown above"
        rows.append((label, note))
        if repeated:
            return
        release = registry.release(name, version) if version is not None else None
        if release is None:
            return
        if connector == "":
            child_prefix = ""
        elif connector == "├─ ":
            child_prefix = prefix + "│  "
        else:
            child_prefix = prefix + "   "
        dependencies = release.dependencies
        for position, dependency in enumerate(dependencies):
            last = position == len(dependencies) - 1
            walk(
                dependency.package,
                child_prefix,
                "└─ " if last else "├─ ",
                str(dependency.span),
                seen + (name,),
            )

    walk(root, "", "", None, ())

    width = max(len(label) for label, _ in rows)
    out: list[str] = []
    for label, note in rows:
        if note:
            out.append(f"{label}{' ' * (width - len(label) + 2)}{ink.dim(note)}")
        else:
            out.append(label)
    return "\n".join("  " + line for line in out)


def to_wire(conflict: Conflict, root: str, span: Range) -> dict:
    return {
        "treaty": 1,
        "kind": "conflict",
        "root": root,
        "range": str(span),
        "target": conflict.target,
        "verdict": conflict.kind,
        "combined": str(conflict.combined),
        "decided": str(conflict.decided) if conflict.decided is not None else None,
        "demands": [
            {
                "package": demand.package,
                "version": str(demand.version) if demand.version is not None else None,
                "target": demand.target,
                "range": str(demand.span),
            }
            for demand in conflict.demands
        ],
    }


def solution_to_wire(versions: dict[str, Version], root: str, span: Range) -> dict:
    return {
        "treaty": 1,
        "kind": "solution",
        "root": root,
        "range": str(span),
        "versions": {name: str(version) for name, version in sorted(versions.items())},
    }

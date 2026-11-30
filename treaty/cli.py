"""The command line: ten verbs, three exit codes.

0 means the question was answered and the answer was yes.
1 means the question was answered and the answer was no.
2 means the question could not be answered, and the reason is on stderr.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .audit import audit_conflict, check_solution
from .errors import TreatyError
from .explain import (
    render_conflict,
    render_solution,
    render_tree,
    solution_to_wire,
    to_wire,
)
from .ink import Ink
from .lock import read as read_lock
from .lock import write as write_lock
from .range import parse_range
from .registry import Registry
from .repair import search as repair_search
from .solver import Solver, solve


def _ink(args) -> Ink:
    mode = getattr(args, "color", "auto")
    if mode == "always":
        return Ink(True)
    if mode == "never":
        return Ink(False)
    return Ink(hasattr(sys.stdout, "isatty") and sys.stdout.isatty())


def _registry(path: str) -> Registry:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        raise TreatyError(f"there is no registry at {path}") from None
    except OSError as exc:
        raise TreatyError(f"cannot read {path}: {exc.strerror or exc}") from exc
    return Registry.parse(text, path)


def _load_json(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise TreatyError(f"there is no file at {path}") from None
    except OSError as exc:
        raise TreatyError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except json.JSONDecodeError as exc:
        raise TreatyError(f"{path} is not valid JSON (line {exc.lineno}: {exc.msg})") from None


def _emit(text: str, path: str | None) -> None:
    if path:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
        print(f"wrote {path}")
    else:
        print(text)


# ---------------------------------------------------------------- verbs


def cmd_solve(args) -> int:
    registry = _registry(args.registry)
    span = parse_range(args.range)
    locked = read_lock(args.lock) if args.lock else {}
    outcome, solver = solve(registry, args.root, span, locked=locked)
    ink = _ink(args)

    if args.json:
        payload = (
            solution_to_wire(outcome.versions, args.root, span)
            if outcome.ok
            else to_wire(outcome.conflict, args.root, span)
        )
        _emit(json.dumps(payload, indent=2, ensure_ascii=False), args.output)
        return 0 if outcome.ok else 1

    if outcome.ok:
        print(render_solution(outcome.versions, args.root, registry, ink))
        print()
        print("  " + ink.dim(_stats(solver)))
        return 0

    assert outcome.conflict is not None
    print(render_conflict(outcome.conflict, registry, ink))
    print()
    print("  " + ink.dim(_stats(solver)))
    return 1


def _stats(solver: Solver) -> str:
    stats = solver.stats

    def count(n: int, noun: str) -> str:
        return f"{n} {noun if n == 1 else noun + 's'}"

    return (
        f"{count(stats['nodes'], 'choice')} tried, "
        f"{count(stats['conflicts'], 'dead end')}, "
        f"{count(stats['backjumps'], 'backjump')}"
    )


def cmd_check(args) -> int:
    registry = _registry(args.registry)
    wire = _load_json(args.file)
    problems = check_solution(registry, wire)
    if not problems:
        versions = wire.get("versions") or {}
        print(f"installable: {len(versions)} packages, every requirement satisfied")
        return 0
    print(f"not installable ({len(problems)} problem{'s' if len(problems) != 1 else ''})")
    for problem in problems:
        print(f"  - {problem}")
    return 1


def cmd_audit(args) -> int:
    registry = _registry(args.registry)
    wire = _load_json(args.file)
    problems = audit_conflict(registry, wire)
    if not problems:
        count = len(wire.get("demands") or ())
        print(
            f"sound: {count} requirement{'s' if count != 1 else ''} really do "
            f"leave {wire.get('combined')}, and the stated reason holds"
        )
        return 0
    print(f"unsound ({len(problems)} problem{'s' if len(problems) != 1 else ''})")
    for problem in problems:
        print(f"  - {problem}")
    return 1


def cmd_repair(args) -> int:
    registry = _registry(args.registry)
    span = parse_range(args.range)
    repair = repair_search(registry, args.root, span, max_edits=args.max_edits)
    ink = _ink(args)

    if repair.found and not repair.edits:
        print("  nothing to repair: every requirement already holds")
        print()
        assert repair.outcome is not None
        print(render_solution(repair.outcome.versions, args.root, registry, ink))
        return 0

    if repair.edits and repair.outcome is not None:
        count = len(repair.edits)
        print(
            "  "
            + ink.green(ink.bold(f"{count} change{'s' if count != 1 else ''} would settle it"))
        )
        print()
        for position, edit in enumerate(repair.edits, start=1):
            print(f"    {position}. {edit.text}")
        print()
        print(render_solution(repair.outcome.versions, args.root, registry, ink))
        print()
        print("  " + ink.dim(f"{repair.tried} candidate amendment(s) tried"))
        return 0

    if not repair.complete:
        print(
            f"  gave up after {repair.tried} candidate amendment(s); "
            f"none of the {repair.candidates} on the table worked",
        )
        return 1

    print(f"  nothing among {repair.candidates} candidate amendment(s) works")
    print("  " + ink.dim("the conflict is not about any single requirement being too tight"))
    return 1


def cmd_versions(args) -> int:
    registry = _registry(args.registry)
    package = registry.package(args.package)
    if package is None:
        print(f"no package called {args.package} in {args.registry}")
        return 1
    ink = _ink(args)
    versions = sorted(package.releases, reverse=True)
    if not versions:
        print(f"{args.package} is declared but never published")
        return 1
    print("  " + ink.bold(args.package))
    for version in versions:
        marks = []
        if package.releases[version].yanked:
            marks.append("yanked")
        if version.is_prerelease:
            marks.append("prerelease")
        needs = package.releases[version].dependencies
        tail = ""
        if needs:
            tail = ink.dim("  needs " + ", ".join(d.package for d in needs))
        note = ink.dim("  " + ", ".join(marks)) if marks else ""
        # Trailing spaces are invisible until somebody diffs two runs of this.
        print(f"    {str(version):<16}{note}{tail}".rstrip())
    return 0


def cmd_graph(args) -> int:
    registry = _registry(args.registry)
    span = parse_range(args.range)
    outcome, _ = solve(registry, args.root, span)
    ink = _ink(args)
    if not outcome.ok:
        assert outcome.conflict is not None
        print(render_conflict(outcome.conflict, registry, ink))
        return 1
    print(render_tree(outcome.versions, args.root, registry, ink))
    return 0


def cmd_lock(args) -> int:
    registry = _registry(args.registry)
    span = parse_range(args.range)
    outcome, _ = solve(registry, args.root, span)
    if not outcome.ok:
        assert outcome.conflict is not None
        print(render_conflict(outcome.conflict, registry, _ink(args)))
        return 1
    write_lock(args.output, args.root, outcome.versions)
    print(f"wrote {args.output} ({len(outcome.versions)} packages)")
    return 0


def cmd_fmt(args) -> int:
    registry = _registry(args.registry)
    text = registry.to_text()
    if not args.write:
        sys.stdout.write(text)
        return 0
    with open(args.registry, "r", encoding="utf-8") as handle:
        before = handle.read()
    if before == text:
        print(f"{args.registry} is already canonical")
        return 0
    with open(args.registry, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    print(f"rewrote {args.registry}")
    return 0


def cmd_demo(args) -> int:
    from .scenarios import CASES, run_case

    ink = _ink(args)
    failures = 0
    width = max(len(case.slug) for case in CASES)
    for case in CASES:
        ok, detail = run_case(case)
        mark = ink.green("ok  ") if ok else ink.red("FAIL")
        print(f"  {mark}  {case.slug:<{width}}  {ink.dim(detail)}")
        if not ok:
            failures += 1
            print(f"        {case.title}")
    print()
    if failures:
        print(f"  {failures} of {len(CASES)} scenarios did not behave as documented")
        return 1
    print(f"  {len(CASES)} of {len(CASES)} scenarios behaved as documented")
    return 0


def cmd_version(args) -> int:
    print(f"treaty {__version__}")
    return 0


# ---------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    # `--color` is accepted before *and* after the subcommand, because both are
    # things people type.  The subcommand copy carries SUPPRESS so that it only
    # writes to the namespace when it was actually given; otherwise it would
    # quietly undo the value the outer parser already read.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--color",
        choices=("auto", "always", "never"),
        default=argparse.SUPPRESS,
        help="colour the report (default: only when stdout is a terminal)",
    )

    parser = argparse.ArgumentParser(
        prog="treaty",
        description=(
            "Pick one version per package so that every requirement holds, or say "
            "exactly which requirements cannot all hold."
        ),
    )
    parser.add_argument(
        "--color",
        choices=("auto", "always", "never"),
        default="auto",
        help="colour the report (default: only when stdout is a terminal)",
    )
    subs = parser.add_subparsers(dest="command")

    def add(name: str, help_text: str) -> argparse.ArgumentParser:
        return subs.add_parser(name, parents=[common], help=help_text)

    p = add("solve", "resolve a registry")
    p.add_argument("registry")
    p.add_argument("root")
    p.add_argument("--range", "-r", default="*", help="which versions of the root to accept")
    p.add_argument("--lock", "-l", help="prefer the versions in this lockfile")
    p.add_argument("--json", action="store_true", help="write the result as JSON")
    p.add_argument("--output", "-o", help="with --json, write here instead of stdout")
    p.set_defaults(func=cmd_solve)

    p = add("check", "check a solution file against a registry")
    p.add_argument("registry")
    p.add_argument("file")
    p.set_defaults(func=cmd_check)

    p = add("audit", "check a conflict file against a registry")
    p.add_argument("registry")
    p.add_argument("file")
    p.set_defaults(func=cmd_audit)

    p = add("repair", "find the smallest change that would settle a conflict")
    p.add_argument("registry")
    p.add_argument("root")
    p.add_argument("--range", "-r", default="*")
    p.add_argument("--max-edits", type=int, default=2)
    p.set_defaults(func=cmd_repair)

    p = add("versions", "list the versions of one package")
    p.add_argument("registry")
    p.add_argument("package")
    p.set_defaults(func=cmd_versions)

    p = add("graph", "print the resolved dependency tree")
    p.add_argument("registry")
    p.add_argument("root")
    p.add_argument("--range", "-r", default="*")
    p.set_defaults(func=cmd_graph)

    p = add("lock", "resolve and write a lockfile")
    p.add_argument("registry")
    p.add_argument("root")
    p.add_argument("--range", "-r", default="*")
    p.add_argument("--output", "-o", default="treaty.lock")
    p.set_defaults(func=cmd_lock)

    p = add("fmt", "rewrite a registry in canonical form")
    p.add_argument("registry")
    p.add_argument("--write", "-w", action="store_true", help="rewrite the file in place")
    p.set_defaults(func=cmd_fmt)

    p = add("demo", "run every built-in scenario and check the answers")
    p.set_defaults(func=cmd_demo)

    p = add("version", "print the version")
    p.set_defaults(func=cmd_version)

    return parser


def main(argv: list[str] | None = None) -> int:
    # Reports are meant to be diffable and pipeable, so the newline is always
    # "\n" -- otherwise the same command produces different bytes on Windows and
    # a checked-in transcript of a run would be a lie on one of the platforms.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(newline="\n")
        except (AttributeError, ValueError):  # not a text stream; nothing to do
            pass

    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except TreatyError as exc:
        print(exc.render(), file=sys.stderr)
        return 2
    except BrokenPipeError:  # somebody closed the pipe; that is not an error
        return 0


if __name__ == "__main__":
    sys.exit(main())

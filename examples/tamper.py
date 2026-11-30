#!/usr/bin/env python3
"""Take a real answer and nine real certificates, and lie about each one.

Every case here is a file that *looks* like the one `treaty solve --json`
writes.  An honest checker has to refuse all of them, and say which part is
wrong.  If any mutation gets through, this script exits non-zero.

    python examples/tamper.py
"""

from __future__ import annotations

import copy
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from treaty.audit import audit_conflict, check_solution  # noqa: E402
from treaty.explain import solution_to_wire, to_wire  # noqa: E402
from treaty.range import Range  # noqa: E402
from treaty.registry import Registry  # noqa: E402
from treaty.solver import solve  # noqa: E402


def load(name: str) -> Registry:
    return Registry.parse((ROOT / "examples" / name).read_text(encoding="utf-8"), name)


def failure_certificate() -> dict:
    registry = load("diamond.treaty")
    outcome, _ = solve(registry, "app", Range.any())
    assert not outcome.ok and outcome.conflict is not None
    return to_wire(outcome.conflict, "app", Range.any())


def solution_certificate() -> dict:
    registry = load("studio.treaty")
    outcome, _ = solve(registry, "studio", Range.any())
    assert outcome.ok
    return solution_to_wire(outcome.versions, "studio", Range.any())


# -- the lies ---------------------------------------------------------


def widen_a_demand(raw: dict) -> None:
    raw["demands"][0]["range"] = ">=1.0.0, <3.0.0"


def drop_a_demand(raw: dict) -> None:
    raw["demands"].pop()


def change_the_verdict(raw: dict) -> None:
    raw["verdict"] = "absent"


def move_the_target(raw: dict) -> None:
    raw["target"] = "maths"


def rewrite_the_remainder(raw: dict) -> None:
    raw["combined"] = ">=1.0.0, <3.0.0"


def cite_a_version_that_never_existed(raw: dict) -> None:
    raw["demands"][0]["version"] = "1.9.9"


def claim_a_sound_conflict_where_there_is_none(raw: dict) -> None:
    raw["verdict"] = "disjoint"
    raw["demands"] = [raw["demands"][0]]


def quietly_upgrade_a_package(raw: dict) -> None:
    raw["versions"]["render"] = "2.1.0"


def drop_a_package_from_a_solution(raw: dict) -> None:
    raw["versions"].pop("maths")


def pin_a_withdrawn_release(raw: dict) -> None:
    raw["versions"]["plugin"] = "0.5.0"


def cite_a_missing_release(raw: dict) -> None:
    raw["versions"]["maths"] = "9.9.9"


CONFLICT_LIES = [
    ("widen one requirement", widen_a_demand),
    ("drop one requirement", drop_a_demand),
    ("change the verdict", change_the_verdict),
    ("move the target", move_the_target),
    ("rewrite what remains", rewrite_the_remainder),
    ("cite a version that never existed", cite_a_version_that_never_existed),
    ("call a one-sided conflict disjoint", claim_a_sound_conflict_where_there_is_none),
]

SOLUTION_LIES = [
    ("quietly downgrade a package", quietly_upgrade_a_package),
    ("drop a package another one needs", drop_a_package_from_a_solution),
    ("pin a withdrawn release", pin_a_withdrawn_release),
    ("cite a release that does not exist", cite_a_missing_release),
]


def main() -> int:
    registry_conflict = load("diamond.treaty")
    registry_solution = load("studio.treaty")
    base_conflict = failure_certificate()
    base_solution = solution_certificate()

    failures = 0
    print(f"  the true conflict certificate audits clean: "
          f"{'yes' if not audit_conflict(registry_conflict, base_conflict) else 'NO'}")
    print(f"  the true solution checks clean: "
          f"{'yes' if not check_solution(registry_solution, base_solution) else 'NO'}")
    if audit_conflict(registry_conflict, base_conflict):
        failures += 1
    if check_solution(registry_solution, base_solution):
        failures += 1
    print()

    print("  conflict certificates")
    for name, mutate in CONFLICT_LIES:
        raw = copy.deepcopy(base_conflict)
        mutate(raw)
        problems = audit_conflict(registry_conflict, raw)
        mark = "refused" if problems else "ACCEPTED"
        if not problems:
            failures += 1
        detail = problems[0] if problems else "the lie went through"
        print(f"    {mark:<9} {name:<34} {detail}")

    print()
    print("  solution certificates")
    for name, mutate in SOLUTION_LIES:
        raw = copy.deepcopy(base_solution)
        mutate(raw)
        problems = check_solution(registry_solution, raw)
        mark = "refused" if problems else "ACCEPTED"
        if not problems:
            failures += 1
        detail = problems[0] if problems else "the lie went through"
        print(f"    {mark:<9} {name:<34} {detail}")

    total = len(CONFLICT_LIES) + len(SOLUTION_LIES)
    print()
    if failures:
        print(f"  {failures} of {total} lies were accepted")
        return 1
    print(f"  all {total} lies were refused, for the stated reason")
    return 0


if __name__ == "__main__":
    sys.exit(main())

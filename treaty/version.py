"""Versions, in the one order that makes "newer" a decidable question.

This is SemVer 2.0.0 and nothing else.  The choice matters more than it looks:
a resolver's whole job is to compare candidates, and a version string that
cannot be ordered cannot be a candidate.  So a registry that contains ``1.0``
or ``v2`` or ``1.0.0-`` is refused at parse time, with the line number, rather
than quietly sorted into a position nobody can defend.

Build metadata (``+sha``) is refused too.  SemVer says it does not participate
in precedence, which means ``1.0.0+a`` and ``1.0.0+b`` are the same version
for every purpose this program has.  Accepting both would let a registry
contain two entries the solver cannot tell apart.  Refusing is the honest
response.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering

from .errors import VersionError

_PATTERN = re.compile(
    r"^(?P<major>0|[1-9][0-9]*)"
    r"\.(?P<minor>0|[1-9][0-9]*)"
    r"\.(?P<patch>0|[1-9][0-9]*)"
    r"(?:-(?P<pre>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?P<build>\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)

_NUMERIC = re.compile(r"^[0-9]+$")


@total_ordering
@dataclass(frozen=True)
class Version:
    """One release.  Immutable, hashable, totally ordered."""

    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...] = ()

    # -- order ---------------------------------------------------------

    def _cmp(self, other: "Version") -> int:
        left = (self.major, self.minor, self.patch)
        right = (other.major, other.minor, other.patch)
        if left != right:
            return -1 if left < right else 1
        return _compare_prerelease(self.prerelease, other.prerelease)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp(other) < 0

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return (
            self.major == other.major
            and self.minor == other.minor
            and self.patch == other.patch
            and self.prerelease == other.prerelease
        )

    def __hash__(self) -> int:
        return hash((self.major, self.minor, self.patch, self.prerelease))

    # -- derived facts -------------------------------------------------

    @property
    def release(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)

    @property
    def is_prerelease(self) -> bool:
        return bool(self.prerelease)

    def __str__(self) -> str:
        head = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            return head + "-" + ".".join(self.prerelease)
        return head

    def next_major(self) -> "Version":
        return Version(self.major + 1, 0, 0)

    def next_minor(self) -> "Version":
        return Version(self.major, self.minor + 1, 0)

    def next_patch(self) -> "Version":
        return Version(self.major, self.minor, self.patch + 1)

    def released(self) -> "Version":
        """The release this version is a prerelease of (or itself)."""
        return Version(self.major, self.minor, self.patch)


def _compare_prerelease(left: tuple[str, ...], right: tuple[str, ...]) -> int:
    if left == right:
        return 0
    # A release outranks every prerelease of the same triple.
    if not left:
        return 1
    if not right:
        return -1
    for a, b in zip(left, right):
        if a == b:
            continue
        a_num = bool(_NUMERIC.match(a))
        b_num = bool(_NUMERIC.match(b))
        if a_num and b_num:
            return -1 if int(a) < int(b) else 1
        if a_num:
            return -1
        if b_num:
            return 1
        return -1 if a < b else 1
    return -1 if len(left) < len(right) else 1


def parse_version(text: str) -> Version:
    """Read a version, or explain exactly which part of it is wrong."""

    raw = text.strip()
    if not raw:
        raise VersionError(
            "a version cannot be empty",
            hint="write one as MAJOR.MINOR.PATCH, for example 1.4.2",
        )

    match = _PATTERN.match(raw)
    if match is None:
        raise VersionError(
            f"{raw!r} is not a version",
            hint=_version_hint(raw),
        )

    if match.group("build"):
        raise VersionError(
            f"{raw!r} carries build metadata",
            hint=(
                "build metadata does not take part in precedence, so two versions "
                "differing only in it would be the same version; remove it"
            ),
        )

    prerelease_text = match.group("pre")
    prerelease: tuple[str, ...] = ()
    if prerelease_text:
        parts = prerelease_text.split(".")
        for part in parts:
            if _NUMERIC.match(part) and len(part) > 1 and part[0] == "0":
                raise VersionError(
                    f"{raw!r} has a numeric prerelease tag with a leading zero: {part!r}",
                    hint="SemVer forbids leading zeros in numeric prerelease tags",
                )
        prerelease = tuple(parts)

    return Version(
        major=int(match.group("major")),
        minor=int(match.group("minor")),
        patch=int(match.group("patch")),
        prerelease=prerelease,
    )


def _version_hint(raw: str) -> str:
    if raw.startswith("v") or raw.startswith("V"):
        return f"drop the leading {raw[0]!r}: write {raw[1:]!r}"
    if "+" in raw:
        return (
            "build metadata (+...) does not affect precedence, so two versions "
            "differing only in it would be the same version; remove it"
        )
    parts = raw.split(".")
    if len(parts) < 3:
        return (
            f"a version needs three parts, not {len(parts)}; "
            "did you mean a version range, such as "
            + ("^" + raw if raw[:1].isdigit() else "1.0.0")
            + "?"
        )
    if len(parts) > 3:
        return "a version has exactly three numeric parts before any prerelease tag"
    if "-" in raw:
        return "the prerelease tag goes after all three numbers: 1.0.0-rc.1"
    return "write one as MAJOR.MINOR.PATCH, for example 1.4.2"

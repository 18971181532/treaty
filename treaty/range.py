"""Version ranges: sets of versions, and the arithmetic that keeps them honest.

A range is a union of intervals over the version order.  Everything a resolver
does is set arithmetic on those intervals -- "does this version fit", "do these
two demands overlap", "what is left of this demand once that one is honoured"
-- so the arithmetic is written out in full rather than approximated.  When two
requirements cannot both hold, the answer is the empty set, and the empty set
is a fact rather than a failure.

Two decisions worth stating:

* ``1.2.3`` means exactly 1.2.3.  ``^1.2.3`` is the "compatible with" one.
  Being explicit costs a character and removes a class of surprise.

* A prerelease is a candidate only when one of the range's bounds names a
  prerelease of the same release.  ``^2.0`` will not quietly select
  ``2.1.0-beta.1``; ``>=2.0.0-rc.1`` will select ``2.0.0-rc.2``.  This is one
  sentence, and it is the whole policy.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cmp_to_key

from .errors import RangeError
from .version import Version, parse_version

_OPERATORS = {">=", "<=", "!=", ">", "<", "=", "^", "~"}


# ---------------------------------------------------------------- spans


@dataclass(frozen=True)
class Span:
    """One connected run of versions.  ``None`` means "unbounded on that side"."""

    low: Version | None = None
    low_closed: bool = True
    high: Version | None = None
    high_closed: bool = True

    def contains(self, version: Version) -> bool:
        if self.low is not None:
            if version < self.low:
                return False
            if version == self.low and not self.low_closed:
                return False
        if self.high is not None:
            if version > self.high:
                return False
            if version == self.high and not self.high_closed:
                return False
        return True

    def is_empty(self) -> bool:
        if self.low is None or self.high is None:
            return False
        if self.low > self.high:
            return True
        if self.low == self.high:
            return not (self.low_closed and self.high_closed)
        return False

    def is_point(self, version: Version) -> bool:
        return (
            self.low == version
            and self.high == version
            and self.low_closed
            and self.high_closed
        )

    def text(self) -> str:
        if self.low is None and self.high is None:
            return "*"
        if (
            self.low is not None
            and self.high is not None
            and self.low == self.high
            and self.low_closed
            and self.high_closed
        ):
            return f"={self.low}"
        pieces = []
        if self.low is not None:
            pieces.append((">=" if self.low_closed else ">") + str(self.low))
        if self.high is not None:
            pieces.append(("<=" if self.high_closed else "<") + str(self.high))
        return ", ".join(pieces)


def _cmp_low(left: Span, right: Span) -> int:
    if left.low is None and right.low is None:
        return 0
    if left.low is None:
        return -1
    if right.low is None:
        return 1
    if left.low != right.low:
        return -1 if left.low < right.low else 1
    if left.low_closed == right.low_closed:
        return 0
    return -1 if left.low_closed else 1


def _cmp_span(left: Span, right: Span) -> int:
    first = _cmp_low(left, right)
    if first:
        return first
    if left.high is None and right.high is None:
        return 0
    if left.high is None:
        return 1
    if right.high is None:
        return -1
    if left.high != right.high:
        return -1 if left.high < right.high else 1
    if left.high_closed == right.high_closed:
        return 0
    return 1 if left.high_closed else -1


def _latest_low(left: Span, right: Span) -> tuple[Version | None, bool]:
    if left.low is None:
        return right.low, right.low_closed
    if right.low is None:
        return left.low, left.low_closed
    if left.low != right.low:
        return (left.low, left.low_closed) if left.low > right.low else (right.low, right.low_closed)
    return left.low, left.low_closed and right.low_closed


def _earliest_high(left: Span, right: Span) -> tuple[Version | None, bool]:
    if left.high is None:
        return right.high, right.high_closed
    if right.high is None:
        return left.high, left.high_closed
    if left.high != right.high:
        return (left.high, left.high_closed) if left.high < right.high else (right.high, right.high_closed)
    return left.high, left.high_closed and right.high_closed


def _earliest_low(left: Span, right: Span) -> tuple[Version | None, bool]:
    if left.low is None or right.low is None:
        return None, True
    if left.low != right.low:
        return (left.low, left.low_closed) if left.low < right.low else (right.low, right.low_closed)
    return left.low, left.low_closed or right.low_closed


def _latest_high(left: Span, right: Span) -> tuple[Version | None, bool]:
    if left.high is None or right.high is None:
        return None, True
    if left.high != right.high:
        return (left.high, left.high_closed) if left.high > right.high else (right.high, right.high_closed)
    return left.high, left.high_closed or right.high_closed


def _intersect_span(left: Span, right: Span) -> Span | None:
    low, low_closed = _latest_low(left, right)
    high, high_closed = _earliest_high(left, right)
    span = Span(low, low_closed, high, high_closed)
    return None if span.is_empty() else span


def _joinable(left: Span, right: Span) -> bool:
    if left.high is None or right.low is None:
        return True
    if left.high > right.low:
        return True
    if left.high < right.low:
        return False
    return left.high_closed or right.low_closed


# ---------------------------------------------------------------- ranges


class Range:
    """A set of versions, held as sorted disjoint spans."""

    __slots__ = ("spans",)

    def __init__(self, spans: tuple[Span, ...] = ()) -> None:
        self.spans = spans

    # -- constructors --------------------------------------------------

    @staticmethod
    def of(spans) -> "Range":
        # An open end at infinity is not a thing; make the flag say what the
        # set means rather than how it was written.
        kept = [
            Span(
                span.low,
                True if span.low is None else span.low_closed,
                span.high,
                True if span.high is None else span.high_closed,
            )
            for span in spans
            if not span.is_empty()
        ]
        kept.sort(key=cmp_to_key(_cmp_span))
        merged: list[Span] = []
        for span in kept:
            if merged and _joinable(merged[-1], span):
                last = merged.pop()
                low, low_closed = _earliest_low(last, span)
                high, high_closed = _latest_high(last, span)
                merged.append(Span(low, low_closed, high, high_closed))
            else:
                merged.append(span)
        return Range(tuple(merged))

    @staticmethod
    def any() -> "Range":
        return Range((Span(),))

    @staticmethod
    def none() -> "Range":
        return Range(())

    @staticmethod
    def point(version: Version) -> "Range":
        return Range((Span(version, True, version, True),))

    # -- inspection ----------------------------------------------------

    def is_empty(self) -> bool:
        return not self.spans

    def is_any(self) -> bool:
        return len(self.spans) == 1 and self.spans[0].low is None and self.spans[0].high is None

    def is_point(self, version: Version) -> bool:
        return len(self.spans) == 1 and self.spans[0].is_point(version)

    def exact(self) -> Version | None:
        """The single version this range denotes, if it denotes one."""
        if len(self.spans) != 1:
            return None
        span = self.spans[0]
        if span.low is not None and span.low == span.high and span.low_closed and span.high_closed:
            return span.low
        return None

    def contains(self, version: Version) -> bool:
        return any(span.contains(version) for span in self.spans)

    def admits(self, version: Version) -> bool:
        """Contains, and -- for a prerelease -- only under a matching bound."""
        if not self.contains(version):
            return False
        if not version.is_prerelease:
            return True
        for span in self.spans:
            if span.low is None or not span.low.is_prerelease:
                continue
            if span.low.release == version.release:
                return True
        return False

    def __contains__(self, version: object) -> bool:
        return isinstance(version, Version) and self.contains(version)

    # -- arithmetic ----------------------------------------------------

    def intersect(self, other: "Range") -> "Range":
        pieces = []
        for left in self.spans:
            for right in other.spans:
                piece = _intersect_span(left, right)
                if piece is not None:
                    pieces.append(piece)
        return Range.of(pieces)

    def union(self, other: "Range") -> "Range":
        return Range.of(list(self.spans) + list(other.spans))

    def complement(self) -> "Range":
        if not self.spans:
            return Range.any()
        pieces: list[Span] = []
        first = self.spans[0]
        if first.low is not None:
            pieces.append(Span(None, True, first.low, not first.low_closed))
        for left, right in zip(self.spans, self.spans[1:]):
            pieces.append(Span(left.high, not left.high_closed, right.low, not right.low_closed))
        last = self.spans[-1]
        if last.high is not None:
            pieces.append(Span(last.high, not last.high_closed, None, True))
        return Range.of(pieces)

    def difference(self, other: "Range") -> "Range":
        return self.intersect(other.complement())

    def is_subset_of(self, other: "Range") -> bool:
        return all(_covers(span, other.spans) for span in self.spans)

    def is_disjoint(self, other: "Range") -> bool:
        return self.intersect(other).is_empty()

    # -- display -------------------------------------------------------

    def __str__(self) -> str:
        if not self.spans:
            return "<none>"
        return " || ".join(span.text() for span in self.spans)

    def __repr__(self) -> str:
        return f"Range({self})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Range):
            return NotImplemented
        return self.spans == other.spans

    def __hash__(self) -> int:
        return hash(self.spans)


def _covers(span: Span, spans: tuple[Span, ...]) -> bool:
    for candidate in spans:
        if _low_at_most(candidate, span) and _high_at_least(candidate, span):
            return True
    return False


def _low_at_most(candidate: Span, span: Span) -> bool:
    if candidate.low is None:
        return True
    if span.low is None:
        return False
    if candidate.low != span.low:
        return candidate.low < span.low
    return candidate.low_closed or not span.low_closed


def _high_at_least(candidate: Span, span: Span) -> bool:
    if candidate.high is None:
        return True
    if span.high is None:
        return False
    if candidate.high != span.high:
        return candidate.high > span.high
    return candidate.high_closed or not span.high_closed


# ---------------------------------------------------------------- parsing


def _lex(text: str) -> list[str]:
    """Split into operators and operands, leaving ``||`` and ``,`` as tokens."""

    prepared = text.replace("||", " || ").replace(",", " , ")
    tokens: list[str] = []
    buffer: list[str] = []
    index = 0
    while index < len(prepared):
        char = prepared[index]
        pair = prepared[index : index + 2]
        if pair in (">=", "<=", "!="):
            if buffer:
                tokens.append("".join(buffer))
                buffer = []
            tokens.append(pair)
            index += 2
            continue
        if char in "><^~=":
            if buffer:
                tokens.append("".join(buffer))
                buffer = []
            tokens.append(char)
            index += 1
            continue
        if char.isspace():
            if buffer:
                tokens.append("".join(buffer))
                buffer = []
            index += 1
            continue
        buffer.append(char)
        index += 1
    if buffer:
        tokens.append("".join(buffer))
    return tokens


def _partial(text: str, whole: str) -> tuple[list[int | None], int, tuple[str, ...]]:
    """Read ``1``, ``1.2``, ``1.2.x``, ``1.2.3-rc.1`` into its three pieces."""

    if text in ("*", "x", "X"):
        return [None, None, None], 0, ()

    core = text
    prerelease: tuple[str, ...] = ()
    if "-" in core:
        core, _, tail = core.partition("-")
        if not tail:
            raise RangeError(
                f"{text!r} ends in a dash",
                hint="a prerelease tag follows the dash, as in 1.0.0-rc.1",
            )
        prerelease = tuple(tail.split("."))

    parts = core.split(".")
    if len(parts) > 3:
        raise RangeError(
            f"{text!r} has too many parts to be a version",
            hint=f"in {whole!r}, a version has at most three numbers before any prerelease tag",
        )
    values: list[int | None] = []
    named = 0
    for part in parts:
        if part in ("*", "x", "X"):
            values.append(None)
            break
        if not part.isdigit():
            raise RangeError(
                f"{part!r} is not a number in {whole!r}",
                hint="a version range compares numbers; write 1.2.3 or 1.2.x, not a name",
            )
        values.append(int(part))
        named += 1
    while len(values) < 3:
        values.append(None)

    if prerelease and named != 3:
        raise RangeError(
            f"{text!r} has a prerelease tag on an incomplete version",
            hint="a prerelease needs all three numbers, as in 1.2.0-rc.1",
        )
    return values, named, prerelease


def _filled(values: list[int | None], prerelease: tuple[str, ...] = ()) -> Version:
    return Version(values[0] or 0, values[1] or 0, values[2] or 0, prerelease)


def _bump(values: list[int | None], index: int) -> Version:
    base = [values[0] or 0, values[1] or 0, values[2] or 0]
    base[index] += 1
    for position in range(index + 1, 3):
        base[position] = 0
    return Version(*base)


def _caret(values: list[int | None], named: int, prerelease: tuple[str, ...]) -> Range:
    low = _filled(values, prerelease)
    major, minor, patch = low.major, low.minor, low.patch
    if major:
        upper = Version(major + 1, 0, 0)
    elif minor:
        upper = Version(0, minor + 1, 0)
    elif named == 3 and patch:
        upper = Version(0, 0, patch + 1)
    elif named < 3:
        upper = _bump(values, max(named - 1, 0))
    else:
        upper = Version(0, 0, patch + 1)
    return Range.of([Span(low, True, upper, False)])


def _tilde(values: list[int | None], named: int, prerelease: tuple[str, ...]) -> Range:
    low = _filled(values, prerelease)
    upper = Version(low.major, low.minor + 1, 0) if named >= 2 else Version(low.major + 1, 0, 0)
    return Range.of([Span(low, True, upper, False)])


def _bare(values: list[int | None], named: int, prerelease: tuple[str, ...]) -> Range:
    if named == 3:
        return Range.point(_filled(values, prerelease))
    if named == 0:
        return Range.any()
    low = _filled(values)
    upper = _bump(values, named - 1)
    return Range.of([Span(low, True, upper, False)])


def _operand_range(operator: str, text: str, whole: str) -> Range:
    values, named, prerelease = _partial(text, whole)
    if operator == "":
        return _bare(values, named, prerelease)
    if operator == "!=":
        # "anything but this" is a set difference, which the algebra already
        # knows how to do -- no new machinery, just a different spelling.
        return _operand_range("=", text, whole).complement()
    if named == 0:
        if operator in (">=", "<=", "=", "^", "~"):
            return Range.any()
        if operator in (">", "<"):
            return Range.none()
    if operator == "^":
        return _caret(values, named, prerelease)
    if operator == "~":
        return _tilde(values, named, prerelease)
    if operator == "=":
        return _bare(values, named, prerelease)
    low = _filled(values, prerelease)
    if operator == ">=":
        return Range.of([Span(low, True, None, True)])
    if operator == ">":
        if named == 3:
            return Range.of([Span(low, False, None, True)])
        return Range.of([Span(_bump(values, named - 1), True, None, True)])
    if operator == "<":
        return Range.of([Span(None, True, low, False)])
    if operator == "<=":
        if named == 3:
            return Range.of([Span(None, True, low, True)])
        return Range.of([Span(None, True, _bump(values, named - 1), False)])
    raise RangeError(
        f"{operator!r} is not a version operator",
        hint="use one of >=, <=, >, <, =, !=, ^, ~",
    )


def _hyphen(low_text: str, high_text: str, whole: str) -> Range:
    low_values, low_named, low_pre = _partial(low_text, whole)
    high_values, high_named, high_pre = _partial(high_text, whole)
    low = _filled(low_values, low_pre)
    if high_named == 3:
        return Range.of([Span(low, True, _filled(high_values, high_pre), True)])
    return Range.of([Span(low, True, _bump(high_values, max(high_named - 1, 0)), False)])


def parse_range(text: str) -> Range:
    """Read a range expression into a set of versions."""

    raw = text.strip()
    if not raw:
        raise RangeError(
            "a version range cannot be empty",
            hint="write * for any version, or a range such as ^1.2",
        )

    if raw in ("<none>", "none", "<nothing>"):
        return Range.none()

    tokens = _lex(raw)
    if not tokens:
        raise RangeError(
            f"{raw!r} contains no version",
            hint="write * for any version, or a range such as ^1.2",
        )

    groups: list[Range] = []
    current = Range.any()
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "||":
            groups.append(current)
            current = Range.any()
            index += 1
            continue
        if token == ",":
            index += 1
            continue
        if token in _OPERATORS:
            if index + 1 >= len(tokens):
                raise RangeError(
                    f"{raw!r} ends with the operator {token!r}",
                    hint="an operator needs a version after it, as in >=1.2.0",
                )
            operand = tokens[index + 1]
            if operand in _OPERATORS or operand in ("||", ","):
                raise RangeError(
                    f"{raw!r} has the operator {token!r} where a version belongs",
                    hint="write the version after the operator, as in >=1.2.0",
                )
            current = current.intersect(_operand_range(token, operand, raw))
            index += 2
            continue
        if index + 2 < len(tokens) and tokens[index + 1] == "-":
            current = current.intersect(_hyphen(token, tokens[index + 2], raw))
            index += 3
            continue
        current = current.intersect(_operand_range("", token, raw))
        index += 1

    groups.append(current)
    combined = Range.none()
    for group in groups:
        combined = combined.union(group)
    return combined


def parse_version_range(text: str) -> Range:
    """Alias kept for callers that read "version or range" in one place."""
    return parse_range(text)


def exact_range(version: Version) -> Range:
    return Range.point(version)


_ALL = Range.any()

"""Everything this program refuses to do, and why.

Every error carries three things: what happened, where it happened, and what a
person could do about it.  The third one is not optional -- an error that only
says "no" is a bug report aimed at the wrong person.
"""

from __future__ import annotations


class TreatyError(Exception):
    """Base class for anything the user is meant to read."""

    kind = "error"

    def __init__(
        self,
        message: str,
        *,
        hint: str | None = None,
        notes: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.notes = list(notes or ())

    def render(self, prefix: str = "treaty") -> str:
        lines = [f"{prefix}: {self.kind}: {self.message}"]
        for note in self.notes:
            lines.append(f"  {note}")
        if self.hint:
            lines.append(f"  hint: {self.hint}")
        return "\n".join(lines)


class VersionError(TreatyError):
    """A string that is not a version."""

    kind = "bad version"


class RangeError(TreatyError):
    """A string that is not a version range."""

    kind = "bad range"


class RegistryError(TreatyError):
    """A registry file that cannot be read as one."""

    kind = "bad registry"


class ProofError(TreatyError):
    """A proof that does not prove what it claims."""

    kind = "bad proof"


class UsageError(TreatyError):
    """The command line asked for something impossible."""

    kind = "usage"


class InternalError(TreatyError):
    """A state the solver believes it cannot reach.

    These exist so that a wrong answer is loud instead of quiet.  If one of
    them ever fires, the solver is wrong and the user should hear about it from
    this program rather than from their build.
    """

    kind = "internal"

"""A lockfile: the versions that were agreed on last time.

It is deliberately not a constraint.  A lockfile records a decision, and a
decision is only binding if it still works; so the resolver treats the locked
version as the first candidate to try, not as a fact.  If the lock has gone
stale, the lock loses.
"""

from __future__ import annotations

import json

from .errors import TreatyError
from .version import Version, parse_version

FORMAT = 1


def read(path: str) -> dict[str, Version]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        raise TreatyError(f"there is no lockfile at {path}") from None
    except OSError as exc:
        raise TreatyError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except json.JSONDecodeError as exc:
        raise TreatyError(
            f"{path} is not valid JSON (line {exc.lineno}: {exc.msg})",
            hint="a lockfile is written by `treaty lock`; regenerate it rather than editing it",
        ) from None

    if not isinstance(raw, dict) or raw.get("treaty") != FORMAT:
        raise TreatyError(
            f"{path} is not a treaty lockfile",
            hint=f"the file should start with {{\"treaty\": {FORMAT}, ...}}",
        )
    versions: dict[str, Version] = {}
    for name, text in (raw.get("versions") or {}).items():
        versions[name] = parse_version(str(text))
    return versions


def write(path: str, root: str, versions: dict[str, Version]) -> None:
    payload = {
        "treaty": FORMAT,
        "root": root,
        "versions": {name: str(version) for name, version in sorted(versions.items())},
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")

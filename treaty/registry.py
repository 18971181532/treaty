"""The registry: what versions exist, and what each of them asks for.

The file format is deliberately boring.  A package is a line at the left
margin; a version is indented under it; the things that version needs are
indented once more.  There is exactly one way to write anything, so a diff of
two registries is a diff of the facts rather than of the formatting.

    # a registry
    pkg app
      1.0.0
        needs http ^2.0
      1.1.0
        needs http ^2.1

    pkg http
      2.0.0
      2.1.0 yanked

Dependencies live on their own lines because a range may contain a comma
(``>=1.0, <2.0``), and a comma that means two different things on one line is
a parser waiting to be wrong.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .errors import RegistryError, VersionError
from .range import Range, parse_range
from .version import Version, parse_version

_NAME_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")


@dataclass(frozen=True)
class Dependency:
    package: str
    span: Range

    def __str__(self) -> str:
        return f"{self.package} {self.span}"


@dataclass(frozen=True)
class Release:
    version: Version
    dependencies: tuple[Dependency, ...] = ()
    yanked: bool = False

    def needs(self, package: str) -> Range | None:
        for dependency in self.dependencies:
            if dependency.package == package:
                return dependency.span
        return None


@dataclass
class Package:
    name: str
    releases: dict[Version, Release] = field(default_factory=dict)
    line: int = 0

    def ordered(self, reverse: bool = False) -> list[Release]:
        return [self.releases[v] for v in sorted(self.releases, reverse=reverse)]


@dataclass
class Registry:
    packages: dict[str, Package] = field(default_factory=dict)
    source: str = "<memory>"

    # -- reading -------------------------------------------------------

    @staticmethod
    def parse(text: str, source: str = "<memory>") -> "Registry":
        registry = Registry({}, source)
        current: Package | None = None
        current_release: Release | None = None

        for number, raw in enumerate(text.splitlines(), start=1):
            line = raw.split("#", 1)[0].rstrip()
            if not line.strip():
                continue
            indent = len(line) - len(line.lstrip(" "))
            body = line.strip()

            if indent == 0:
                if body == "pkg":
                    raise RegistryError(
                        f"{source}:{number}: a package header needs a name",
                        hint="write pkg NAME",
                    )
                if not body.startswith("pkg "):
                    raise RegistryError(
                        f"{source}:{number}: expected a package header, found {body!r}",
                        hint="a package starts at the left margin: pkg NAME",
                    )
                name = body[4:].strip()
                _check_name(name, source, number)
                if name in registry.packages:
                    first = registry.packages[name].line
                    raise RegistryError(
                        f"{source}:{number}: package {name!r} is declared twice",
                        hint=f"the first declaration is on line {first}; put every version under one header",
                    )
                current = Package(name, {}, number)
                registry.packages[name] = current
                current_release = None
                continue

            if current is None:
                raise RegistryError(
                    f"{source}:{number}: {body!r} is indented under nothing",
                    hint="declare a package first: pkg NAME",
                )

            if body == "needs" or body.startswith("needs "):
                if current_release is None:
                    raise RegistryError(
                        f"{source}:{number}: a requirement appears before any version",
                        hint="put the requirement under the version that needs it",
                    )
                dependency = _parse_dependency(body[6:].strip(), source, number)
                if current_release.needs(dependency.package) is not None:
                    raise RegistryError(
                        f"{source}:{number}: {current.name} {current_release.version} "
                        f"already has a requirement on {dependency.package}",
                        hint="a version asks for one range per package; merge the two ranges",
                    )
                current_release = Release(
                    current_release.version,
                    current_release.dependencies + (dependency,),
                    current_release.yanked,
                )
                current.releases[current_release.version] = current_release
                continue

            words = body.split()
            yanked = False
            if words and words[-1] == "yanked":
                yanked = True
                words.pop()
            if len(words) != 1:
                raise RegistryError(
                    f"{source}:{number}: expected a version, found {body!r}",
                    hint="versions look like 1.4.2, optionally followed by 'yanked'",
                )
            try:
                version = parse_version(words[0])
            except VersionError as exc:
                # A version error is only useful if the reader is told which
                # file and line to look at; the parser knows both.
                raise RegistryError(
                    f"{source}:{number}: {exc.message}",
                    hint=exc.hint,
                ) from exc
            if version in current.releases:
                raise RegistryError(
                    f"{source}:{number}: {current.name} {version} is published twice",
                    hint="one line per version; a registry is a set, not a log",
                )
            current_release = Release(version, (), yanked)
            current.releases[version] = current_release

        return registry

    def copy(self) -> "Registry":
        return Registry({name: Package(p.name, dict(p.releases), p.line) for name, p in self.packages.items()}, self.source)

    # -- writing -------------------------------------------------------

    def to_text(self) -> str:
        chunks: list[str] = []
        for name in sorted(self.packages):
            package = self.packages[name]
            chunks.append(f"pkg {name}")
            for release in package.ordered():
                suffix = " yanked" if release.yanked else ""
                chunks.append(f"  {release.version}{suffix}")
                for dependency in sorted(release.dependencies, key=lambda d: d.package):
                    chunks.append(f"    needs {dependency.package} {dependency.span}")
            chunks.append("")
        return "\n".join(chunks).rstrip() + "\n"

    # -- queries -------------------------------------------------------

    def names(self) -> list[str]:
        return sorted(self.packages)

    def package(self, name: str) -> Package | None:
        return self.packages.get(name)

    def versions(self, name: str) -> list[Version]:
        package = self.packages.get(name)
        if package is None:
            return []
        return sorted(package.releases, reverse=True)

    def release(self, name: str, version: Version) -> Release | None:
        package = self.packages.get(name)
        if package is None:
            return None
        return package.releases.get(version)

    def select(
        self,
        name: str,
        span: Range,
        locked: Version | None = None,
    ) -> list[Version]:
        """Every version a solver may choose, newest first.

        A yanked version is not a candidate -- that is what yanking means --
        unless a lockfile already pins it, in which case refusing would break
        the build it was meant to protect.
        """

        package = self.packages.get(name)
        if package is None:
            return []
        out: list[Version] = []
        for version in sorted(package.releases, reverse=True):
            if not span.admits(version):
                continue
            if package.releases[version].yanked and version != locked:
                continue
            out.append(version)
        return out

    # -- editing (used by the repair search) ---------------------------

    def with_release(self, name: str, release: Release) -> "Registry":
        clone = self.copy()
        package = clone.packages.get(name)
        if package is None:
            package = Package(name, {}, 0)
            clone.packages[name] = package
        package.releases[release.version] = release
        return clone


def _check_name(name: str, source: str, number: int) -> None:
    if not name:
        raise RegistryError(
            f"{source}:{number}: a package header needs a name",
            hint="write pkg NAME",
        )
    bad = sorted({char for char in name if char not in _NAME_CHARS})
    if bad:
        raise RegistryError(
            f"{source}:{number}: {name!r} contains {bad[0]!r}, which is not allowed in a package name",
            hint="package names use letters, digits, dots, dashes and underscores",
        )


def _parse_dependency(text: str, source: str, number: int) -> Dependency:
    if not text:
        raise RegistryError(
            f"{source}:{number}: a requirement needs a package",
            hint="write needs NAME RANGE, for example: needs http ^2.0",
        )
    parts = text.split(None, 1)
    name = parts[0]
    _check_name(name, source, number)
    if len(parts) == 1:
        span = parse_range("*")
    else:
        try:
            span = parse_range(parts[1])
        except Exception as exc:
            message = getattr(exc, "message", str(exc))
            raise RegistryError(
                f"{source}:{number}: {message}",
                hint="the range follows the package name: needs http ^2.0",
            ) from exc
    if span.is_empty():
        raise RegistryError(
            f"{source}:{number}: the requirement on {name} can never be met",
            hint=f"{parts[1]!r} denotes no version at all",
        )
    return Dependency(name, span)

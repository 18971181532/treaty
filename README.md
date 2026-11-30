# treaty

[![tests](https://github.com/18971181532/treaty/actions/workflows/tests.yml/badge.svg)](https://github.com/18971181532/treaty/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
![License](https://img.shields.io/badge/license-MIT-blue)

**A room full of packages, each stating what it needs. treaty finds the one set of versions they all accept — or shows you the argument that broke down and the smallest amendment that would end it.**

Version resolution is the part of a package manager nobody demonstrates. It
works, until it does not, and then it says `Unable to resolve dependency tree`
and leaves you to guess which of your forty requirements is the problem.

treaty treats resolution as what it is: a search over sets. A range is not a
predicate to test but a *set of versions*, so "these two requirements cannot
both hold" is not a failure mode but a computed fact — the intersection is
empty, and empty sets have an answer. When the answer is "nothing", treaty
prints the packages that asked, the range each one asked for, what was left
after every requirement was applied, and how each of those versions came to be
chosen.

![architecture](docs/architecture.svg)

## The point

Three things distinguish this from a resolver that returns the first version
that seems to fit.

**A conflict is a value, not an exception.** It carries the demands on the
disputed package, the intersection that came out empty, and a reason — the
requirements are *disjoint* (they cannot overlap), or *absent* (they overlap,
but no published version is in the overlap), or *missing* (nothing ever
published the package), or *stale* (a pinned version no longer fits). Each of
those is a different sentence, and each suggests a different fix.

**Every answer can be checked by somebody else.** `solve --json` writes a
certificate; `check` verifies a solution certificate and `audit` verifies a
conflict certificate. Neither of them re-runs the resolver. They re-derive the
claim from the registry using different code, which is the only kind of
agreement that means anything.

**A failed resolution comes with its repair.** `repair` does not advise you to
"loosen a constraint". It searches: one edit before two, and every single edit
before any pair, over amendments taken from the conflict itself — un-yank the
release that would have fitted, widen the requirement that excludes it, publish
the version nobody published, or drop the dependency. The first amendment that
actually resolves the registry is printed, and so is the solution it produces.

## What it does

- **SemVer 2.0.0, exactly.** `1.0.0-alpha < 1.0.0-alpha.1 < 1.0.0-beta <
  1.0.0`, numeric identifiers compare numerically (`rc.2 < rc.10`), and a
  release outranks its own prereleases. Build metadata is *refused*, not
  ignored: SemVer says it does not take part in precedence, and a registry that
  accepts it would contain two versions no resolver can tell apart.
- **Ranges as sets.** `^1.2.3` is `>=1.2.3, <2.0.0` and prints that way.
  Intersection, union, difference and complement all work, and the result is
  always in canonical form — so `^1.0` and `>=1.0.0, <2.0.0` are not merely
  equal, they are the same value.
- **Prereleases only when invited.** `^2.0` does not quietly select
  `2.1.0-beta.1`; `>=2.0.0-rc.1` will select `2.0.0-rc.2`. The distinction is
  `Range.contains` (set membership) versus `Range.admits` (membership that
  counts as a candidate).
- **A resolver that backjumps.** Depth-first over candidate versions, newest
  first, so the answer is usually the one people expected. Every new requirement
  is checked against the package it points at *immediately*, and a dead end
  remembers who caused it: if the current choice is not among the culprits, the
  search returns there instead of trying the next version of a package that was
  never the problem.
- **Two certificates.** A solution certificate lists the versions;
  `check` verifies every requirement of every cited release against the
  registry. A conflict certificate lists the demands and the empty
  intersection; `audit` verifies that each demand is really in the registry,
  that intersecting them really produces what the file claims, and that the
  stated reason holds.
- **A lockfile that is a decision, not an order.** The locked versions are the
  first candidates tried, not constraints. A lock that has gone stale loses to
  a requirement that has moved on.
- **Ten subcommands**, exit codes `0` / `1` / `2`, and a report body that is a
  plain string — colour is applied at the edge, so `--color never` and a pipe
  produce byte-identical output.

## Requirements

Python **3.10 or newer**. Nothing else: no `pip install` of a dependency, no
virtualenv, no build step. The implementation imports five modules and five
names — `argparse`, `itertools`, `json`, `re`, `sys`, and `dataclass`, `field`,
`replace`, `cmp_to_key`, `total_ordering` — and nothing outside the standard
library. The test suite is `unittest`.

## Install and run

From a checkout, with nothing installed:

```bash
python run.py solve examples/plain.treaty app
```

As a command:

```bash
python -m pip install .
treaty solve examples/plain.treaty app
```

If you would rather not install anything at all, every example below works with
`python run.py` in place of `treaty`.

## Quick start

A registry is a text file: a package at the left margin, its versions indented
once, its requirements indented twice.

```
pkg studio
  1.0.0
    needs render ^2.1
    needs codec ^1.0
  1.1.0
    needs render ^2.2
    needs codec ^1.1

pkg render
  2.1.0
    needs maths ^1.0
  2.2.0
    needs maths ^1.1
    needs plugin ^0.4

pkg plugin
  0.4.0
  0.4.1
  0.5.0-rc.1
  0.5.0 yanked
...
```

```
$ treaty solve examples/studio.treaty studio
  a treaty

  studio  1.1.0  needs render, codec  (root)
  codec   1.1.0  needs maths
  maths   1.2.0
  plugin  0.4.1
  render  2.2.0  needs maths, plugin

  5 choices tried, 0 dead ends, 0 backjumps
```

Note what was *not* chosen: `plugin 0.5.0` is yanked, and `0.5.0-rc.1` is a
prerelease that `^0.4` never invited. `maths 1.2.0` satisfies both `^1.1` and
`^1.0`, so one version serves two requirements — which is the whole reason a
resolver exists rather than a script that installs the newest of everything.

The resolved tree, with the range each edge asked for:

```
$ treaty graph examples/studio.treaty studio
  studio 1.1.0
  ├─ render 2.2.0     asked >=2.2.0, <3.0.0
  │  ├─ maths 1.2.0   asked >=1.1.0, <2.0.0
  │  └─ plugin 0.4.1  asked >=0.4.0, <0.5.0
  └─ codec 1.1.0      asked >=1.1.0, <2.0.0
     └─ maths 1.2.0   asked >=1.1.0, <2.0.0
```

## When it fails

`examples/diamond.treaty` is the classic diamond: `app` wants `left` and
`right`, and they want incompatible versions of `base`.

```
$ treaty solve examples/diamond.treaty app
  no version of base can be chosen

  left 1.0.0   needs  base >=1.0.0, <2.0.0
  right 1.0.0  needs  base >=2.0.0, <3.0.0

  what remains after every requirement is applied
    nothing

  the requirements leave nothing: no version is in all of those ranges at once

  how those versions were chosen
    left 1.0.0
      app 1.0.0 needs left >=1.0.0, <2.0.0
        the root needs app
    right 1.0.0
      app 1.0.0 needs right >=1.0.0, <2.0.0
        the root needs app

  3 choices tried, 1 dead end, 0 backjumps
```

The exit code is `1`. The last block matters: it says *why* `left 1.0.0` and
`right 1.0.0` were in the conversation at all, which is the question people
actually ask when a resolution fails three packages away from where they were
looking.

## The smallest amendment

```
$ treaty repair examples/diamond.treaty app
  1 change would settle it

    1. right 1.0.0: also accept base 1.0.0

  a treaty

  app    1.0.0  needs left, right  (root)
  base   1.0.0
  left   1.0.0  needs base
  right  1.0.0  needs base

  1 candidate amendment(s) tried
```

`repair` never edits your registry. It prints the amendment and the solution
that amendment would produce, so you can decide whether you want it. Candidates
come from the conflict and from the registry — everyone who asks for the
disputed package, not only the requirement the solver tripped over — and they
are tried in order of damage: un-yank before widen, widen before publish,
publish before drop.

## Checking somebody else's work

```
$ treaty solve examples/diamond.treaty app --json -o proof.json
wrote proof.json
```

The certificate is small enough to read:

```json
{
  "treaty": 1,
  "kind": "conflict",
  "root": "app",
  "range": "*",
  "target": "base",
  "verdict": "disjoint",
  "combined": "<none>",
  "decided": null,
  "demands": [
    { "package": "left",  "version": "1.0.0", "target": "base", "range": ">=1.0.0, <2.0.0" },
    { "package": "right", "version": "1.0.0", "target": "base", "range": ">=2.0.0, <3.0.0" }
  ]
}
```

```
$ treaty audit examples/diamond.treaty proof.json
sound: 2 requirements really do leave <none>, and the stated reason holds
```

Change the verdict to `"absent"` by hand and the same command refuses it:

```
$ treaty audit examples/diamond.treaty forged.json
unsound (1 problem)
  - the requirements are disjoint, not merely unsatisfied
```

The audit does not trust the resolver that produced the file. It reads the
registry again, checks that each cited release still exists and still carries
the range the file attributes to it, intersects those ranges itself, and
compares. `examples/tamper.py` does this systematically: **7 kinds of conflict
certificate tampering and 4 kinds of solution certificate tampering, 11 in
total**, and all 11 are refused with the specific problem named.

## Lockfiles

```
$ treaty lock examples/plain.treaty app -o treaty.lock
wrote treaty.lock (4 packages)

$ cat treaty.lock
{
  "treaty": 1,
  "root": "app",
  "versions": {
    "app": "1.0.0",
    "http": "2.1.0",
    "json": "1.4.0",
    "tls": "1.1.0"
  }
}

$ treaty solve examples/plain.treaty app --lock treaty.lock
```

A lockfile records a decision, and a decision is binding only while it still
works. The locked versions are tried first; if a new requirement has made one of
them impossible, the lock loses and the solver moves on. This is the opposite of
a pin, and it is deliberate: a pin turns a stale lockfile into a bug report, and
a preference turns it into a starting point.

## Every command

| command | what it does | exit |
| --- | --- | --- |
| `solve REGISTRY ROOT` | resolve, or explain why it cannot | 0 / 1 |
| `check REGISTRY FILE` | verify a solution certificate | 0 / 1 |
| `audit REGISTRY FILE` | verify a conflict certificate | 0 / 1 |
| `repair REGISTRY ROOT` | the smallest amendment that would settle it | 0 / 1 |
| `versions REGISTRY PKG` | list versions, marking yanked and prerelease | 0 / 1 |
| `graph REGISTRY ROOT` | the resolved tree, with the range on each edge | 0 / 1 |
| `lock REGISTRY ROOT` | resolve and write a lockfile | 0 / 1 |
| `fmt REGISTRY [--write]` | rewrite a registry in canonical form | 0 / 2 |
| `demo` | run every built-in scenario and check the answers | 0 / 1 |
| `version` | print the version | 0 |

Exit code `2` is always "the input was not a registry, a range, or a
certificate", and it always comes with a hint:

```
$ treaty solve broken.treaty app
treaty: bad registry: broken.treaty:2: '1.2.3+build.7' carries build metadata
  hint: build metadata does not take part in precedence, so two versions differing
        only in it would be the same version; remove it
```

## The range language

| written | canonical form, and the rule behind it |
| --- | --- |
| `^1.2.3` | `>=1.2.3, <2.0.0` — caret allows later minors and patches |
| `^0.2.3` | `>=0.2.3, <0.3.0` — for `0.x` the caret stops at the next minor |
| `~1.2.3` | `>=1.2.3, <1.3.0` — tilde allows patches only |
| `1.2` | `>=1.2.0, <1.3.0` — two parts is a minor range |
| `1.2.3 - 2.0.0` | `>=1.2.3, <=2.0.0` — the hyphen form includes both ends |
| `^1.0 \|\| ^2.0` | `>=1.0.0, <3.0.0` — touching spans merge into one |
| `>=1.0, <2.0, !=1.5.0` | `>=1.0.0, <1.5.0 \|\| >1.5.0, <2.0.0` — `!=` is a hole, not a filter |
| `*` | `*` — every version |
| `<none>` | `<none>` — no version at all |

Everything on the right is what `treaty fmt` writes and what the parser reads
back, which is how the set algebra stays honest: two ranges are equal exactly
when they print the same.

## Why it is built this way

**A range is a union of spans.** The alternative — keep the original text and
test versions against it — cannot answer "what is left if these two must both
hold?" without enumerating published versions, and the answer would then depend
on what happens to be published. Storing the set means the empty intersection is
visible before any version is considered, which is why the diamond is reported as
*disjoint* (a fact about the requirements) rather than *absent* (a fact about the
registry). Those two lead to different fixes.

**Newest first, with backjumping.** Newest-first is what users expect and what
makes the common case cheap. Backjumping matters for the uncommon case: in a
registry of 40 packages the resolver visits 248 nodes and jumps back 69 times
before settling, and a version-by-version retreat from the deepest point would
visit far more. The rule is simple to state — a dead end records the packages
whose requirements caused it, and if the current choice is not one of them, there
is nothing to learn from trying its other versions.

**Conflicts are reported at their most general.** The search may find a dead end
deep inside a branch, but the conflict printed is the most general one along the
path — fewest culprits, most demands — because re-blaming pushes the accusation
upward until it becomes empty, and an empty accusation helps nobody.

**Repair is a search too.** "Try the smallest change" is only meaningful if
"smallest" is ordered rather than guessed: one edit before two, and within one
edit, un-yank → widen → publish → drop. Combinations are enumerated in that
order and each is verified by actually resolving the amended registry. An
amendment that does not produce a working set of versions is never reported.

**Two verifiers, no shared code with the solver.** `check` and `audit` read the
certificate and the registry and re-derive the claim independently. If they
agreed with the solver because they called the solver, they would prove nothing.

## How it performs

`examples/bench.py` builds a reproducible registry (five versions per package,
two dependencies per version, random but seeded) and resolves it:

```
$ python examples/bench.py
  packages   result     choices   dead ends   backjumps      time
        20   solved          18           3           0      0.9 ms
        40   solved         248          73          69     14.4 ms
        60   solved          59          16          16      4.1 ms
       100   solved          74          13          17      7.0 ms
```

The 40-package row is the interesting one: it is not slower because it is
bigger, but because that seed produces ranges that almost fit, which is the
case where backjumping earns its keep. The counts are exact and reproducible;
the milliseconds move by a few tenths between runs, so read them as an order of
magnitude rather than as a benchmark.

## Install and run from a checkout

```bash
git clone https://github.com/18971181532/treaty
cd treaty
python run_tests.py          # 232 tests
python run_demos.py          # 10 built-in scenarios
python examples/tamper.py    # 11 forgeries, 11 refusals
python examples/bench.py     # the table above
```

## Directory layout

```
treaty/
├── treaty/                 13 modules, 2,899 lines, no dependencies
│   ├── version.py          SemVer 2.0.0 and its total order
│   ├── range.py            spans, the set algebra, the range language
│   ├── registry.py         the text format, and every error it can raise
│   ├── solver.py           the search, the conflict record, the stats
│   ├── explain.py          the report, the tree, the JSON certificates
│   ├── audit.py            check and audit, independent of the solver
│   ├── repair.py           amendments, ranked and verified
│   ├── lock.py             decisions written down
│   ├── scenarios.py        10 registries with declared outcomes
│   ├── cli.py              10 subcommands and the exit codes
│   ├── ink.py              colour, applied only at the edge
│   ├── errors.py           errors that carry a hint
│   └── __init__.py         public API
├── tests/                  12 files, 2,050 lines, 232 tests
├── examples/
│   ├── plain.treaty        nothing wrong with it
│   ├── studio.treaty       5 packages, a yanked release, a prerelease
│   ├── diamond.treaty      a conflict worth explaining
│   ├── tamper.py           11 forgeries, each refused with a reason
│   └── bench.py            the reproducible size/time table
├── docs/architecture.svg
├── run.py                  run from a checkout
├── run_tests.py            the whole suite
├── run_demos.py            the scenario matrix
└── pyproject.toml
```

## Tests

**232 tests in 12 files.** They are not smoke tests:

| file | tests | what it holds the code to |
| --- | --- | --- |
| `test_version.py` | 21 | ordering, prerelease rules, and the refusal of build metadata |
| `test_range.py` | 33 | parsing, canonical form, and set algebra against a model |
| `test_registry.py` | 25 | the format, round trips, and every parse error |
| `test_solver.py` | 17 | solve, conflict, backjump, cycle, budget |
| `test_properties.py` | 10 | random ranges and random registries, each answer checked independently |
| `test_explain.py` | 12 | reports, trees, and JSON certificates |
| `test_audit.py` | 15 | honest files pass, and lies are refused for the right reason |
| `test_repair.py` | 21 | the smallest edit really is one edit, and it really resolves |
| `test_lock.py` | 13 | round trip, refusals, and a stale pin losing |
| `test_scenarios.py` | 18 | all 10 scenarios match their declared outcome |
| `test_cli.py` | 31 | every subcommand, both exit codes, and both `--color` positions |
| `test_examples.py` | 16 | every shipped example parses, resolves, and stays canonical |

`test_properties.py` is the one worth reading: it generates random registries,
resolves them, and then checks the answer with a separate brute-force checker
that shares no code with the solver. A solution is accepted only if every
requirement of every chosen release is satisfied; a conflict is accepted only if
the reported demands really are unsatisfiable together.

CI runs all of it on Linux, macOS and Windows for Python 3.10 through 3.13, then
runs the scenario matrix, the tamper script, and the installed `treaty` command
on each of the twelve combinations.

## Honest limits

- **No optional dependencies, no platform markers, no feature flags.** A
  requirement is a package and a range.
- **No re-resolution minimality.** When a registry changes, `treaty` resolves
  from scratch; the lockfile makes the previous answer the first candidate, but
  it does not compute the smallest set of changes between two solutions.
- **Repair looks one level deep.** Amendments are derived from the conflict that
  was reported, and up to two of them are combined. A case that needs three
  simultaneous edits is reported as unrepaired rather than searched forever.
- **One package, one version.** No side-by-side majors, no `^1 || ^2` installed
  twice under different names.
- **The worst case is exponential**, as it is for every resolver of this shape.
  There is a budget (200,000 nodes by default) and exceeding it is an error, not
  a hang.
- **Not a package manager.** treaty reads a registry file and answers questions
  about it. It does not download, unpack, or run anything.

## License

MIT. See [LICENSE](LICENSE).

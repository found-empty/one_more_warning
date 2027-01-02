# One More Warning

**Your build is clean. Now turn on one more warning.**

One More Warning finds the compiler warnings your project doesn't have enabled yet, measures what each one would cost on your code, and proposes the next one to switch on. When you fix that one, it proposes another.

Part of [Found Empty](https://found-empty.com), a family of tools that check whether a project's safety gates actually do anything.

> **Status: early.** `report`, `next` and `check` work with GCC and Clang. Nothing is released yet. What is still to come is in the [design](docs/design.md) and the issues.

## Why

Most projects stop at `-Wall -Wextra` (or `/W4`) and treat zero warnings as the finish line. But those flags cover only part of what the compiler can tell you:

- On GCC 13.3, **87 C++ warnings are still off** after `-Wall -Wextra`, including `-Wshadow`, `-Wconversion`, `-Wold-style-cast`, `-Wnon-virtual-dtor`, `-Wnull-dereference` and `-Wduplicated-branches`.
- On Clang 18, `-Wall` and `-Wextra` together reach a small fraction of its 884 warning flags.

Nobody knows which of those to enable next, or what it would cost. A ratchet stops new warnings creeping in, then has nothing left to say once you reach zero. One More Warning picks up where a ratchet stops: every clean build earns a new rung.

## How it works

1. **Read what you have.** It reads the warning flags from your build and asks the compiler which warnings they actually enable.
2. **Discover what you don't.** It asks the installed compiler for its full warning list (`g++ -Q --help=warnings`, `diagtool tree`) and works out what is still off. The list always comes from your compiler, never a hard-coded table, so it stays correct across versions.
3. **Trial-build once with everything on.** Every diagnostic carries its warning name (`[-Wshadow]`, `C4100`), so a single build tells it how many hits each warning would produce, and where. It compiles as your build does, optimisation included, so the counts are what your build would say. A second build checks that the warnings it calls free really add nothing.
4. **Rank the candidates.** Warnings with zero hits are free: enable them today. The rest are ordered by value against the number of fixes needed.
5. **Propose the next rung.** When your build is clean, it suggests one warning, with the list of places to fix.
6. **Hold the line.** Every warning you have climbed is treated as an error from then on.

## Example (illustrative)

```text
$ one-more-warning report
g++ (GCC) 15.2.0, C++: 47 files, 138 warnings on in all of them

Free rungs (0 hits, enable today):
  -Wduplicated-cond  -Wlogical-op  -Wundef

Next rungs:
  warning             hits  files
  -Wshadow               3      2
  -Wnon-virtual-dtor     5      4
  -Wold-style-cast      41     17
```

## Usage

It needs Python 3.12, the project's own compiler and its `compile_commands.json`, which CMake (`-DCMAKE_EXPORT_COMPILE_COMMANDS=ON`), Meson and Bear write. For Clang it also needs `diagtool`, in LLVM's or the distribution's `clang-tools` package.

```sh
pip install git+https://github.com/found-empty/one_more_warning

one-more-warning report      # what is on, what is off, what each would cost
one-more-warning next        # the single next warning to enable, with its fixes
one-more-warning check       # CI mode: fail if a climbed warning is off, or not an error
```

`--build` names the `compile_commands.json` when there are several, and `--exclude DIR` leaves out code that is not the project's. `check` also reads the project's build files and CI configuration, through [emptyproof](https://github.com/found-empty/emptyproof), and says whether CI's builds make each climbed warning an error. That reading is new: it fails `check` only with `--ci`, and `check --local` leaves it out. The exit status is 0 for a good answer, 1 for a bad one and 2 for none. `report` and `next` take about as long as two clean builds, and write nothing into the project.

What the project has decided goes in `.one-more-warning.toml`, at its root:

```toml
[[climbed]]
warning = "-Wshadow"
compiler = "gcc"

[[declined]]
warning = "-Wfloat-equal"
reason = "The geometry code compares exact values on purpose."
```

What the project has decided goes in `.one-more-warning.toml`, at its root:

```toml
[[climbed]]
warning = "-Wshadow"
compiler = "gcc"

[[declined]]
warning = "-Wfloat-equal"
reason = "The geometry code compares exact values on purpose."
```

## Compilers

| Compiler | Warning discovery | Status |
| --- | --- | --- |
| GCC | `-Q --help=warnings`, diffed with and without each group flag | Works |
| Clang | `diagtool show-enabled` and `diagtool tree` | Works |
| MSVC | `/Wall`, with a table of warning levels built from Microsoft's documentation | Planned, later |

clang-tidy checks and other analyzers have the same shape and may become ladders of their own.

## Design principles

- **The compiler is the source of truth.** Warning lists and group memberships are generated from the installed compiler every run.
- **No silent climbing (planned).** A rung only counts if your suppression count didn't rise while you reached it. Silencing a warning with `NOLINT` or a pragma isn't progress. (Pairs with [Found Silent](https://github.com/found-empty/found_silent).)
- **Opinionated, but overridable.** Some warnings state facts rather than problems (`-Wpadded`, `-Wabi`, `-Wsystem-headers`). They are skipped by default. Any warning can be declined with a recorded reason.
- **Small steps.** One warning at a time, so each change is a reviewable pull request.

## Open questions

- How to keep trial builds affordable on large C++ projects: incremental, or sampled?
- How to integrate with CMake and other build systems.

## The Found Empty family

| Tool | What it does |
| --- | --- |
| [emptyproof](https://github.com/found-empty/emptyproof) | Checks whether a project's practices are enforced, not just present |
| [Mutant Strain](https://github.com/found-empty/mutant_strain) | Mutation testing for C++: do your tests prove anything? |
| **One More Warning** | Proposes the next compiler warning to enable |
| [Found Silent](https://github.com/found-empty/found_silent) | Counts every way a codebase silences its own checks |
| [emptywatch](https://github.com/found-empty/emptywatch) | Verifies settings and merge history match what the project claims |

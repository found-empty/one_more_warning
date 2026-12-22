# One More Warning

**Your build is clean. Now turn on one more warning.**

One More Warning finds the compiler warnings your project doesn't have enabled yet, measures what each one would cost on your code, and proposes the next one to switch on. When you fix that one, it proposes another.

Part of [Found Empty](https://found-empty.com), a family of tools that check whether a project's safety gates actually do anything.

> **Status: design stage.** Nothing here is released yet. This README describes what the tool will do; commands and output below are illustrative. Feedback on the design is very welcome in the issues.

## Why

Most projects stop at `-Wall -Wextra` (or `/W4`) and treat zero warnings as the finish line. But those flags cover only part of what the compiler can tell you:

- On GCC 13.3, **87 C++ warnings are still off** after `-Wall -Wextra`, including `-Wshadow`, `-Wconversion`, `-Wold-style-cast`, `-Wnon-virtual-dtor`, `-Wnull-dereference` and `-Wduplicated-branches`.
- On Clang 18, `-Wall` and `-Wextra` together reach a small fraction of its 884 warning flags.

Nobody knows which of those to enable next, or what it would cost. A ratchet stops new warnings creeping in, then has nothing left to say once you reach zero. One More Warning picks up where a ratchet stops: every clean build earns a new rung.

## How it works

1. **Read what you have.** It reads the warning flags from your build and asks the compiler which warnings they actually enable.
2. **Discover what you don't.** It asks the installed compiler for its full warning list (`g++ -Q --help=warnings`, `diagtool tree`) and works out what is still off. The list always comes from your compiler, never a hard-coded table, so it stays correct across versions.
3. **Trial-build once with everything on.** Every diagnostic carries its warning name (`[-Wshadow]`, `C4100`), so a single build tells it how many hits each warning would produce, and where.
4. **Rank the candidates.** Warnings with zero hits are free: enable them today. The rest are ordered by value against the number of fixes needed.
5. **Propose the next rung.** When your build is clean, it suggests one warning, with the list of places to fix.
6. **Hold the line.** Every warning you have climbed is treated as an error from then on.

## Example (illustrative)

```text
$ one-more-warning report
Compiler: g++ 14.2   Baseline: -Wall -Wextra -Werror

Free rungs (0 hits, enable today):
  -Wduplicated-cond  -Wlogical-op  -Wnull-dereference  -Wextra-semi  (+11 more)

Next rungs:
  warning                   hits  files
  -Wshadow                     3      2
  -Wnon-virtual-dtor           5      4
  -Wold-style-cast            41     17
  -Wconversion             1,204    163

Suggested next: -Wshadow (3 fixes)
```

## Planned usage

```sh
pip install one-more-warning

one-more-warning report      # what is on, what is off, what each would cost
one-more-warning next        # the single next warning to enable, with its fixes
one-more-warning check       # CI mode: fail if a climbed warning reappears
```

## Compilers

| Compiler | Warning discovery | Status |
| --- | --- | --- |
| GCC | `-Q --help=warnings`, diffed with and without each group flag | Planned, first |
| Clang | `-Weverything` and `diagtool tree` | Planned, first |
| MSVC | `/Wall`, with a table of warning levels built from Microsoft's documentation | Planned, later |

clang-tidy checks and other analyzers have the same shape and may become ladders of their own.

## Design principles

- **The compiler is the source of truth.** Warning lists and group memberships are generated from the installed compiler every run.
- **No silent climbing.** A rung only counts if your suppression count didn't rise while you reached it. Silencing a warning with `NOLINT` or a pragma isn't progress. (Pairs with [Found Silent](https://github.com/found-empty/found_silent).)
- **Opinionated, but overridable.** Some warnings state facts rather than problems (`-Wpadded`, `-Wabi`, `-Wsystem-headers`). They are skipped by default. Any warning can be declined with a recorded reason.
- **Small steps.** One warning at a time, so each change is a reviewable pull request.

## Open questions

- Single warnings, or named levels (bundles) that give a project a number to quote?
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



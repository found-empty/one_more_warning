# One More Warning design

Status: initial design, for review. Nothing here is built yet. Each decision gives its reason; the ones marked **to review** are proposals the README left open.

## Decided

- **Single rungs.** One warning is the unit of progress, as the README's "Small steps" says. The number a project quotes is the rungs it has climbed. Named levels may come later, derived from rungs, never as the mechanism.

## Proposed

### Stack

Python 3.10+, packaged for `pip install one-more-warning`, with emptyproof's gates: ruff, mypy strict, pytest with branch coverage, mutation testing, and emptyproof itself on CI. No dependencies beyond the standard library at first; the compilers are run as programs.

### What a project's build is (**to review**)

The build is read through `compile_commands.json`, which CMake (`CMAKE_EXPORT_COMPILE_COMMANDS`) and Meson write, and Bear records for any other build. It names every translation unit with its exact flags, so the tool needs no knowledge of each build system and never edits build files. A project without one is told how to make it, and the tool stops.

### The state file

`.one-more-warning.toml` in the repository holds what the project has decided:

- the rungs climbed, in order, each with the compiler it was climbed on;
- warnings declined, each with its written reason;
- the baseline suppression count when each rung was climbed (see "No silent climbing").

`next` writes nothing; the project adds the rung when it lands the fixes. Climbed warnings still have to be enabled in the build: `check` verifies that, from `compile_commands.json`.

### Trial builds (**to review**)

One trial build per compiler, with every warning that is still off enabled at once:

- `-fsyntax-only` by default, which is fast and enough for most front-end warnings.
- Warnings that need the optimiser or code generation (GCC's `-Wnull-dereference`, `-Wmaybe-uninitialized`, `-Wstringop-*`) are listed as needing a full build, and counted only with `--codegen`, which compiles at the project's own optimisation level.
- Results are cached per translation unit, by its flags and the hash of its preprocessed text, so a second run only rebuilds what changed.
- `--sample N` checks N translation units chosen by a fixed seed, for a first look at a large project. A sampled count is labelled as an estimate, and `next` never proposes a rung from a sample alone.

### Ranking

Free rungs (zero hits) first, then by hits, fewest first. Value is not judged by the tool beyond the default skip list ("facts, not problems": `-Wpadded`, `-Wabi`, `-Wsystem-headers` and the like), which lives in a data file per compiler so it can be reviewed and overridden.

### Hold the line

`check` fails when a climbed warning is off in any translation unit, or would be reported without being an error (`-Werror=<warning>` or global `-Werror`). Hits in system headers and in third-party code (outside the repository) are not counted.

### No silent climbing

A rung counts only if suppressions of that warning (`#pragma GCC diagnostic ignored "-Wshadow"`, `-Wno-shadow` on one target, `NOLINT`-style markers) did not rise while it was climbed. The count comes from Found Silent once it exists; until then, One More Warning reads pragmas and `-Wno-` flags itself, from the same compile commands.

### Compilers

GCC and Clang first. Each warning list comes from the installed compiler every run (`g++ -Q --help=warnings`, Clang's `-Weverything` with `diagtool tree`), never a table in the code. MSVC later, with a table built from Microsoft's documentation, because it cannot list its own warnings.

## Not decided yet

- How a project with several compilers climbs: one ladder per compiler, or one shared ladder where a rung counts once every compiler has it.
- clang-tidy and other analyzers as ladders of their own.

# One More Warning design

Status: the first version is built: `report`, `next` and `check`, for GCC and Clang. "Not built yet" lists the rest. Each decision gives its reason.

## Decided

- **Single rungs.** One warning is the unit of progress, as the README's "Small steps" says. The number a project quotes is the rungs it has climbed. Named levels may come later, derived from rungs, never as the mechanism.
- **What is found of CI's builds is said, and counts only with `--ci` (2027-01-02).** emptyproof's reading of CI still gives wrong answers in ordinary projects ([emptyproof #1046](https://github.com/found-empty/emptyproof/issues/1046) to [#1049](https://github.com/found-empty/emptyproof/issues/1049)), and a wrong slip fails a project's CI. `check` fails on the local build by default; `--ci` is to become the default once those are fixed. ([#18](https://github.com/found-empty/one_more_warning/issues/18))
- **emptyproof at one commit (2027-01-02).** Until emptyproof's first release, One More Warning pins one commit of its `main` branch by its full id, as Found Silent does, and moves the pin when the API it reads changes. PyPI takes no package with such a pin, so One More Warning's own first release waits for emptyproof's. ([#18](https://github.com/found-empty/one_more_warning/issues/18))

## Not built yet

- The rest of what is taken from emptyproof ("On emptyproof"): silences, code roles, and trial builds on each compiler CI uses. `--exclude` names the code that is not the project's until then. `check` asks emptyproof whether CI makes a climbed warning an error, and fails on the answer only with `--ci`; whether CI's builds have it on is read from the local build only.
- `--sample` and the cache ("Trial builds").
- MSVC.

## Design

### Stack

Python 3.12+, packaged for `pip install one-more-warning`, with emptyproof's gates: ruff, mypy strict, pytest with branch coverage, mutation testing, and emptyproof itself on CI. It depends on emptyproof (see "On emptyproof") and nothing else; the compilers are run as programs.

### On emptyproof

Much of what One More Warning needs to know about a project, emptyproof reads already. One More Warning calls emptyproof's public API ([found-empty/emptyproof#975](https://github.com/found-empty/emptyproof/issues/975)) for it, rather than keeping a second copy:

- **Silences** of a warning: pragmas, `-Wno-` flags on one target, NOLINT-style markers ("No silent climbing").
- **Code roles:** which files are vendored, test, example or product ("Hold the line").
- **The compilers CI builds with,** per job ("Compilers").
- **Warning flags in the build files,** per target and compiler, and whether CI makes warnings errors ("What a project's build is", "Hold the line").

What only One More Warning does is its own: trial builds, counting each warning's hits, ranking, and the ladder.

### What a project's build is

The build is read through `compile_commands.json`, which CMake (`CMAKE_EXPORT_COMPILE_COMMANDS`) and Meson write, and Bear records for any other build. It names every translation unit with its exact flags, so the tool needs no knowledge of each build system and never edits build files. A project without one is told how to make it, and the tool stops.

`compile_commands.json` describes one configured build, on one compiler. emptyproof's reading of the build files and CI adds the rest: the flags other compilers' branches set (`if(MSVC)`, a Meson `get_id()` test) and the flags CI passes. The two are compared: a warning enabled locally but not in CI's builds is not held (see "Hold the line").

### The state file

`.one-more-warning.toml` in the repository holds what the project has decided:

- the rungs climbed, in order, each with the compiler it was climbed on;
- warnings declined, each with its written reason;
- the baseline suppression count when each rung was climbed (see "No silent climbing").

`next` writes nothing; the project adds the rung when it lands the fixes. Climbed warnings still have to be enabled in the build: `check` verifies that, from `compile_commands.json`.

### Trial builds

Per compiler, every file is compiled with every warning that is still off enabled at once:

- It is a full compile with the project's own flags and optimisation level, its output thrown away, because the report is to say what the build would. `-fsyntax-only` is several times faster, but GCC then gives none of `-Wunused-function`, `-Wimplicit-fallthrough`, `-Walloc-zero` and many others, which would look free. The report is run now and then, not in a loop.
- A few warnings are given only in a build with an option: GCC's `-Wnull-dereference` needs `-O2`. Without the option, they are listed under it, not counted.
- A hit's name is not always the flag that turned it on: GCC calls what `-Wformat-signedness` finds `-Wformat=`. The flag behind such a hit is found by compiling its file again with fewer and fewer of them on.
- A second build, with only the warnings that look free, checks that they add no hit.
- Results are cached per translation unit, by its flags and the hash of its preprocessed text, so a second run only rebuilds what changed.
- `--sample N` checks N translation units chosen by a fixed seed, for a first look at a large project. A sampled count is labelled as an estimate, and `next` never proposes a rung from a sample alone.

### Ranking

Free rungs (zero hits) first, then by hits, fewest first. Value is not judged by the tool beyond the default skip list ("facts, not problems": `-Wpadded`, `-Wabi`, `-Wsystem-headers` and the like), which lives in a data file per compiler so it can be reviewed and overridden.

### Hold the line

`check` fails when a climbed warning is off in any translation unit, or would be reported without being an error (`-Werror=<warning>` or global `-Werror`). It reads CI's builds too, by emptyproof's warnings-as-errors answer for each compiler: a rung held only locally is not held. For now what it finds is said, with a line that it is not counted; it counts towards the exit status with `--ci` (see "Decided"). In CI's builds with the compiler a warning was climbed on, for C and for C++:

- it is held where emptyproof's answer is yes, or a build file sets `-Werror=<warning>` for every build: behind no switch, on every platform, in every configuration, with nothing of it unread (in a Makefile, Autotools or Bazel the targets a flag reaches are not worked out, so it is not known). Which targets that flag reaches in CMake or Meson is the local build's to say;
- it has slipped where nothing below leaves it open and either the top build file sets `-Wno-error=<warning>` for every build and every target, or the answer is no;
- it is not known where emptyproof cannot tell. That is where its answer is unknown; where `-Werror=<warning>` is set for some builds only, or only in CI; where `-Wno-error=<warning>` is set for some builds or targets only, or beside a `-Werror=<warning>`, the later of which a build takes; where a flag is not resolved (`${FLAGS}`: it may be the warning's own, or the one that undoes it); where something that may set a flag was not read (a CMake toolchain file); where no CI job is seen to build, or none with that compiler. `check` then says why, and with `--ci` gives no answer (exit status 2), as it does when emptyproof cannot use the project's `.emptyproof.toml`.

A warning climbed on Clang is asked of Apple's Clang too, which emptyproof tells apart. A group flag (`-Werror=all`) is not read as making its warnings errors, here or in the local build.

`--local` checks the local build only.

Hits in system headers, and in code emptyproof's roles name vendored (outside the repository, or inside it, such as `third_party/`), are not counted.

emptyproof could check the same from its side, reading `.one-more-warning.toml` (listed in #975 for later).

### No silent climbing

A rung counts only if suppressions of that warning (`#pragma GCC diagnostic ignored "-Wshadow"`, `-Wno-shadow` on one target, `NOLINT`-style markers) did not rise while it was climbed. The count comes from emptyproof's silences (`emptyproof.api.silences`, [found-empty/emptyproof#974](https://github.com/found-empty/emptyproof/issues/974)), the same function behind Found Silent, filtered to that warning.

### Compilers

GCC and Clang first. Which compilers a project uses comes from emptyproof's reading of CI (matrix entries, toolchain setup, presets), so a trial runs on each compiler CI builds with. Each warning list comes from the installed compiler every run (`g++ -Q --help=warnings`, Clang's `-Weverything` with `diagtool tree`), never a table in the code. MSVC later, with a table built from Microsoft's documentation, because it cannot list its own warnings.

## Not decided yet

- How a project with several compilers climbs: one ladder per compiler, or one shared ladder where a rung counts once every compiler has it.
- clang-tidy and other analyzers as ladders of their own.

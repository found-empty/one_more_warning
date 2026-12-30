"""The trial build: every file compiled as the build compiles it, with more warnings on, and the hits counted."""

from __future__ import annotations

import re
import tempfile
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from one_more_warning.build import Unit
from one_more_warning.compilers import Compiler, run

# One line for each diagnostic, without the source, and no stopping after a number of errors.
FORMAT = {
    "gcc": ("-fno-diagnostics-show-caret", "-fdiagnostics-color=never", "-fmax-errors=0"),
    "clang": ("-fno-caret-diagnostics", "-fno-color-diagnostics", "-ferror-limit=0"),
}
# Flags that keep a warning from being one, and those that write files beside the output's own.
_LEFT_OUT = re.compile(r"-w$|-Werror(=|$)|--?save-temps|-gsplit-dwarf")
# `file:line:column: warning: text [-Wname]`; a warning about the command line has a program for the file. A warning
# with levels ends in `=`.
_DIAGNOSTIC = re.compile(
    r"^(?:(?P<file>.+?):(?P<line>\d+):(?:(?P<column>\d+):)?|[^:]+:) (?P<severity>warning|error|fatal error): "
    r"(?P<text>.*?)(?: \[(?:-Werror,)?(?P<name>-W[^],\s]+?)=?\])?$"
)


@dataclass(frozen=True, slots=True, order=True)
class Hit:
    """One place a warning reports; line 0 is the whole file."""

    file: Path
    line: int
    column: int
    # The name the compiler gives it, which is not always the flag that turned it on.
    warning: str
    text: str = field(compare=False)


@dataclass(frozen=True, slots=True)
class Checked:
    """What compiling one file with some warnings on gave."""

    unit: Unit
    warnings: Sequence[str]
    hits: list[Hit]
    # Its first error, when it does not compile.
    error: str | None


@dataclass(frozen=True, slots=True)
class Trial:
    """What a trial build found."""

    # The hits in the project's own code that each file's compilation gave.
    hits: dict[Unit, frozenset[Hit]]
    # Hits outside the project's own code, which count for nothing.
    elsewhere: int
    # The files that did not compile, each with the first error.
    failed: tuple[tuple[Path, str], ...]


@dataclass(frozen=True, slots=True)
class Own:
    """The project's own code: what is under its root, but not in a folder left out."""

    root: Path
    left_out: tuple[Path, ...] = ()

    def has(self, file: Path) -> bool:
        return file.is_relative_to(self.root) and not any(file.is_relative_to(folder) for folder in self.left_out)


@dataclass(frozen=True, slots=True)
class Trials:
    """How to run a trial build: with which compiler, whose hits count, and how many files at a time."""

    compiler: Compiler
    own: Own
    jobs: int

    def build(self, units: Sequence[Unit], warnings: Sequence[str]) -> Trial:
        """Compile each of `units` with `warnings` on."""
        checked = self.each([(unit, warnings) for unit in units])
        every = {hit for each in checked for hit in each.hits}
        return Trial(
            {each.unit: self._ours(each.hits) for each in checked},
            len(every) - len(self._ours(every)),
            tuple((each.unit.file.resolve(), each.error) for each in checked if each.error),
        )

    def each(self, work: Sequence[tuple[Unit, Sequence[str]]]) -> list[Checked]:
        """Compile each file with the warnings beside it on."""
        with ThreadPoolExecutor(max_workers=self.jobs) as pool:
            return list(pool.map(lambda task: _checked(self.compiler, *task), work))

    def _ours(self, hits: Iterable[Hit]) -> frozenset[Hit]:
        return frozenset(hit for hit in hits if self.own.has(hit.file))


def command(compiler: Compiler, unit: Unit, warnings: Iterable[str], output: str) -> list[str]:
    """The command that compiles `unit` with `warnings` on, and no warning an error."""
    kept = [each for each in unit.arguments if not _LEFT_OUT.match(each)]
    # With link-time optimisation, some warnings would wait for the link.
    ends = ("-fno-lto", "-S", "-o", output, str(unit.file))
    return [compiler.command, *kept, *FORMAT[compiler.kind], *warnings, *ends]


def _checked(compiler: Compiler, unit: Unit, warnings: Sequence[str]) -> Checked:
    # What some flags write beside the output goes with it.
    with tempfile.TemporaryDirectory() as folder:
        ran = run(command(compiler, unit, warnings, str(Path(folder) / unit.file.name)), unit.directory)
    hits, error = parse(ran.stderr, unit)
    said = error or f"{compiler.command} exited with status {ran.returncode}"
    return Checked(unit, warnings, hits, said if ran.returncode else None)


def parse(output: str, unit: Unit) -> tuple[list[Hit], str | None]:
    """The hits and the first error in what a compiler wrote about `unit`."""
    hits: list[Hit] = []
    errors: list[str] = []
    for match in filter(None, map(_DIAGNOSTIC.match, output.splitlines())):
        if match["severity"] != "warning":
            errors.append(match["text"])
        elif match["name"] is not None:
            hits.append(_hit(match, unit))
    return hits, next(iter(errors), None)


def _hit(match: re.Match[str], unit: Unit) -> Hit:
    file = unit.directory / match["file"] if match["file"] else unit.file
    line, column = int(match["line"] or 0), int(match["column"] or 0)
    return Hit(file.resolve(), line, column, match["name"], match["text"])

"""What each compiler can warn about, and what a command line turns on: always asked of the installed compiler."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from one_more_warning.build import Unit

POLICY = Path(__file__).with_name("policy")
EMPTY_FILE = {"c": "empty.c", "c++": "empty.cpp"}
LANGUAGE_NAMES = {"c": "C", "c++": "C++"}
_GCC_ROW = re.compile(r"^\s+(-W\S+)\s*(.*?)\s*$")
# What a warning that takes a level or a limit has for "off".
_GCC_OFF = ("0", "none", "9223372036854775807 bytes")
_GCC_LEVEL = re.compile(r"([^=]+)=")
_GCC_REFUSED = re.compile(r"command-line option '(-W[^']+)'")
_CLANG_ROW = re.compile(r"^([A-Z])?\s+\S+ \[(-W[^]]+)\]$")
_CLANG_GROUP = re.compile(r"^(\s*)(-W\S+)\s*$")
_ERROR = re.compile(r"-W(no-)?error(?:=(.+))?$")


class CompilerError(Exception):
    """A compiler cannot be asked; the message says why."""


@dataclass(frozen=True, slots=True)
class Policy:
    """Which of a compiler's warnings are never proposed, with why, and which only some builds can count."""

    facts: dict[str, str]
    # The option without which the build never gives each of these.
    needs: dict[str, tuple[str, ...]]
    # Those for languages other than C and C++.
    foreign: tuple[str, ...]

    @classmethod
    def load(cls, kind: str) -> Policy:
        table = tomllib.loads((POLICY / f"{kind}.toml").read_bytes().decode())
        return cls(
            table["facts"],
            {option: tuple(names) for option, names in table["needs"].items()},
            tuple(table["foreign"]["warnings"]),
        )

    def fact(self, warning: str) -> str | None:
        """Why `warning` is never proposed, or None."""
        return next((why for name, why in self.facts.items() if fnmatchcase(warning, name)), None)

    def is_foreign(self, warning: str) -> bool:
        return any(fnmatchcase(warning, name) for name in self.foreign)

    def lacks(self, warning: str, units: Iterable[Unit]) -> str | None:
        """The option that `warning` needs and one of `units` is compiled without, or None."""
        options = (option for option, names in self.needs.items() if any(fnmatchcase(warning, name) for name in names))
        needed = next(options, None)
        return needed if needed and not all(_has(unit.arguments, needed) for unit in units) else None


def _has(arguments: Sequence[str], option: str) -> bool:
    return optimised(arguments) if option == "-O2" else any(each.startswith(option) for each in arguments)


def optimised(arguments: Sequence[str]) -> bool:
    # The last level counts; every one but these does what `-O2` does, or more.
    level = next((each for each in reversed(arguments) if each.startswith("-O")), "-O0")
    return level not in ("-O0", "-O1", "-O", "-Og")


@dataclass(frozen=True, slots=True)
class Warnings:
    """What one command line makes of a compiler's warnings."""

    on: frozenset[str]
    off: frozenset[str]
    # Those of `on` that fail the build.
    errors: frozenset[str]
    # Those the compiler lists without saying whether they are on.
    unsaid: frozenset[str] = frozenset()
    # Those off that take a value the project has to choose, such as a size.
    valued: frozenset[str] = frozenset()


@dataclass(slots=True)
class Compiler:
    """One installed compiler."""

    command: str
    # "gcc" or "clang".
    kind: str
    # The first line of its `--version`.
    version: str
    policy: Policy
    diagtool: str | None = None
    _asked: dict[tuple[str, tuple[str, ...]], Warnings] = field(default_factory=dict)
    # Which of the warnings tried in each language GCC does not take.
    _refused: dict[tuple[str, frozenset[str]], frozenset[str]] = field(default_factory=dict)
    # How many of Clang's diagnostics each warning's name covers.
    _diagnostics: Counter[str] = field(default_factory=Counter)
    _groups: dict[str, frozenset[str]] | None = None

    @classmethod
    def identify(cls, command: str, directory: Path) -> Compiler:
        """The compiler that `command` runs in `directory`; CompilerError when it is not GCC or Clang."""
        # A command with a folder in it is relative to the one it runs in.
        path = str(directory / command) if os.sep in command else command
        said = run([path, "--version"]).stdout
        version = said.partition("\n")[0].strip()
        if "clang" in said.lower():
            return cls(path, "clang", version, Policy.load("clang"), _diagtool(path))
        if "Free Software Foundation" in said:
            return cls(path, "gcc", version, Policy.load("gcc"))
        raise CompilerError(f"{command} is not GCC or Clang, the compilers supported so far")

    def warnings(self, unit: Unit, *more: str) -> Warnings:
        """What the flags of `unit`, with `more` after them, make of this compiler's warnings."""
        key = (unit.language, (*unit.warning_arguments, *more))
        if key not in self._asked:
            asked = self._clang_warnings if self.kind == "clang" else self._gcc_warnings
            with tempfile.TemporaryDirectory() as folder:
                # Its suffix says the language.
                empty = Path(folder) / EMPTY_FILE[unit.language]
                empty.touch()
                self._asked[key] = asked(key[1], str(empty))
        return self._asked[key]

    def brings(self, units: Iterable[Unit], warning: str) -> frozenset[str]:
        """Every warning that turning `warning` on turns on in `units`: itself, and those a group stands for."""
        # `-Wpedantic` also turns on extensions its group does not list, so Clang is asked for that one.
        if self.kind == "clang" and warning != "-Wpedantic":
            off = frozenset().union(*(self.warnings(unit).off for unit in units))
            return frozenset({warning}) | (self._members().get(warning, frozenset()) & off)
        different = {(unit.language, unit.warning_arguments): unit for unit in units}.values()
        found = (self.warnings(unit, warning).on - self.warnings(unit).on for unit in different)
        return frozenset({warning}).union(*found)

    def _members(self) -> dict[str, frozenset[str]]:
        """Every warning below each one in Clang's groups."""
        if self._groups is None:
            listing = self._diagtool_says("tree")
            members: dict[str, set[str]] = {}
            above: list[tuple[int, str]] = []
            for match in map(_CLANG_GROUP.match, listing.splitlines()):
                if match is None:
                    continue
                depth, name = len(match[1]), match[2]
                above = [each for each in above if each[0] < depth]
                for _, group in above:
                    members.setdefault(group, set()).add(name)
                above.append((depth, name))
            self._groups = {group: frozenset(names) for group, names in members.items()}
        return self._groups

    def _diagtool_says(self, *arguments: str) -> str:
        if self.diagtool is None:
            raise CompilerError(f"diagtool, which lists the warnings of {self.version}, is not installed beside it")
        return run([self.diagtool, *arguments]).stdout

    def _gcc_warnings(self, arguments: Sequence[str], empty: str) -> Warnings:
        # GCC lists the warnings instead of compiling the file.
        ran = run([self.command, *arguments, "-Q", "--help=warnings", empty])
        rows = [(match[1], match[2]) for match in map(_GCC_ROW.match, ran.stdout.splitlines()) if match]
        if not rows:
            raise CompilerError(f"{self.command} does not list its warnings: {_said(ran)}")
        states, levels = self._gcc_states(rows, arguments, empty)
        # `-w` silences every warning, though GCC still lists them as enabled.
        on = frozenset() if "-w" in arguments else frozenset(name for name, state in states.items() if state)
        unsaid = frozenset(name for name, state in states.items() if state is None)
        off = frozenset(states) - on - unsaid
        valued = self._gcc_refuses(levels, empty) & off
        return Warnings(on, off - valued, _gcc_errors(arguments, on), unsaid, valued)

    def _gcc_states(
        self, rows: Sequence[tuple[str, str]], arguments: Sequence[str], empty: str
    ) -> tuple[dict[str, bool | None], frozenset[str]]:
        """Whether each warning for the language of `empty` is on, None if unknown; and which of them take a value."""
        states, levels = _gcc_listed(rows)
        # GCC 15 lists -Wunused-parameter as Modula-2's only, and GCC 16 some of Modula-2's as if for C: all are tried.
        elsewhere = {name for name, state in rows if state.startswith("[available in") and "=" not in name}
        refused = self._gcc_refuses(frozenset(states.keys() | elsewhere), empty)
        states = {name: state for name, state in (dict.fromkeys(elsewhere) | states).items() if name not in refused}
        states |= levels
        unsaid = frozenset(name for name, state in states.items() if state is None)
        # A flag that names one says it. Only -Wall is in no other group, so without its flag it is off.
        states |= {"-Wall": False} | {name: said for name in unsaid if (said := _named(name, arguments)) is not None}
        return states, frozenset(levels)

    def _gcc_refuses(self, names: frozenset[str], empty: str) -> frozenset[str]:
        """Which of `names` GCC does not take as flags for the language of the file `empty`."""
        key = (Path(empty).suffix, names)
        if key not in self._refused:
            ran = run([self.command, "-fsyntax-only", *sorted(names), empty])
            self._refused[key] = frozenset(_GCC_REFUSED.findall(ran.stderr))
        return self._refused[key]

    def _clang_warnings(self, arguments: Sequence[str], empty: str) -> Warnings:
        """The list is the same for C and C++; diagtool does not read the file, but needs one before Clang 23."""
        self._diagnostics = self._diagnostics or _counts(
            _clang_rows(self._diagtool_says("show-enabled", "-Weverything", empty))
        )
        if not self._diagnostics:
            raise CompilerError(f"{self.diagtool} does not list the warnings of {self.version}")
        shown = _clang_rows(self._diagtool_says("show-enabled", *arguments, empty))
        enabled = _counts(shown)
        # A name covers several diagnostics: it is on when all of them are, and an error when all of them are that.
        on = frozenset(name for name, count in self._diagnostics.items() if enabled[name] >= count)
        warned = {name for severity, name in shown if severity == "W"}
        return Warnings(on, frozenset(self._diagnostics) - on, on - warned)


def run(command: Sequence[str], directory: Path | None = None) -> subprocess.CompletedProcess[str]:
    """`command`, run in `directory` if it matters, with its messages in English."""
    environment = {**os.environ, "LC_ALL": "C"}
    try:
        return subprocess.run(command, cwd=directory, env=environment, capture_output=True, errors="replace")
    except OSError as error:
        raise CompilerError(f"cannot run {command[0]}: {error.strerror}") from error
    except ValueError as error:
        # An argument with a null byte in it, which JSON can hold and a command cannot.
        raise CompilerError(f"cannot run {command[0]}: {error}") from error


def _said(ran: subprocess.CompletedProcess[str]) -> str:
    return next((line for line in ran.stderr.splitlines() if line.strip()), "it said nothing")


def _diagtool(command: str) -> str | None:
    """The `diagtool` of the Clang that `command` runs: in its own folder, else named with its suffix."""
    found = shutil.which(command)
    if found is None:
        return None
    beside = Path(found).resolve().parent / "diagtool"
    if beside.is_file():
        return str(beside)
    suffix = re.search(r"-\d+$", Path(found).name)
    return shutil.which(f"diagtool{suffix[0]}") if suffix else None


def _clang_rows(listing: str) -> list[tuple[str | None, str]]:
    """Each diagnostic of a diagtool listing that has a warning's name, with its severity where the listing says."""
    return [(match[1], match[2]) for match in map(_CLANG_ROW.match, listing.splitlines()) if match]


def _counts(rows: Iterable[tuple[str | None, str]]) -> Counter[str]:
    return Counter(name for severity, name in rows if severity in ("W", "E", "F"))


def _gcc_listed(rows: Iterable[tuple[str, str]]) -> tuple[dict[str, bool | None], dict[str, bool | None]]:
    """Whether each warning GCC lists is on, or None where it does not say; those that take a value apart."""
    states: dict[str, bool | None] = {}
    levels: dict[str, bool | None] = {}
    for name, state in rows:
        level = _GCC_LEVEL.match(name)
        if state in ("[enabled]", "[disabled]"):
            states[name] = state == "[enabled]"
        elif level and re.match(r"\w", state):
            levels[level[1]] = state not in _GCC_OFF
        elif level and re.match(r"-\d", state):
            # Left to the language's version.
            levels[level[1]] = None
        elif not state and not level and not name.endswith("-"):
            states[name] = None
    return states, levels


def _named(warning: str, arguments: Sequence[str]) -> bool | None:
    """Whether the last of `arguments` that names `warning` turns it on; None when none does."""
    name = warning.removeprefix("-W")
    flags = {f"-W{name}": True, f"-Werror={name}": True, f"-Wno-{name}": False}
    return next((flags[each] for each in reversed(arguments) if each in flags), None)


def _gcc_errors(arguments: Sequence[str], on: frozenset[str]) -> frozenset[str]:
    """Which of `on` fail the build: `-Werror` makes all of them errors, `-W[no-]error=x` decides for x."""
    # The last flag about each warning decides; None stands for all of them. `-Werror=format=2` is about -Wformat.
    said: dict[str | None, bool] = {}
    for match in filter(None, map(_ERROR.match, arguments)):
        name = f"-W{match[2]}" if match[2] else None
        said[name if name is None or name in on else re.sub("=.*", "", name)] = match[1] is None
    return frozenset(name for name in on if said.get(name, said.get(None)))

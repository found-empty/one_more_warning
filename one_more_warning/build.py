"""The project's build, read from `compile_commands.json`: each file with the compiler and exact flags it has."""

from __future__ import annotations

import json
import shlex
from dataclasses import dataclass
from pathlib import Path

COMPILE_COMMANDS = "compile_commands.json"
HOW_TO_MAKE_ONE = (
    "make one with `cmake -DCMAKE_EXPORT_COMPILE_COMMANDS=ON`, with Meson (it always writes one in its build "
    "folder), or by running any other build under Bear"
)
LAUNCHERS = frozenset({"ccache", "sccache", "distcc", "icecc"})
C_SUFFIXES = frozenset({".c"})
CXX_SUFFIXES = frozenset({".cc", ".cp", ".cpp", ".cxx", ".c++", ".C", ".CPP", ".ixx", ".cppm"})
# What names the output or the dependency file, with how many arguments follow it.
OUTPUT_OPTIONS = {"-o": 1, "-MF": 1, "-MT": 1, "-MQ": 1, "-c": 0, "-MD": 0, "-MMD": 0, "-MP": 0, "-M": 0, "-MM": 0}


class BuildError(Exception):
    """The build cannot be read; the message says what to do."""


@dataclass(frozen=True, slots=True)
class Unit:
    """One file as the build compiles it."""

    file: Path
    directory: Path
    compiler: str
    # The arguments between the compiler and the end, without the file and what names an output.
    arguments: tuple[str, ...]
    # "c" or "c++", as `-x` takes it.
    language: str

    @property
    def warning_arguments(self) -> tuple[str, ...]:
        """The arguments that decide which warnings are on."""
        return tuple(each for each in self.arguments if each.startswith(("-W", "-w", "-pedantic", "-std=", "-O")))


@dataclass(frozen=True, slots=True)
class Build:
    """Every file the build compiles, and those it could not be read for, each with why."""

    path: Path
    units: tuple[Unit, ...]
    unread: tuple[tuple[str, str], ...]


def find(project: Path) -> Path:
    """The project's `compile_commands.json`: at its root, else in the one build folder that has it."""
    if (at_root := project / COMPILE_COMMANDS).is_file():
        return at_root
    found = sorted(project.glob(f"*/{COMPILE_COMMANDS}")) + sorted(project.glob(f"*/*/{COMPILE_COMMANDS}"))
    if not found:
        raise BuildError(f"no {COMPILE_COMMANDS} in {project}: {HOW_TO_MAKE_ONE}")
    if len(found) > 1:
        listed = ", ".join(str(each.relative_to(project)) for each in found)
        raise BuildError(f"several builds, name one with --build: {listed}")
    return found[0]


def read(path: Path) -> Build:
    """The build that the `compile_commands.json` at `path`, or in the folder `path`, describes."""
    # Resolved, because the commands run in other folders.
    path = (path / COMPILE_COMMANDS if path.is_dir() else path).resolve()
    try:
        return parse(path.read_bytes().decode(), path)
    except (OSError, ValueError, RecursionError) as error:
        raise BuildError(f"cannot read {path}: {error}") from error


def parse(text: str, path: Path) -> Build:
    """The build that `text`, the `compile_commands.json` at `path`, describes; ValueError when it is not JSON."""
    entries = json.loads(text)
    if not isinstance(entries, list):
        raise BuildError(f"cannot read {path}: it is not a list of commands")
    units: list[Unit] = []
    unread: list[tuple[str, str]] = []
    for entry in entries:
        read_entry = _unit(entry, path.parent)
        if isinstance(read_entry, Unit):
            units.append(read_entry)
        elif read_entry is not None:
            unread.append(read_entry)
    if not units and not unread:
        raise BuildError(f"{path} compiles no C or C++ file")
    return Build(path, tuple(dict.fromkeys(units)), tuple(unread))


def _unit(entry: object, folder: Path) -> Unit | tuple[str, str] | None:
    """The unit an entry describes, why it cannot be read, or None for a language that is not C or C++."""
    if not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
        return (str(entry)[:80], "the entry names no file")
    directory = folder / str(entry.get("directory", "."))
    file = Path(entry["file"])
    words = _words(entry)
    if not words:
        return (str(file), "the entry has no command")
    while len(words) > 1 and Path(words[0]).stem in LAUNCHERS:
        words = words[1:]
    arguments = _arguments(words[1:], directory, file)
    language = _language(arguments, file)
    if language is None:
        return None
    if any(each.startswith("@") for each in arguments):
        return (str(file), "its flags are in a response file")
    return Unit(directory / file, directory, words[0], arguments, language)


def _words(entry: dict[str, object]) -> list[str]:
    listed, command = entry.get("arguments"), entry.get("command")
    if isinstance(listed, list) and all(isinstance(word, str) for word in listed):
        return listed
    if not isinstance(command, str):
        return []
    try:
        return shlex.split(command)
    except ValueError:
        return []


def _arguments(words: list[str], directory: Path, file: Path) -> tuple[str, ...]:
    """`words` without the file compiled and without what names an output."""
    kept: list[str] = []
    following = iter(words)
    source = directory / file
    for word in following:
        if (skipped := OUTPUT_OPTIONS.get(word)) is not None:
            for _ in range(skipped):
                next(following, None)
        elif word != "--" and directory / word != source:
            kept.append(word)
    return tuple(kept)


def _language(arguments: tuple[str, ...], file: Path) -> str | None:
    """ "c" or "c++", as the last `-x` or else the file's suffix says; None for any other language."""
    named = None
    for number, argument in enumerate(arguments):
        if argument == "-x":
            named = next(iter(arguments[number + 1 :]), None)
        elif argument.startswith("-x"):
            named = argument[2:]
    if named is not None:
        return named if named in ("c", "c++") else None
    if file.suffix in C_SUFFIXES:
        return "c"
    return "c++" if file.suffix in CXX_SUFFIXES else None

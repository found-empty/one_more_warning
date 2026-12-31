"""Hold the line: whether every climbed warning is still on, and an error, in every file."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from one_more_warning.ladder import Files
from one_more_warning.state import Climbed, State


@dataclass(frozen=True, slots=True)
class Slip:
    """A climbed warning that one compiler's files no longer hold."""

    warning: str
    files: Files
    # "off", "not an error", or "not said to be on".
    problem: str
    where: tuple[Path, ...]


@dataclass(frozen=True, slots=True)
class Held:
    held: tuple[Climbed, ...]
    slips: tuple[Slip, ...]
    # Climbed on a compiler that this build does not use, or one that no longer has the warning.
    unchecked: tuple[Climbed, ...]


def hold(groups: Sequence[Files], state: State) -> Held:
    """What each of the climbed warnings is in the files of the compiler it was climbed on."""
    held, unchecked = [], []
    slips: list[Slip] = []
    for climbed in state.climbed:
        # A warning for C only is unknown to C++, so the files of a language that lacks it say nothing.
        asked = [
            files for files in groups if files.compiler.kind == climbed.compiler and climbed.warning in files.known
        ]
        slipped = [slip for files in asked for slip in _slips(climbed.warning, files)]
        slips += slipped
        if not asked:
            unchecked.append(climbed)
        elif not slipped:
            held.append(climbed)
    return Held(tuple(held), tuple(slips), tuple(unchecked))


def _slips(warning: str, files: Files) -> list[Slip]:
    unsaid = tuple(unit.file for unit, each in files.asked if warning in each.unsaid)
    off = tuple(unit.file for unit, each in files.asked if warning not in each.on | each.unsaid)
    lenient = tuple(unit.file for unit, each in files.asked if warning in each.on - each.errors)
    problems = (("off", off), ("not an error", lenient), ("not said to be on", unsaid))
    return [Slip(warning, files, what, where) for what, where in problems if where]

"""`.one-more-warning.toml`: the warnings the project has climbed, and those it declined, each with its reason."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

STATE_FILE = ".one-more-warning.toml"


class StateError(Exception):
    """The state file cannot be used; the message says why."""


@dataclass(frozen=True, slots=True)
class Climbed:
    """A warning the project has enabled for good, with the kind of compiler it was climbed on."""

    warning: str
    compiler: str


@dataclass(frozen=True, slots=True)
class State:
    climbed: tuple[Climbed, ...] = ()
    # Each warning declined, with the reason written for it.
    declined: tuple[tuple[str, str], ...] = ()

    def settled(self, compiler: str) -> frozenset[str]:
        """The warnings no longer proposed for `compiler`."""
        climbed = {each.warning for each in self.climbed if each.compiler == compiler}
        return frozenset(climbed | {warning for warning, _ in self.declined})


def read(project: Path) -> State:
    """The project's state; an empty one when it has no file."""
    path = project / STATE_FILE
    if not path.exists():
        return State()
    try:
        return parse(path.read_bytes().decode())
    except (OSError, ValueError, RecursionError) as error:
        raise StateError(f"cannot read {STATE_FILE}: {error}") from error


def parse(text: str) -> State:
    """The state that `text`, a state file's, holds; ValueError when it is not TOML."""
    table = tomllib.loads(text)
    if unknown := sorted(table.keys() - {"climbed", "declined"}):
        raise StateError(f"{STATE_FILE}: unknown key {unknown[0]!r}")
    climbed = tuple(Climbed(*row) for row in _rows(table, "climbed", "warning", "compiler"))
    for each in climbed:
        if each.compiler not in ("gcc", "clang"):
            raise StateError(f"{STATE_FILE}: {each.warning}'s compiler must be gcc or clang, not {each.compiler!r}")
    return State(climbed, tuple((row[0], row[1]) for row in _rows(table, "declined", "warning", "reason")))


def _rows(table: dict[str, object], name: str, *keys: str) -> list[list[str]]:
    """The values of `keys` in each `[[name]]` table, every one of them text."""
    rows = table.get(name, [])
    if not isinstance(rows, list):
        raise StateError(f"{STATE_FILE}: write each one as [[{name}]]")
    found = []
    for row in rows:
        values = [row.get(key) for key in keys] if isinstance(row, dict) else []
        texts = [value.strip() for value in values if isinstance(value, str) and value.strip()]
        if len(texts) != len(keys) or set(row) != set(keys):
            raise StateError(f"{STATE_FILE}: each [[{name}]] needs {' and '.join(keys)}, and nothing else")
        if not texts[0].startswith("-W"):
            raise StateError(f"{STATE_FILE}: write a warning as its flag, such as -Wshadow, not {texts[0]!r}")
        found.append(texts)
    return found

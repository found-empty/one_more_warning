"""Small projects to test on, built by the compilers installed: a missing one fails the tests, never skips them."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path


def installed(name: str) -> str:
    """The newest `name-N` on the PATH, else `name`: on macOS, a plain `g++` is Apple's Clang."""
    names = [*(f"{name}-{version}" for version in range(40, 10, -1)), name]
    found = next(filter(shutil.which, names), None)
    assert found is not None, f"the tests need {name}: install it"
    return found


GXX, GCC = installed("g++"), installed("gcc")
CLANGXX, CLANG = installed("clang++"), installed("clang")


class ProjectTestCase(unittest.TestCase):
    """A test with an empty folder for its project."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def write(self, files: Mapping[str, str]) -> None:
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def commands(self, *commands: Sequence[str], folder: str = "build") -> Path:
        """A compile_commands.json in `folder` that runs each of `commands`, its file last, from there."""
        entries = [
            {"directory": str(self.root / folder), "file": command[-1], "arguments": list(command)}
            for command in commands
        ]
        self.write({f"{folder}/compile_commands.json": json.dumps(entries)})
        return self.root / folder / "compile_commands.json"


def section(report: str, title: str) -> str:
    """What `report` lists under `title`, up to the next blank line."""
    match = re.search(rf"^{re.escape(title)}:\n(.*?)(?:\n\n|\Z)", report, re.M | re.S)
    assert match is not None, f"no {title!r} in:\n{report}"
    return match[1]

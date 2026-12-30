"""Small projects to test on."""

from __future__ import annotations

import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path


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

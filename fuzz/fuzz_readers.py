"""Fuzzes what reads text from outside: compile_commands.json.

Run: python fuzz/fuzz_readers.py fuzz/corpus -max_total_time=60"""

import contextlib
import sys
from pathlib import Path

import atheris

with atheris.instrument_imports():
    from one_more_warning import build

HERE = Path("/project")


def one_input(data: bytes) -> None:
    text = data.decode("utf-8", errors="replace")
    with contextlib.suppress(build.BuildError, ValueError, RecursionError):
        build.parse(text, HERE / build.COMPILE_COMMANDS)


if __name__ == "__main__":
    atheris.Setup(sys.argv, one_input)
    atheris.Fuzz()

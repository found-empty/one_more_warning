"""Fuzzes what reads text from outside: compile_commands.json, the state file and a compiler's output.

Run: python fuzz/fuzz_readers.py fuzz/corpus -max_total_time=60"""

import contextlib
import sys
from pathlib import Path

import atheris

with atheris.instrument_imports():
    from one_more_warning import build, state, trial

HERE = Path("/project")
UNIT = build.Unit(HERE / "a.cpp", HERE, "g++", (), "c++")


def one_input(data: bytes) -> None:
    """The first byte says which reader takes the rest."""
    text = data[1:].decode("utf-8", errors="replace")
    reader = data[0] % 3 if data else 0
    if reader == 0:
        with contextlib.suppress(build.BuildError, ValueError, RecursionError):
            build.parse(text, HERE / build.COMPILE_COMMANDS)
    elif reader == 1:
        with contextlib.suppress(state.StateError, ValueError, RecursionError):
            state.parse(text)
    else:
        # No path a compiler names has a null byte in it.
        for hit in trial.parse(text.replace("\0", ""), UNIT)[0]:
            assert hit.warning.startswith("-W"), hit


if __name__ == "__main__":
    atheris.Setup(sys.argv, one_input)
    atheris.Fuzz()

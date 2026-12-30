"""The `one-more-warning` command."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from one_more_warning import __version__, report
from one_more_warning.build import Build, BuildError, find, read
from one_more_warning.compilers import CompilerError
from one_more_warning.ladder import Ladder, climb, grouped
from one_more_warning.trial import Own

# The exit statuses: there is an answer, or none.
GOOD, NO_ANSWER = 0, 2


def main(arguments: Sequence[str] | None = None) -> int:
    options = _parser().parse_args(arguments)
    try:
        return int(options.run(options))
    except (BuildError, CompilerError) as error:
        print(f"one-more-warning: {error}", file=sys.stderr)
        return NO_ANSWER


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="one-more-warning", description="Propose the next compiler warning to enable."
    )
    parser.add_argument("--version", action="version", version=f"one-more-warning {__version__}")
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    for name, run, summary in (("report", _report, "what is on, what is off, and what each warning would cost"),):
        command = commands.add_parser(name, help=summary, description=summary)
        command.set_defaults(run=run)
        command.add_argument("project", nargs="?", type=Path, default=Path(), help="the project's root folder")
        command.add_argument(
            "--build", type=Path, metavar="PATH", help="the compile_commands.json to read, or the folder with it"
        )
        command.add_argument(
            "--exclude",
            action="append",
            default=[],
            metavar="DIR",
            help="code that is not the project's",
        )
        command.add_argument("--jobs", "-j", type=_jobs, default=os.cpu_count() or 1, help="files to check at once")
    return parser


def _jobs(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("must be a whole number above 0")
    return int(text)


def _build(options: argparse.Namespace) -> Build:
    return read(options.build or find(options.project))


def _ladders(options: argparse.Namespace, build: Build) -> list[Ladder]:
    project = options.project.resolve()
    left_out = [(project / folder).resolve() for folder in options.exclude]
    # What the build writes into a folder of its own is not the project's code.
    if (folder := build.path.resolve().parent) != project:
        left_out.append(folder)
    own = Own(project, tuple(left_out))
    return [climb(files, own, options.jobs) for files in grouped(build)]


def _report(options: argparse.Namespace) -> int:
    build = _build(options)
    print(report.ladders(_ladders(options, build), build), end="")
    return GOOD

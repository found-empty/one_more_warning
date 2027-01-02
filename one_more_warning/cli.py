"""The `one-more-warning` command."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from one_more_warning import __version__, ci, report, state
from one_more_warning.build import Build, BuildError, find, read
from one_more_warning.compilers import CompilerError
from one_more_warning.held import hold
from one_more_warning.ladder import Ladder, cheapest, climb, grouped
from one_more_warning.state import StateError
from one_more_warning.trial import Own

# The exit statuses: the answer is good, it is bad, or there is none.
GOOD, BAD, NO_ANSWER = 0, 1, 2


def main(arguments: Sequence[str] | None = None) -> int:
    options = _parser().parse_args(arguments)
    try:
        return int(options.run(options))
    except (BuildError, ci.CiError, CompilerError, StateError) as error:
        print(f"one-more-warning: {error}", file=sys.stderr)
        return NO_ANSWER


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="one-more-warning", description="Propose the next compiler warning to enable."
    )
    parser.add_argument("--version", action="version", version=f"one-more-warning {__version__}")
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    for name, run, summary in (
        ("report", _report, "what is on, what is off, and what each warning would cost"),
        ("next", _next, "the one warning to enable next, with every place to fix"),
        ("check", _check, "fail unless every climbed warning is on, and an error, in every file"),
    ):
        command = commands.add_parser(name, help=summary, description=summary)
        command.set_defaults(run=run)
        command.add_argument("project", nargs="?", type=Path, default=Path(), help="the project's root folder")
        command.add_argument(
            "--build", type=Path, metavar="PATH", help="the compile_commands.json to read, or the folder with it"
        )
        if run is _check:
            _of_ci(command.add_mutually_exclusive_group())
        else:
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
    decided = state.read(project)
    return [climb(files, decided, own, options.jobs) for files in grouped(build)]


def _report(options: argparse.Namespace) -> int:
    build = _build(options)
    print(report.ladders(_ladders(options, build), build), end="")
    return GOOD


def _next(options: argparse.Namespace) -> int:
    build = _build(options)
    ladders = _ladders(options, build)
    if left_out := report.incomplete(ladders, build):
        name, why = left_out[0]
        raise BuildError(
            f"{report.count(len(left_out), 'file')} could not be checked in full, so no count is right: {name}: {why}"
        )
    found = cheapest(ladders)
    if found is None:
        print("Nothing left to climb.")
    else:
        print(report.step(*found, options.project.resolve()), end="")
    return GOOD


def _of_ci(options: argparse._MutuallyExclusiveGroup) -> None:
    """`check`'s options for CI's builds: by default what is found of them is said, and does not count."""
    options.add_argument("--ci", action="store_true", help="fail on what is found of CI's builds too")
    options.add_argument("--local", action="store_true", help="check the local build only, not CI's builds")


def _check(options: argparse.Namespace) -> int:
    decided = state.read(options.project)
    if not decided.climbed:
        raise StateError(f"{state.STATE_FILE} has no climbed warning to check")
    build = _build(options)
    if build.unread:
        name, why = build.unread[0]
        raise BuildError(f"{report.count(len(build.unread), 'file')} cannot be checked: {name}: {why}")
    held = hold(grouped(build), decided)
    print(report.line_held(held, options.project.resolve()), end="")
    in_ci, unread = (ci.NOTHING, "") if options.local else _in_ci(options, decided)
    print(report.line_held_in_ci(in_ci, options.ci, unread), end="")
    counted = in_ci if options.ci else ci.NOTHING
    if held.slips or counted.slips:
        return BAD
    return GOOD if held.held and not counted.unknown else NO_ANSWER


def _in_ci(options: argparse.Namespace, decided: state.State) -> tuple[ci.CiHeld, str]:
    """What is found of CI's builds, or why they could not be read: no answer where CI counts, and said where not."""
    try:
        return ci.hold(decided, ci.read(options.project)), ""
    except ci.CiError as error:
        if options.ci:
            raise
        return ci.NOTHING, str(error)

"""The reports, as text."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from one_more_warning.build import Build
from one_more_warning.ladder import Ladder

WIDTH = 100
MOST_FAILURES = 5


def count(number: int, one: str) -> str:
    return f"{number:,} {one}" if number == 1 else f"{number:,} {one}s"


def ladders(found: Sequence[Ladder], build: Build) -> str:
    """`one-more-warning report`."""
    return "\n\n".join([*map(_ladder, found), *_not_counted(found, build)]) + "\n"


def _ladder(ladder: Ladder) -> str:
    files = ladder.files
    lines = [f"{files.name}: {count(len(files.units), 'file')}, {count(len(files.on), 'warning')} on in all of them"]
    if ladder.free:
        lines += ["", "Free rungs (0 hits, enable today):", *_names(rung.warning for rung in ladder.free)]
    if ladder.costly:
        title = "warning"
        width = max(map(len, (title, *(rung.warning for rung in ladder.costly))))
        lines += ["", "Next rungs:", f"  {title:<{width}}  {'hits':>7}  {'files':>5}"]
        lines += [f"  {rung.warning:<{width}}  {len(rung.hits):>7,}  {rung.files:>5,}" for rung in ladder.costly]
    if not ladder.rungs:
        lines += ["", "Nothing left to climb."]
    for title, names in (
        *((f"Off, and given only in a build with {option}", names) for option, names in ladder.uncounted.items()),
        ("Off, and each takes a value that you choose", sorted(ladder.files.valued)),
        ("The compiler does not say whether these are on", ladder.unsaid),
        ("Off, and never proposed because they state facts, not problems", ladder.facts),
    ):
        if names:
            lines += ["", f"{title}:", *_names(names)]
    if ladder.rungs and files.unoptimised:
        built = f"This build compiles {count(files.unoptimised, 'file')} without -O2"
        lines += ["", f"{built}: some warnings find more with it, so one that is free here may not be there."]
    if ladder.loose:
        lines += ["", f"Not counted: {count(len(ladder.loose), 'hit')} that only several of these together give."]
    if ladder.trial.elsewhere:
        lines += ["", f"Not counted: {count(ladder.trial.elsewhere, 'hit')} outside the project's own code."]
    return "\n".join(lines)


def _names(names: Iterable[str]) -> list[str]:
    lines: list[str] = []
    for name in names:
        if not lines or len(f"{lines[-1]}  {name}") > WIDTH:
            lines.append("")
        lines[-1] += f"  {name}"
    return lines


def _not_counted(found: Sequence[Ladder], build: Build) -> list[str]:
    """The files the counts leave out, each with why; nothing when they leave out none."""
    left_out = [f"  {name}: {why}" for name, why in incomplete(found, build)]
    if not left_out:
        return []
    more = [f"  and {len(left_out) - MOST_FAILURES} more"] if len(left_out) > MOST_FAILURES else []
    title = f"The counts are too low: {count(len(left_out), 'file')} could not be checked in full:"
    return ["\n".join([title, *left_out[:MOST_FAILURES], *more])]


def incomplete(found: Sequence[Ladder], build: Build) -> list[tuple[str, str]]:
    """Each file that was not read or did not compile, with why."""
    return [*build.unread, *((str(file), error) for ladder in found for file, error in ladder.trial.failed)]

"""The reports, as text."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

from one_more_warning.build import Build
from one_more_warning.ci import CiHeld
from one_more_warning.held import Held
from one_more_warning.ladder import Ladder, Rung
from one_more_warning.trial import Hit

WIDTH = 100
MOST_FAILURES = 5


def count(number: int, one: str) -> str:
    return f"{number:,} {one}" if number == 1 else f"{number:,} {one}{'es' if one.endswith('x') else 's'}"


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


def step(ladder: Ladder, rung: Rung, project: Path) -> str:
    """`one-more-warning next`: the rung, how to climb it, and every place to fix."""
    cost = f"{count(len(rung.hits), 'fix')} in {count(rung.files, 'file')}" if rung.hits else "nothing to fix"
    lines = [f"Next: {rung.warning} ({cost})", f"On: {ladder.files.name}"]
    if rung.brings:
        lines.append(f"It also turns on: {'  '.join(rung.brings)}")
    if rung.hits:
        lines += ["", *(_place(hit, project) for hit in rung.hits)]
    lines += [
        "",
        f"Enable it with -Werror={rung.warning.removeprefix('-W')}, then record it in .one-more-warning.toml:",
        "",
        "  [[climbed]]",
        f'  warning = "{rung.warning}"',
        f'  compiler = "{ladder.files.compiler.kind}"',
    ]
    return "\n".join(lines) + "\n"


def _shown(file: Path, project: Path) -> Path:
    """`file` as the reports name it: from the project's root when it is in it."""
    resolved = file.resolve()
    return resolved.relative_to(project) if resolved.is_relative_to(project) else resolved


def _place(hit: Hit, project: Path) -> str:
    file = _shown(hit.file, project)
    where = f"{file}:{hit.line}:{hit.column}" if hit.line else str(file)
    return f"  {where}: {hit.text} [{hit.warning}]"


def line_held(held: Held, project: Path) -> str:
    """`one-more-warning check`."""
    lines = [f"held: {each.warning} ({each.compiler})" for each in held.held]
    for slip in held.slips:
        lines.append(
            f"SLIPPED: {slip.warning} is {slip.problem} in {count(len(slip.where), 'file')}, {slip.files.name}"
        )
        lines += [f"  {_shown(file, project)}" for file in slip.where[:MOST_FAILURES]]
        if len(slip.where) > MOST_FAILURES:
            lines.append(f"  and {len(slip.where) - MOST_FAILURES} more")
    lines += [
        f"not checked: {each.warning}, which this build's {each.compiler} files do not have" for each in held.unchecked
    ]
    return "\n".join(lines) + "\n"


def line_held_in_ci(held: CiHeld, counted: bool, unread: str) -> str:
    """What `one-more-warning check` says of CI's builds: `unread` is why they could not be read, and `counted`
    whether what is found counts towards the result."""
    lines = [f"held in CI: {each.warning} ({each.compiler})" for each in held.held]
    lines += [
        f"SLIPPED in CI: {slip.climbed.warning} is {slip.problem} in CI's {slip.compiler} builds of {slip.language}"
        for slip in held.slips
    ]
    lines += [f"not known in CI: {each.warning} ({each.compiler}): {why}" for each, why in held.unknown]
    lines += [f"not known in CI: {unread}"] * bool(unread)
    if not counted and len(lines) > len(held.held):
        lines.append("CI's builds are not counted: --ci fails on them too")
    return "".join(f"{line}\n" for line in lines)

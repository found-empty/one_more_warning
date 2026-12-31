"""A project's ladders: for each compiler and language, the warnings that are on, and what each of the rest costs."""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from one_more_warning.build import Build, Unit
from one_more_warning.causes import Causes
from one_more_warning.compilers import LANGUAGE_NAMES, Compiler, Warnings, optimised
from one_more_warning.state import State
from one_more_warning.trial import Hit, Own, Trial, Trials


@dataclass(frozen=True, slots=True)
class Files:
    """The files one compiler builds in one language, with what each one's flags make of the warnings."""

    compiler: Compiler
    language: str
    asked: tuple[tuple[Unit, Warnings], ...]

    @property
    def units(self) -> tuple[Unit, ...]:
        return tuple(unit for unit, _ in self.asked)

    @property
    def name(self) -> str:
        return f"{self.compiler.version}, {LANGUAGE_NAMES[self.language]}"

    @property
    def unoptimised(self) -> int:
        """How many files GCC compiles without `-O2`, where some warnings find less; Clang's do not depend on it."""
        return sum(not optimised(unit.arguments) for unit in self.units) if self.compiler.kind == "gcc" else 0

    @property
    def on(self) -> frozenset[str]:
        """The warnings on in every file."""
        return frozenset.intersection(*(each.on for _, each in self.asked))

    @property
    def off(self) -> frozenset[str]:
        """The warnings off in any file."""
        return frozenset.union(*(each.off for _, each in self.asked))

    @property
    def unsaid(self) -> frozenset[str]:
        return frozenset.union(*(each.unsaid for _, each in self.asked)) - self.off

    @property
    def known(self) -> frozenset[str]:
        """Every warning the compiler has for this language."""
        return frozenset.union(*(each.on | each.off | each.unsaid | each.valued for _, each in self.asked))

    @property
    def valued(self) -> frozenset[str]:
        return frozenset.union(*(each.valued for _, each in self.asked)) - self.off


@dataclass(frozen=True, slots=True)
class Rung:
    """A warning to climb, with every place to fix first."""

    warning: str
    hits: tuple[Hit, ...]
    # The other warnings that enabling this one turns on; their hits are among `hits`.
    brings: tuple[str, ...] = ()

    @property
    def files(self) -> int:
        return len({hit.file for hit in self.hits})


@dataclass(frozen=True, slots=True)
class Ladder:
    """What one compiler could still warn about in one language."""

    files: Files
    trial: Trial
    # The cheapest first.
    rungs: tuple[Rung, ...]
    # Off, but given only in a build with the option they are listed under.
    uncounted: dict[str, tuple[str, ...]]
    # Never proposed: they state facts, not problems.
    facts: tuple[str, ...]
    # The compiler does not say whether they are on, and the trial does not show them to be off.
    unsaid: tuple[str, ...]
    # Hits that come only from several of the warnings together.
    loose: tuple[Hit, ...] = ()

    @property
    def free(self) -> tuple[Rung, ...]:
        return tuple(rung for rung in self.rungs if not rung.hits)

    @property
    def costly(self) -> tuple[Rung, ...]:
        return tuple(rung for rung in self.rungs if rung.hits)


def grouped(build: Build) -> tuple[Files, ...]:
    """The files of `build`, by compiler and language."""
    compilers: dict[tuple[str, Path], Compiler] = {}
    groups: dict[tuple[str, str], list[Unit]] = {}
    commands: dict[str, Compiler] = {}
    for unit in build.units:
        key = (unit.compiler, unit.directory)
        if key not in compilers:
            compilers[key] = Compiler.identify(*key)
        compiler = commands.setdefault(compilers[key].command, compilers[key])
        groups.setdefault((compiler.command, unit.language), []).append(unit)
    return tuple(
        Files(commands[command], language, tuple((unit, commands[command].warnings(unit)) for unit in units))
        for (command, language), units in groups.items()
    )


def climb(files: Files, state: State, own: Own, jobs: int) -> Ladder:
    """The ladder of `files`, from one trial build with everything still off turned on."""
    policy = files.compiler.policy
    settled = state.settled(files.compiler.kind)
    open_ = {name for name in (files.off | files.unsaid) - settled if not policy.is_foreign(name)}
    facts = {name for name in open_ if policy.fact(name) is not None}
    lacking = {name: option for name in sorted(open_ - facts) if (option := policy.lacks(name, files.units))}
    names = sorted(open_ - facts - lacking.keys())
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        brought = dict(pool.map(lambda name: (name, files.compiler.brings(files.units, name)), names))
    found, causes, rungs = _rungs(files, brought, Trials(files.compiler, own, jobs))
    unsaid = {rung.warning for rung in rungs if not rung.hits} & files.unsaid
    return Ladder(
        files,
        found,
        tuple(sorted((rung for rung in rungs if rung.warning not in unsaid), key=_cost)),
        {option: tuple(name for name in lacking if lacking[name] == option) for option in sorted({*lacking.values()})},
        tuple(sorted(facts)),
        tuple(sorted(unsaid)),
        tuple(sorted(causes.loose)),
    )


def _rungs(files: Files, brought: dict[str, frozenset[str]], trials: Trials) -> tuple[Trial, Causes, list[Rung]]:
    """A rung for each warning in `brought`, which has what it turns on; "no hit" is checked."""
    found = trials.build(files.units, sorted(frozenset[str]().union(*brought.values())))
    causes = Causes(trials)
    causes.explain(found, files.off, list(brought))
    while True:
        rungs = [_rung(name, brings & files.off, found, causes) for name, brings in brought.items()]
        if causes.verify(found, [rung.warning for rung in rungs if not rung.hits]):
            return found, causes, rungs


def _rung(warning: str, brings: frozenset[str], found: Trial, causes: Causes) -> Rung:
    named = {hit for hits in found.hits.values() for hit in hits if hit.warning in brings}
    return Rung(
        warning, tuple(sorted(named | causes.found.get(warning, frozenset()))), tuple(sorted(brings - {warning}))
    )


def cheapest(ladders: Sequence[Ladder]) -> tuple[Ladder, Rung] | None:
    """The one rung to climb next, or None at the top of every ladder."""
    steps = [(ladder, ladder.rungs[0]) for ladder in ladders if ladder.rungs]
    return min(steps, key=lambda step: _cost(step[1]), default=None)


def _cost(rung: Rung) -> tuple[int, int, str]:
    return (len(rung.hits), rung.files, rung.warning)

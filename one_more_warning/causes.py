"""Which flag turned each hit on, for the hits whose own name does not say.

GCC calls what `-Wformat-signedness` finds `-Wformat=`, and does not list `-Wunused-parameter` among what `-Wextra`
turns on. So such a hit is looked for with fewer and fewer of the flags on, and a flag is called free only after a build
with it on adds nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field

from one_more_warning.build import Unit
from one_more_warning.trial import Hit, Trial, Trials

Hits = Mapping[Unit, frozenset[Hit]]


@dataclass(slots=True)
class Causes:
    """The hits found to come from each flag, and those that no flag gives alone."""

    trials: Trials
    found: dict[str, frozenset[Hit]] = field(default_factory=dict)
    loose: frozenset[Hit] = frozenset()
    # What each file reports with the project's own flags.
    _plain: dict[Unit, frozenset[Hit]] = field(default_factory=dict)

    def explain(self, trial: Trial, named: Collection[str], flags: Sequence[str]) -> None:
        """Find which of `flags` gave the hits of `trial` whose warning is not in `named`."""
        self._blame(
            self._added(
                {unit: _those(hits, lambda hit: hit.warning not in named) for unit, hits in trial.hits.items()}
            ),
            flags,
        )

    def verify(self, trial: Trial, free: Sequence[str]) -> bool:
        """Whether a build with the flags `free` on adds no hit; else the flags that do are in `found`."""
        # A file without a hit when everything was on has none with less.
        units = [unit for unit, hits in trial.hits.items() if hits]
        before = len(self.found)
        self._blame(self._added(self.trials.build(units, free).hits), free)
        return len(self.found) == before

    def _added(self, hits: Hits) -> Hits:
        """`hits` without those that the project's own flags give, and without the files left with none."""
        self._plain |= self.trials.build([unit for unit in hits if hits[unit] and unit not in self._plain], ()).hits
        added = {unit: some - self._plain[unit] for unit, some in hits.items() if some}
        return {unit: some for unit, some in added.items() if some}

    def _blame(self, hits: Hits, flags: Sequence[str]) -> None:
        for unit, wanted in hits.items():
            left = wanted.difference(*self.found.values())
            for flag in self._guilty(unit, left, flags) if left else ():
                gives = self._added(self.trials.build(list(hits), (flag,)).hits)
                self.found[flag] = frozenset().union(*gives.values())
            self.loose |= left.difference(*self.found.values())

    def _guilty(self, unit: Unit, wanted: frozenset[Hit], flags: Sequence[str]) -> list[str]:
        """Which of `flags` give any of the hits `wanted` in `unit`, by halves."""
        size = len(flags)
        groups = [flags]
        while True:
            checked = self.trials.each([(unit, group) for group in groups])
            bad = [each.warnings for each in checked if not wanted.isdisjoint(each.hits)]
            if size <= 1:
                return [flag for group in bad for flag in group]
            size = (size + 1) // 2
            groups = [group[start : start + size] for group in bad for start in (0, size) if group[start:]]


def _those(hits: frozenset[Hit], wanted: Callable[[Hit], bool]) -> frozenset[Hit]:
    return frozenset(filter(wanted, hits))

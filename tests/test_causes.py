"""Finding the flag behind each hit, on a compiler made up of what each flag gives."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from unittest import TestCase

from one_more_warning.build import Unit
from one_more_warning.causes import Causes
from one_more_warning.compilers import Compiler, Policy
from one_more_warning.trial import Checked, Hit, Own, Trial, Trials

A, B = (Unit(Path(f"/p/{name}.c"), Path("/p"), "cc", (), "c") for name in "ab")


def hit(line: int, name: str = "-Wodd") -> Hit:
    return Hit(Path("/p/a.c"), line, 0, name, "")


class MadeUp(Trials):
    """Gives in each file the hits of every set of flags that is on, and keeps what it was asked."""

    def __init__(self, gives: Mapping[Unit, Sequence[tuple[set[str], Hit]]]) -> None:
        super().__init__(Compiler("cc", "gcc", "cc 1", Policy({}, {}, ())), Own(Path("/p")), 1)
        object.__setattr__(self, "gives", gives)
        object.__setattr__(self, "asked", [])

    gives: Mapping[Unit, Sequence[tuple[set[str], Hit]]]
    asked: list[tuple[Unit, tuple[str, ...]]]

    def each(self, work: Sequence[tuple[Unit, Sequence[str]]]) -> list[Checked]:
        self.asked.extend((unit, tuple(flags)) for unit, flags in work)
        assert len(self.asked) < 100, "the search does not end"
        return [
            Checked(unit, flags, [hit for needed, hit in self.gives[unit] if needed <= set(flags)], None)
            for unit, flags in work
        ]


FLAGS = ["-Wa", "-Wb", "-Wc", "-Wd", "-We"]


class CausesTest(TestCase):
    def full(self, gives: Mapping[Unit, Sequence[tuple[set[str], Hit]]]) -> tuple[MadeUp, Causes, Trial]:
        trials = MadeUp(gives)
        trial = trials.build(list(gives), FLAGS)
        trials.asked.clear()
        return trials, Causes(trials), trial

    def test_a_hit_named_after_a_flag_needs_no_search(self) -> None:
        trials, causes, trial = self.full({A: [({"-Wa"}, hit(1, "-Wa"))]})
        causes.explain(trial, {"-Wa"}, FLAGS)
        self.assertEqual((causes.found, causes.loose, trials.asked), ({}, frozenset(), []))

    def test_every_flag_that_gives_a_hit_is_found_with_all_it_gives(self) -> None:
        trials, causes, trial = self.full({A: [({"-Wb"}, hit(1)), ({"-We"}, hit(1))], B: [({"-Wb"}, hit(2))]})
        causes.explain(trial, {"-Wa"}, FLAGS)
        self.assertEqual(causes.found, {"-Wb": {hit(1), hit(2)}, "-We": {hit(1)}})
        self.assertEqual(causes.loose, set())
        # What the first file explained needs no search in the second.
        self.assertNotIn((B, tuple(FLAGS)), trials.asked)

    def test_flags_found_after_fewer_and_after_more_halvings_are_all_kept(self) -> None:
        _, causes, trial = self.full({A: [({"-Wa"}, hit(1)), ({"-We"}, hit(1))]})
        causes.explain(trial, (), FLAGS)
        self.assertEqual(causes.found, {"-Wa": {hit(1)}, "-We": {hit(1)}})

    def test_each_file_is_searched_for_what_the_others_do_not_explain(self) -> None:
        _, causes, trial = self.full({A: [({"-Wb"}, hit(1))], B: [({"-Wb"}, hit(2)), ({"-Wd"}, hit(3))]})
        causes.explain(trial, (), FLAGS)
        self.assertEqual(causes.found, {"-Wb": {hit(1), hit(2)}, "-Wd": {hit(3)}})

    def test_what_the_project_reports_already_comes_from_no_flag(self) -> None:
        trials, causes, trial = self.full({A: [(set(), hit(1)), ({"-Wc"}, hit(2))], B: [(set(), hit(3))]})
        causes.explain(trial, (), FLAGS)
        self.assertEqual((causes.found, causes.loose), ({"-Wc": {hit(2)}}, set()))
        self.assertEqual(trials.asked.count((A, ())), 1)

    def test_a_hit_that_no_flag_gives_alone_is_loose(self) -> None:
        _, causes, trial = self.full({A: [({"-Wa", "-We"}, hit(1)), ({"-Wa"}, hit(2))], B: [({"-Wa", "-We"}, hit(4))]})
        causes.explain(trial, (), FLAGS)
        self.assertEqual((causes.found, causes.loose), ({"-Wa": {hit(2)}}, {hit(1), hit(4)}))

    def test_flags_are_free_when_a_build_with_them_adds_nothing(self) -> None:
        trials, causes, trial = self.full({A: [({"-Wa"}, hit(1)), (set(), hit(2))], B: []})
        self.assertTrue(causes.verify(trial, ["-Wb", "-Wc"]))
        # A file without a hit is not compiled again.
        self.assertEqual(trials.asked, [(A, ("-Wb", "-Wc")), (A, ())])

    def test_a_flag_that_adds_a_hit_is_not_free_whatever_its_name(self) -> None:
        _, causes, trial = self.full({A: [({"-Wa"}, hit(1, "-Wa")), ({"-Wc"}, hit(1, "-Wa"))]})
        self.assertFalse(causes.verify(trial, ["-Wb", "-Wc"]))
        self.assertEqual(causes.found, {"-Wc": {hit(1, "-Wa")}})
        self.assertTrue(causes.verify(trial, ["-Wb"]))

"""`one-more-warning report`, on projects that the compilers installed build."""

from __future__ import annotations

import contextlib
import io
import os
import runpy
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import astuple, replace
from pathlib import Path
from unittest import mock

from one_more_warning import __version__, ladder, report
from one_more_warning import trial as trials
from one_more_warning.build import Build, Unit
from one_more_warning.causes import Causes
from one_more_warning.cli import main
from one_more_warning.compilers import Compiler, Policy, Warnings, run
from one_more_warning.ladder import Files, Ladder, Rung, cheapest
from one_more_warning.trial import Hit, Own, Trial, Trials, parse
from tests.support import CLANGXX, GCC, GXX, ProjectTestCase, section

SHADOW = "int f(int x) { { int x = 1; (void)x; } return x; }\n"
# A hit of each kind that a warning's own name does not find: another name, a level, and one only a full compile gives.
MANY = """#include <stdio.h>
#include <stdlib.h>
void show(unsigned u);
void show(unsigned u) { printf("%d\\n", u); }
int pick(int x, int unused);
int pick(int x, int unused) {
    switch (x) {
    case 1: x = 2;
    case 2: x += 3; break;
    }
    { int x = 1; (void)x; }
    return x;
}
void *none(void);
void *none(void) { return malloc(0); }
static const int spare = 3;
"""
CAST = "inline int cast(double d) { return (int)d; }\n"


class CommandTestCase(ProjectTestCase):
    def run_it(self, *arguments: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = main([arguments[0], str(self.root), *arguments[1:]])
        return status, out.getvalue(), err.getvalue()

    def report(self, *arguments: str) -> str:
        status, out, err = self.run_it("report", *arguments)
        self.assertEqual((status, err), (0, ""))
        return out


class ReportTest(CommandTestCase):
    def test_each_warning_that_is_off_is_listed_with_what_it_costs(self) -> None:
        self.write({"src/a.cpp": SHADOW + CAST, "src/b.cpp": CAST})
        for compiler in (GXX, CLANGXX):
            with self.subTest(compiler=compiler):
                self.commands([compiler, "-Wall", "../src/a.cpp"], [compiler, "-Wall", "../src/b.cpp"])
                found = self.report()
                rungs = [line.split() for line in section(found, "Next rungs").splitlines()]
                self.assertEqual(rungs[0], ["warning", "hits", "files"])
                self.assertIn(["-Wshadow", "1", "1"], rungs)
                self.assertIn(["-Wold-style-cast", "2", "2"], rungs)
                self.assertEqual(sorted(rungs[1:], key=lambda rung: int(rung[1])), rungs[1:])
                free = section(found, "Free rungs (0 hits, enable today)").split()
                self.assertIn("-Wfloat-equal", free)
                self.assertNotIn("-Wshadow", free)
                self.assertNotIn("-Wunused-variable", found)
                self.assertRegex(found, r"C\+\+: 2 files, \d+ warnings on in all of them")

    def test_a_group_costs_what_its_members_do(self) -> None:
        self.write({"a.cpp": "unsigned f(long x) { return x; }\n"})
        self.commands([CLANGXX, "../a.cpp"])
        rungs = section(self.report(), "Next rungs")
        self.assertRegex(rungs, r"(?m)^  -Wshorten-64-to-32 +1 +1$")
        self.assertRegex(rungs, r"(?m)^  -Wconversion +1 +1$")

    def test_a_hit_in_a_header_counts_once_however_many_files_include_it(self) -> None:
        self.write({"h.hpp": "#pragma once\n" + CAST, "a.cpp": '#include "h.hpp"\n', "b.cpp": '#include "h.hpp"\n'})
        self.commands([GXX, "../a.cpp"], [GXX, "../b.cpp"])
        self.assertRegex(section(self.report(), "Next rungs"), r"-Wold-style-cast +1 +1")

    def test_code_that_is_not_the_project_s_is_not_counted(self) -> None:
        self.write({"third_party/h.hpp": CAST, "build/made.hpp": SHADOW})
        self.write({"a.cpp": '#include "third_party/h.hpp"\n#include "made.hpp"\nint g() { return cast(1.5); }\n'})
        self.commands([GXX, "-I.", "../a.cpp"])
        self.assertRegex(section(self.report(), "Next rungs"), r"-Wold-style-cast +1 +1")
        found = self.report("--exclude", "third_party")
        self.assertNotIn("-Wold-style-cast", section(found, "Next rungs"))
        self.assertIn("-Wold-style-cast", section(found, "Free rungs (0 hits, enable today)"))
        self.assertRegex(found, r"\nNot counted: \d+ hits outside the project's own code\.\n")

    def test_a_build_made_in_the_project_s_own_folder_leaves_none_of_it_out(self) -> None:
        self.write({"a.cpp": SHADOW})
        self.commands([GXX, "a.cpp"], folder=".")
        self.assertRegex(section(self.report(), "Next rungs"), r"-Wshadow +1 +1")

    def test_a_warning_one_file_lacks_is_off(self) -> None:
        self.write({"a.cpp": SHADOW, "b.cpp": SHADOW})
        self.commands([GXX, "-Wshadow", "../a.cpp"], [GXX, "../b.cpp"])
        self.assertRegex(section(self.report(), "Next rungs"), r"-Wshadow +2 +2")

    def test_the_project_s_own_werror_and_w_do_not_stop_the_count(self) -> None:
        self.write({"a.cpp": SHADOW + CAST})
        self.commands([GXX, "-w", "-Werror", "-Werror=old-style-cast", "../a.cpp"])
        rungs = section(self.report(), "Next rungs")
        self.assertRegex(rungs, r"-Wshadow +1 +1")
        self.assertRegex(rungs, r"-Wold-style-cast +1 +1")

    def test_what_gcc_does_not_say_is_told_by_the_trial(self) -> None:
        # GCC says of neither whether it is on: the first is off, and the second is on for every C++ file.
        self.write({"a.cpp": "struct A { void f() {}; };\nenum X { x }; enum Y { y }; bool b = x == y;\n"})
        self.commands([GXX, "../a.cpp"])
        found = self.report()
        self.assertRegex(section(found, "Next rungs"), r"-Wextra-semi +1 +1")
        self.assertNotIn("-Wenum-compare", section(found, "Next rungs"))
        self.assertIn("-Wenum-compare", section(found, "The compiler does not say whether these are on"))

    def test_what_is_never_proposed_or_cannot_be_counted_is_listed_apart(self) -> None:
        self.write({"a.cpp": "struct A { char c; int i; };\nA a;\n"})
        self.commands([GXX, "../a.cpp"])
        found = self.report()
        facts = section(found, "Off, and never proposed because they state facts, not problems")
        self.assertIn("-Wpadded", facts.split())
        self.assertIn("-Wnull-dereference", section(found, "Off, and given only in a build with -O2").split())
        self.assertEqual(found.count("-Wpadded"), 1)
        # A fact, and GCC does not say whether it is on.
        self.assertEqual(found.split().count("-Wlong-long"), 1)
        self.assertEqual(found.count("-Wnull-dereference"), 1)

    def test_warnings_for_other_languages_are_left_out(self) -> None:
        self.write({"a.cpp": ""})
        self.commands([CLANGXX, "../a.cpp"])
        self.assertNotIn("-Wobjc", self.report())

    def test_each_language_and_compiler_has_a_ladder_of_its_own(self) -> None:
        self.write({"a.cpp": "", "b.c": ""})
        self.commands([GXX, "../a.cpp"], [GCC, "../b.c"], [CLANGXX, "../a.cpp"])
        heads = [line for line in self.report().splitlines() if "on in all of them" in line]
        self.assertEqual([head.split(": ")[0].rpartition(", ")[2] for head in heads], ["C++", "C", "C++"])
        self.assertEqual(["clang" in head for head in heads], [False, False, True])

    def test_files_that_do_not_compile_are_named(self) -> None:
        self.write({f"{number}.cpp": f'#include "none{number}.h"\n' for number in range(6)})
        path = self.commands(*([GXX, f"../{number}.cpp"] for number in range(6)))
        path.write_text(path.read_text().replace("]}]", ']}, {"file": "x.cpp", "command": "g++ @x x.cpp"}]'))
        found = self.report()
        self.assertIn("\nThe counts are too low: 7 files could not be checked in full:\n", found)
        self.assertIn("\n  x.cpp: its flags are in a response file\n", found)
        self.assertIn(f"\n  {self.root}/0.cpp: none0.h: No such file or directory\n", found)
        self.assertTrue(found.endswith("\n  and 2 more\n"))

    def test_a_warning_about_the_command_line_counts_for_the_file(self) -> None:
        self.write({"a.cpp": ""})
        self.commands([GXX, "-I/no/such/folder", "../a.cpp"])
        self.assertRegex(section(self.report(), "Next rungs"), r"-Wmissing-include-dirs +1 +1")

    def test_no_more_files_are_checked_at_once_than_asked(self) -> None:
        self.write({"a.cpp": SHADOW + "struct A { void f() {}; };\n"})
        self.commands([GXX, "../a.cpp"])
        self.assertIn("-Wframe-larger-than", section(self.report(), "Off, and each takes a value that you choose"))
        for cores, arguments, jobs in ((7, (), 7), (None, (), 1), (7, ("--jobs", "3"), 3)):
            with (
                self.subTest(cores=cores, arguments=arguments),
                mock.patch("os.cpu_count", return_value=cores),
                mock.patch.object(trials, "ThreadPoolExecutor", wraps=ThreadPoolExecutor) as trial_pool,
                mock.patch.object(ladder, "ThreadPoolExecutor", wraps=ThreadPoolExecutor) as ladder_pool,
            ):
                self.report(*arguments)
                self.assertEqual({str(call) for call in trial_pool.call_args_list}, {f"call(max_workers={jobs})"})
                self.assertEqual(ladder_pool.call_args_list, [mock.call(max_workers=jobs)])

    def test_only_gcc_is_said_to_find_more_when_optimising(self) -> None:
        self.write({"a.cpp": SHADOW})
        for command, said in (([GXX], True), ([GXX, "-O2"], False), ([CLANGXX], False)):
            with self.subTest(command=command):
                self.commands([*command, "../a.cpp"])
                self.assertEqual("without -O2" in self.report(), said)

    def test_a_project_without_a_hit_is_compiled_once(self) -> None:
        self.write({"a.cpp": "\n"})
        self.commands([GXX, "../a.cpp"])
        with mock.patch.object(trials, "_checked", wraps=trials._checked) as checked:
            self.assertNotIn("Next rungs", self.report())
        checked.assert_called_once()

    def test_every_count_is_what_the_compiler_gives_with_that_warning_on(self) -> None:
        self.write({"a.c": MANY})
        alone = [GCC, "-Wall", "-O2", "-S", "-o", os.devnull, str(self.root / "a.c")]
        self.commands([GCC, "-Wall", "-O2", "-c", "../a.c"])
        found = self.report()
        self.assertNotIn("could not be checked", found)
        costly = {line.split()[0]: int(line.split()[1]) for line in section(found, "Next rungs").splitlines()[1:]}
        free = dict.fromkeys(section(found, "Free rungs (0 hits, enable today)").split(), 0)
        self.assertLessEqual(
            {"-Wextra", "-Wformat-signedness", "-Wunused-parameter", "-Wimplicit-fallthrough", "-Walloc-zero"},
            costly.keys(),
        )
        # The file gives one with the project's own flags.
        already = run(alone).stderr.count("warning: ")
        self.assertEqual(already, 1)
        with ThreadPoolExecutor() as pool:
            said = pool.map(lambda name: (name, run([*alone, name]).stderr.count("warning: ") - already), costly | free)
            self.assertEqual(dict(said), costly | free)

    def test_what_link_time_optimisation_would_put_off_is_counted(self) -> None:
        self.write({"a.c": MANY})
        self.commands([GCC, "-O2", "-flto", "../a.c"])
        self.assertRegex(section(self.report(), "Next rungs"), r"-Walloc-zero +1 +1")

    def test_hits_that_no_warning_gives_alone_are_said(self) -> None:
        self.write({"a.cpp": SHADOW})
        self.commands([GXX, "../a.cpp"])

        def explain(causes: Causes, *_: object) -> None:
            causes.loose = frozenset({TextTest.COSTLY.hits[0]})

        with mock.patch.object(Causes, "explain", explain):
            self.assertIn("\nNot counted: 1 hit that only several of these together give.\n", self.report())

    def test_the_build_s_own_flags_write_nothing_into_the_project(self) -> None:
        self.write({"a.cpp": SHADOW})
        flags = ("--coverage", "-g", "-gsplit-dwarf", "-save-temps", "-fstack-usage", "-flto")
        for compiler in (GXX, CLANGXX):
            self.commands([compiler, *flags, "../a.cpp"])
            with self.subTest(compiler=compiler):
                self.assertRegex(section(self.report(), "Next rungs"), r"-Wshadow +1 +1")
                files = {str(path.relative_to(self.root)) for path in self.root.rglob("*") if path.is_file()}
                self.assertEqual(files, {"a.cpp", "build/compile_commands.json"})

    def test_what_is_settled_is_in_no_list(self) -> None:
        self.write({"a.cpp": SHADOW + "enum X { x }; enum Y { y }; bool b = x == y;\n"})
        self.commands([GXX, "../a.cpp"])
        self.write(
            {
                ".one-more-warning.toml": '[[climbed]]\nwarning = "-Wshadow"\ncompiler = "gcc"\n'
                '[[declined]]\nwarning = "-Wenum-compare"\nreason = "a test"\n'
            }
        )
        found = self.report().split()
        self.assertNotIn("-Wshadow", found)
        self.assertNotIn("-Wenum-compare", found)

    def test_a_build_can_be_named_and_the_jobs_set(self) -> None:
        self.write({"a.cpp": SHADOW})
        self.commands([GXX, "../a.cpp"], folder="one")
        self.commands([GXX, "-Wshadow", "../a.cpp"], folder="two")
        self.assertEqual(self.run_it("report")[0], 2)
        self.assertIn("-Wshadow ", self.report("--build", str(self.root / "one"), "-j1"))
        self.assertNotIn("-Wshadow ", self.report("--build", str(self.root / "two"), "--jobs", "3"))


class TextTest(unittest.TestCase):
    """The reports in full, on ladders made by hand."""

    UNIT = Unit(Path("/p/a.cpp"), Path("/p"), "g++", (), "c++")
    GCC = Compiler("g++", "gcc", "g++ 1.2", Policy({}, {}, ()))
    BUILD = Build(Path("/p/compile_commands.json"), (UNIT,), ())
    COSTLY = Rung("-Wa", (Hit(Path("/p/a.cpp"), 0, 0, "-Wb", "all of it"), Hit(Path("/q/b.cpp"), 2, 3, "-Wa", "x")))

    def ladder(self, *rungs: Rung, elsewhere: int = 0, failed: int = 0, loose: tuple[Hit, ...] = ()) -> Ladder:
        files = Files(self.GCC, "c++", ((self.UNIT, Warnings(frozenset({"-Won"}), frozenset(), frozenset())),))
        found = Trial({}, elsewhere, tuple((Path(f"/p/{number}.cpp"), "why") for number in range(failed)))
        return Ladder(files, found, rungs, {}, (), (), loose)

    def test_a_report_in_full(self) -> None:
        # Two of these names fill a line of 100 columns to the last one.
        long = [f"-W{letter}{'-x' * 22}y" for letter in "cde"]
        rungs = (*(Rung(name, ()) for name in long), self.COSTLY)
        self.assertEqual(
            report.ladders([self.ladder(*rungs, elsewhere=1234, loose=self.COSTLY.hits[:1])], self.BUILD),
            "g++ 1.2, C++: 1 file, 1 warning on in all of them\n"
            "\n"
            "Free rungs (0 hits, enable today):\n"
            f"  {long[0]}  {long[1]}\n"
            f"  {long[2]}\n"
            "\n"
            "Next rungs:\n"
            "  warning     hits  files\n"
            "  -Wa            2      2\n"
            "\n"
            "This build compiles 1 file without -O2: some warnings find more with it, so one that is free here may "
            "not be there.\n"
            "\n"
            "Not counted: 1 hit that only several of these together give.\n"
            "\n"
            "Not counted: 1,234 hits outside the project's own code.\n",
        )
        self.assertEqual(len(f"  {long[0]}  {long[1]}"), report.WIDTH)

    def test_only_the_first_files_left_out_are_listed(self) -> None:
        for failed, end in (
            (0, "on in all of them\n\nNothing left to climb.\n"),
            (5, "\n  /p/4.cpp: why\n"),
            (6, "\n  and 1 more\n"),
        ):
            with self.subTest(failed=failed):
                found = report.ladders([self.ladder(failed=failed)], self.BUILD)
                self.assertTrue(found.endswith(end), found)

    def test_a_step_in_full(self) -> None:
        rung = replace(self.COSTLY, brings=("-Wb", "-Wc"))
        found = report.step(self.ladder(rung), rung, Path("/p"))
        self.assertEqual(
            found.partition("\n\nEnable")[0],
            "Next: -Wa (2 fixes in 2 files)\n"
            "On: g++ 1.2, C++\n"
            "It also turns on: -Wb  -Wc\n"
            "\n"
            "  a.cpp: all of it [-Wb]\n"
            "  /q/b.cpp:2:3: x [-Wa]",
        )

    def test_the_cheapest_rung_is_found_on_any_ladder(self) -> None:
        free = Rung("-Wz", ())
        first, second = self.ladder(self.COSTLY), self.ladder(free)
        self.assertEqual(cheapest([first, second]), (second, free))
        self.assertIsNone(cheapest([self.ladder()]))


class OutputTest(unittest.TestCase):
    """What a compiler writes, read line by line."""

    UNIT = Unit(Path("/p/a.cpp"), Path("/p/build"), "g++", (), "c++")

    def test_each_warning_with_a_name_is_a_hit_and_each_error_is_not(self) -> None:
        output = (
            "../b.hpp: In function 'int f()':\n"
            "../b.hpp:3:7: warning: shadows [a] parameter [-Wshadow]\n"
            "../b.hpp:1:2: note: here\n"
            "../b.hpp:9: warning: unused [-Wunused-macros]\n"
            "cc1plus: warning: no such folder [-Wmissing-include-dirs]\n"
            "../b.hpp:3:7: warning: wrong [-Wformat=]\n"
            "../b.hpp:4:1: warning: without a name\n"
            "../b.hpp:5:1: error: one [-Werror,-Wvla]\n"
            "../b.hpp:6:1: fatal error: two\n"
        )
        hits, error = parse(output, self.UNIT)
        self.assertEqual(
            ([astuple(hit) for hit in hits], error),
            (
                [
                    (Path("/p/b.hpp"), 3, 7, "-Wshadow", "shadows [a] parameter"),
                    (Path("/p/b.hpp"), 9, 0, "-Wunused-macros", "unused"),
                    (Path("/p/a.cpp"), 0, 0, "-Wmissing-include-dirs", "no such folder"),
                    (Path("/p/b.hpp"), 3, 7, "-Wformat", "wrong"),
                ],
                "one",
            ),
        )

    def test_brackets_that_hold_no_name_are_part_of_the_text(self) -> None:
        self.assertEqual(parse("a:1:2: warning: x [-Wa b]", self.UNIT), ([], None))

    def test_hits_outside_the_project_are_counted_apart(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "h.hpp").write_text(SHADOW)
            (root / "own").mkdir()
            (root / "own" / "a.cpp").write_text('#include "../h.hpp"\n' + SHADOW.replace("f(", "g("))
            unit = Unit(root / "own" / "a.cpp", root, GXX, (), "c++")
            compiler = Compiler.identify(GXX, root)
            found = Trials(compiler, Own(root / "own"), 1).build([unit], ["-Wshadow"])
        self.assertEqual(([hit.line for hit in found.hits[unit]], found.elsewhere), ([2], 1))

    def test_a_compiler_that_fails_without_an_error_is_named_with_its_status(self) -> None:
        compiler = Compiler("false", "gcc", "false 1", Policy.load("gcc"))
        unit = replace(self.UNIT, directory=Path())
        found = Trials(compiler, Own(Path("/p")), 1).build([unit], ())
        self.assertEqual(found, Trial({unit: frozenset()}, 0, ((unit.file, "false exited with status 1"),)))


class CommandLineTest(CommandTestCase):
    def test_what_cannot_be_answered_is_an_error_of_its_own(self) -> None:
        status, out, err = self.run_it("report")
        self.assertEqual((status, out), (2, ""))
        self.assertTrue(err.startswith("one-more-warning: no compile_commands.json in "))

    def test_the_jobs_are_a_number_above_0(self) -> None:
        for jobs in ("0", "-1", "x"):
            with self.subTest(jobs=jobs), self.assertRaises(SystemExit) as raised:
                self.run_it("report", f"--jobs={jobs}")
            self.assertEqual(raised.exception.code, 2)

    def said(self, *arguments: str) -> tuple[object, str, str]:
        """How the command ends when argparse ends it, with each run of blanks written as one space."""
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict(os.environ, {"COLUMNS": "200", "NO_COLOR": "1"}),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            self.assertRaises(SystemExit) as raised,
        ):
            main(arguments)
        return raised.exception.code, " ".join(out.getvalue().split()), " ".join(err.getvalue().split())

    def test_what_is_wrong_with_an_argument_is_said(self) -> None:
        self.assertEqual(
            self.said("report", "-j0"),
            (
                2,
                "",
                "usage: one-more-warning report [-h] [--build PATH] [--exclude DIR] [--jobs JOBS] [project] "
                "one-more-warning report: error: argument --jobs/-j: must be a whole number above 0",
            ),
        )
        code, _, err = self.said()
        self.assertEqual(code, 2)
        self.assertIn("error: the following arguments are required: COMMAND", err)

    def test_the_help(self) -> None:
        report_is = "what is on, what is off, and what each warning would cost"
        next_is = "the one warning to enable next, with every place to fix"
        check_is = "fail unless every climbed warning is on, and an error, in every file"
        project = (
            "positional arguments: project the project's root folder options: -h, --help show this help message and"
        )
        build = "exit --build PATH the compile_commands.json to read, or the folder with it"
        self.assertEqual(
            self.said("--help"),
            (
                0,
                "usage: one-more-warning [-h] [--version] COMMAND ... Propose the next compiler warning to enable. "
                f"positional arguments: COMMAND report {report_is} next {next_is} check {check_is} "
                "options: -h, --help show this help message and exit --version show program's version number and exit",
                "",
            ),
        )
        for name, summary in (("report", report_is), ("next", next_is)):
            code, out, _ = self.said(name, "--help")
            self.assertEqual(code, 0)
            self.assertEqual(
                # Python 3.12 repeats the value's name after each spelling.
                out.replace("--jobs JOBS, -j JOBS", "--jobs, -j JOBS"),
                f"usage: one-more-warning {name} [-h] [--build PATH] [--exclude DIR] [--jobs JOBS] [project] {summary} "
                f"{project} {build} --exclude DIR code that is not the project's "
                "--jobs, -j JOBS files to check at once",
            )

    def test_check_runs_no_trial_so_it_takes_no_option_of_one(self) -> None:
        usage = "usage: one-more-warning check [-h] [--build PATH] [--ci | --local] [project] fail unless every climbed"
        said = self.said("check", "--help")[1]
        self.assertTrue(said.startswith(usage))
        self.assertIn("--ci fail on what is found of CI's builds too", said)
        self.assertIn("--local check the local build only, not CI's builds", said)

    def test_the_version(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as raised:
            main(["--version"])
        self.assertEqual((raised.exception.code, out.getvalue()), (0, f"one-more-warning {__version__}\n"))

    def test_it_runs_as_a_module_too(self) -> None:
        out = io.StringIO()
        with (
            mock.patch("sys.argv", ["one_more_warning", "--version"]),
            contextlib.redirect_stdout(out),
            self.assertRaises(SystemExit) as raised,
        ):
            runpy.run_module("one_more_warning", run_name="__main__")
        self.assertEqual((raised.exception.code, out.getvalue()), (0, f"one-more-warning {__version__}\n"))

    def test_the_project_is_the_current_folder_unless_named(self) -> None:
        self.write({"a.cpp": SHADOW})
        self.commands([GXX, "../a.cpp"])
        out = io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(out):
            self.assertEqual(main(["report"]), 0)
        self.assertRegex(section(out.getvalue(), "Next rungs"), r"-Wshadow +1 +1")
        self.assertFalse(Path("report").exists())

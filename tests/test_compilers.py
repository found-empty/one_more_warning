from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from unittest import TestCase, mock

from one_more_warning import compilers
from one_more_warning.build import Unit
from one_more_warning.compilers import Compiler, CompilerError, Policy
from tests.support import CLANG, CLANGXX, GCC, GXX, ProjectTestCase

HERE = Path()


def unit(command: str, *arguments: str, language: str = "c++") -> Unit:
    return Unit(Path("a"), HERE, command, arguments, language)


class IdentifyTest(ProjectTestCase):
    def test_gcc_and_clang_are_told_apart_by_what_they_say(self) -> None:
        for command, kind in ((GXX, "gcc"), (GCC, "gcc"), (CLANGXX, "clang"), (CLANG, "clang")):
            with self.subTest(command=command):
                found = Compiler.identify(command, HERE)
                self.assertEqual((found.command, found.kind), (command, kind))
                self.assertNotIn("\n", found.version)
                self.assertRegex(found.version, r"\d+\.\d+")

    def test_a_compiler_named_by_a_path_is_relative_to_where_it_runs(self) -> None:
        (self.root / "bin").mkdir()
        (self.root / "bin" / "cc").symlink_to(str(shutil.which(GCC)))
        self.assertEqual(Compiler.identify("bin/cc", self.root).command, str(self.root / "bin" / "cc"))

    def test_any_other_program_is_an_error(self) -> None:
        with self.assertRaisesRegex(CompilerError, "^git is not GCC or Clang, the compilers supported so far$"):
            Compiler.identify("git", HERE)

    def test_a_compiler_that_is_not_installed_is_an_error(self) -> None:
        with self.assertRaisesRegex(CompilerError, "^cannot run no-such-compiler: No such file or directory$"):
            Compiler.identify("no-such-compiler", HERE)

    def test_a_command_that_cannot_be_one_is_an_error(self) -> None:
        with self.assertRaisesRegex(CompilerError, "^cannot run g\0: embedded null byte$"):
            Compiler.identify("g\0", HERE)


class RunTest(TestCase):
    def test_a_program_writes_in_english_whatever_the_user_s_language(self) -> None:
        with mock.patch.dict(os.environ, {"LC_ALL": "de_DE.UTF-8", "OTHER": "kept"}):
            self.assertEqual(compilers.run(["sh", "-c", 'echo "$LC_ALL $OTHER"']).stdout, "C kept\n")

    def test_what_is_not_text_is_replaced(self) -> None:
        self.assertEqual(compilers.run(["printf", "a\\377b"]).stdout, "a\ufffdb")


class WarningsTest(TestCase):
    """What flags make of the warnings, asked of both compilers."""

    def test_a_warning_is_on_only_where_the_flags_turn_it_on(self) -> None:
        for command in (GXX, CLANGXX):
            compiler = Compiler.identify(command, HERE)
            for arguments, on in (
                (("-Wall",), False),
                (("-Wall", "-Wshadow"), True),
                (("-Wshadow", "-Wno-shadow"), False),
                (("-Wshadow", "-w"), False),
            ):
                with self.subTest(command=command, arguments=arguments):
                    found = compiler.warnings(unit(command, *arguments))
                    self.assertEqual(("-Wshadow" in found.on, "-Wshadow" in found.off), (on, not on))
                    self.assertEqual(found.on & found.off, frozenset())

    def test_a_warning_is_an_error_as_the_last_flags_about_it_say(self) -> None:
        for command in (GXX, CLANGXX):
            compiler = Compiler.identify(command, HERE)
            for arguments, error in (
                (("-Wshadow",), False),
                (("-Wshadow", "-Werror"), True),
                (("-Wshadow", "-Werror", "-Wno-error"), False),
                (("-Werror=shadow",), True),
                (("-Wshadow", "-Werror", "-Wno-error=shadow"), False),
                (("-Wshadow", "-Werror", "-Wfatal-errors"), True),
            ):
                with self.subTest(command=command, arguments=arguments):
                    found = compiler.warnings(unit(command, *arguments))
                    self.assertIn("-Wshadow", found.on)
                    self.assertEqual("-Wshadow" in found.errors, error)

    def test_each_language_has_warnings_of_its_own(self) -> None:
        compiler = Compiler.identify(GCC, HERE)
        c, cxx = (compiler.warnings(unit(GCC, language=language)) for language in ("c", "c++"))
        self.assertIn("-Wjump-misses-init", c.off)
        self.assertNotIn("-Wjump-misses-init", cxx.off | cxx.on)
        self.assertIn("-Wold-style-cast", cxx.off)
        self.assertNotIn("-Wold-style-cast", c.off | c.on)

    def test_gcc_does_not_say_whether_some_are_on(self) -> None:
        found = Compiler.identify(GXX, HERE).warnings(unit(GXX))
        self.assertIn("-Wextra-semi", found.unsaid)
        self.assertEqual({name for name in found.unsaid if name[-1] in "=-"}, set())
        self.assertIn("-Wextra-semi", Compiler.identify(GXX, HERE).warnings(unit(GXX, "-Wextra-semi")).on)

    def test_wall_is_on_when_it_is_given(self) -> None:
        compiler = Compiler.identify(GXX, HERE)
        for arguments, on in (((), False), (("-Wall",), True), (("-Wall", "-Wno-all", "-Wextra"), False)):
            with self.subTest(arguments=arguments):
                found = compiler.warnings(unit(GXX, *arguments))
                self.assertEqual(("-Wall" in found.on, "-Wall" in found.off), (on, not on))

    def test_a_flag_that_names_a_warning_says_what_gcc_does_not(self) -> None:
        compiler = Compiler.identify(GCC, HERE)
        name = "-Wunused-parameter"
        for arguments, on in (
            (("-Werror=unused-parameter",), True),
            (("-Wno-unused-parameter", "-Wunused-parameter"), True),
            (("-Wextra", "-Wno-unused-parameter"), False),
        ):
            with self.subTest(arguments=arguments):
                found = compiler.warnings(unit(GCC, *arguments, language="c"))
                self.assertEqual((name in found.on, name in found.off, name in found.unsaid), (on, not on, False))

    def test_a_warning_with_levels_is_on_above_the_lowest(self) -> None:
        compiler = Compiler.identify(GCC, HERE)
        for arguments, on in (((), False), (("-Wextra",), True), (("-Wextra", "-Wimplicit-fallthrough=0"), False)):
            with self.subTest(arguments=arguments):
                found = compiler.warnings(unit(GCC, *arguments, language="c"))
                name = "-Wimplicit-fallthrough"
                self.assertEqual((name in found.on, name in found.off, name in found.unsaid), (on, not on, False))
        self.assertIn("-Wimplicit-fallthrough", compiler.brings([unit(GCC, language="c")], "-Wextra"))
        # Below 0, the level is the language version's.
        self.assertIn("-Wshift-overflow", compiler.warnings(unit(GCC, language="c")).unsaid)

    def test_a_warning_with_levels_is_an_error_by_its_name_too(self) -> None:
        compiler = Compiler.identify(GXX, HERE)
        for arguments, error in (
            (("-Werror=format",), True),
            (("-Werror=format=2",), True),
            (("-Wformat=2",), False),
            (("-Werror", "-Wformat=2", "-Wno-error=format="), False),
        ):
            with self.subTest(arguments=arguments):
                found = compiler.warnings(unit(GXX, *arguments))
                self.assertIn("-Wformat", found.on)
                self.assertEqual("-Wformat" in found.errors, error)
        self.assertEqual(compiler.warnings(unit(GXX, "-Wundef", "-Werror=shadow=local")).errors, {"-Wshadow=local"})

    def test_a_warning_whose_value_the_project_chooses_is_told_apart(self) -> None:
        compiler = Compiler.identify(GXX, HERE)
        found = compiler.warnings(unit(GXX))
        self.assertLessEqual({"-Wframe-larger-than", "-Wstack-usage"}, found.valued)
        self.assertEqual(found.valued & (found.on | found.off | found.unsaid), set())
        self.assertIn("-Wframe-larger-than", compiler.warnings(unit(GXX, "-Wframe-larger-than=99")).on)

    def test_what_gcc_lists_for_another_language_is_tried(self) -> None:
        # GCC 15 says that -Wunused-parameter is for Modula-2, and takes it for C. GCC 16 lists as off, for C, some that
        # it does not take there, as -Wprotocol here.
        listing = (
            "  -Wall \\n  -Wunused-parameter  [available in Modula-2]\\n  -Wtabs  [available in Fortran]\\n"
            "  -Wprotocol  [disabled]\\n"
        )
        said = compilers.run(["printf", listing])
        real = compilers.run

        def run(command: Sequence[str], directory: Path | None = None) -> subprocess.CompletedProcess[str]:
            if "--help=warnings" in command:
                return said
            # Nothing is built to find out.
            self.assertTrue("--version" in command or "-fsyntax-only" in command, command)
            return real(command, directory)

        with mock.patch.object(compilers, "run", run):
            found = Compiler.identify(GCC, HERE).warnings(unit(GCC, language="c"))
        self.assertEqual((found.on, found.off, found.unsaid), (set(), {"-Wall"}, {"-Wunused-parameter"}))

    def test_the_same_flags_are_asked_about_once(self) -> None:
        for command in (GXX, CLANGXX):
            compiler = Compiler.identify(command, HERE)
            first = compiler.warnings(unit(command, "-Wall", "-DX"))
            with self.subTest(command=command), mock.patch.object(compilers, "run") as run:
                self.assertIs(compiler.warnings(unit(command, "-DY", "-Wall")), first)
                run.assert_not_called()

    def test_diagtool_is_given_a_file_which_it_needs_before_clang_23(self) -> None:
        compiler = Compiler.identify(CLANGXX, HERE)
        with mock.patch.object(compilers, "run", wraps=compilers.run) as run:
            compiler.warnings(unit(CLANGXX, "-Wall"))
        self.assertEqual([Path(call.args[0][-1]).name for call in run.call_args_list], ["empty.cpp"] * 2)

    def test_flags_a_compiler_refuses_are_an_error_with_what_it_says(self) -> None:
        with self.assertRaisesRegex(CompilerError, r"does not list its warnings: .*unrecognized"):
            Compiler.identify(GXX, HERE).warnings(unit(GXX, "-std=c++1"))
        with self.assertRaisesRegex(CompilerError, "^true does not list its warnings: it said nothing$"):
            Compiler("true", "gcc", "gcc 1", Policy.load("gcc")).warnings(unit("true"))


class BringsTest(TestCase):
    """What turning on one warning turns on with it."""

    def brings(self, command: str, warning: str, *arguments: str, language: str = "c++") -> frozenset[str]:
        return Compiler.identify(command, HERE).brings([unit(command, *arguments, language=language)], warning)

    def test_a_warning_alone_brings_itself(self) -> None:
        for command in (GXX, CLANGXX):
            with self.subTest(command=command):
                self.assertEqual(self.brings(command, "-Wold-style-cast"), {"-Wold-style-cast"})

    def test_a_group_brings_its_members(self) -> None:
        self.assertIn("-Wnon-virtual-dtor", self.brings(GXX, "-Weffc++"))
        found = self.brings(CLANGXX, "-Wconversion")
        # The second is in a group within the group.
        self.assertLessEqual({"-Wconversion", "-Wshorten-64-to-32", "-Wimplicit-int-float-conversion"}, found)
        self.assertNotIn("-Wshadow", found)

    def test_a_group_does_not_bring_what_is_on_already(self) -> None:
        self.assertNotIn("-Wnon-virtual-dtor", self.brings(GXX, "-Weffc++", "-Wnon-virtual-dtor"))
        self.assertNotIn("-Wshorten-64-to-32", self.brings(CLANGXX, "-Wconversion", "-Wshorten-64-to-32"))

    def test_what_any_of_the_files_would_gain_counts(self) -> None:
        compiler = Compiler.identify(GXX, HERE)
        units = [unit(GXX, "-Wnon-virtual-dtor"), unit(GXX)]
        self.assertIn("-Wnon-virtual-dtor", compiler.brings(units, "-Weffc++"))

    def test_clang_s_groups_are_listed_once(self) -> None:
        compiler = Compiler.identify(CLANGXX, HERE)
        compiler.warnings(unit(CLANGXX))
        with mock.patch.object(compilers, "run", wraps=compilers.run) as run:
            for warning in ("-Wconversion", "-Wshadow"):
                compiler.brings([unit(CLANGXX)], warning)
        run.assert_called_once_with([compiler.diagtool, "tree"])

    def test_clang_s_pedantic_brings_extensions_its_group_does_not_list(self) -> None:
        self.assertIn("-Wc++17-extensions", self.brings(CLANG, "-Wpedantic", language="c"))


class DiagtoolTest(ProjectTestCase):
    """Clang's warnings are listed by diagtool, a program beside it."""

    def test_the_one_beside_the_compiler_is_used(self) -> None:
        self.write({"real/clang": "", "real/diagtool": ""})
        (self.root / "real" / "clang").chmod(0o755)
        (self.root / "clang-7").symlink_to(self.root / "real" / "clang")
        self.assertEqual(compilers._diagtool(str(self.root / "clang-7")), str(self.root / "real" / "diagtool"))

    def test_else_the_one_of_the_same_version_on_the_path(self) -> None:
        paths = {"clang-7": str(self.root / "clang-7"), "diagtool-7": "/elsewhere/diagtool-7"}
        with mock.patch.object(shutil, "which", paths.get):
            self.assertEqual(compilers._diagtool("clang-7"), "/elsewhere/diagtool-7")

    def test_without_a_version_or_a_compiler_there_is_none(self) -> None:
        with mock.patch.object(shutil, "which", {"clang": str(self.root / "clang")}.get):
            self.assertIsNone(compilers._diagtool("clang"))
            self.assertIsNone(compilers._diagtool("clang-7"))

    def test_without_it_the_warnings_cannot_be_listed(self) -> None:
        compiler = Compiler("clang", "clang", "clang 7", Policy.load("clang"))
        with self.assertRaisesRegex(CompilerError, "^diagtool, which lists the warnings of clang 7, is not installed"):
            compiler.warnings(unit("clang"))

    def test_one_that_lists_nothing_is_an_error(self) -> None:
        compiler = Compiler("clang", "clang", "clang 7", Policy.load("clang"), "true")
        with self.assertRaisesRegex(CompilerError, "^true does not list the warnings of clang 7$"):
            compiler.warnings(unit("clang"))


class PolicyTest(TestCase):
    def test_a_fact_says_why_it_is_never_proposed(self) -> None:
        self.assertEqual(Policy.load("gcc").fact("-Wpadded"), "reports every padded struct")
        self.assertEqual(Policy.load("clang").fact("-Wc++98-compat"), "reports what C++98 does not have")
        self.assertIsNone(Policy.load("clang").fact("-Wshadow"))

    def test_the_others_are_told_apart_by_name(self) -> None:
        policy = Policy.load("clang")
        self.assertTrue(policy.is_foreign("-Wobjc-messaging-id"))
        self.assertFalse(policy.is_foreign("-Wshadow"))

    def test_an_option_a_warning_needs_is_lacking_unless_every_file_has_it(self) -> None:
        policy = Policy.load("gcc")
        for arguments, lacking in (
            ((), "-O2"),
            (("-O2",), None),
            (("-O0", "-Os"), None),
            (("-O2", "-O0"), "-O2"),
            (("-O1",), "-O2"),
            (("-O",), "-O2"),
            (("-Og",), "-O2"),
        ):
            with self.subTest(arguments=arguments):
                self.assertEqual(policy.lacks("-Wnull-dereference", [unit(GXX, *arguments)]), lacking)
        self.assertEqual(policy.lacks("-Wnull-dereference", [unit(GXX, "-O2"), unit(GXX)]), "-O2")
        self.assertIsNone(policy.lacks("-Wshadow", [unit(GXX)]))
        self.assertEqual(policy.lacks("-Wstack-protector", [unit(GXX, "-O2")]), "-fstack-protector")
        self.assertIsNone(policy.lacks("-Wstack-protector", [unit(GXX, "-O2", "-fstack-protector-strong")]))

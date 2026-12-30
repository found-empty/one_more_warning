from __future__ import annotations

import contextlib
import json
from pathlib import Path

from one_more_warning.build import Build, BuildError, Unit, find, read
from tests.support import ProjectTestCase


class FindTest(ProjectTestCase):
    def test_the_one_at_the_root_is_read_before_any_other(self) -> None:
        self.write({"compile_commands.json": "[]", "build/compile_commands.json": "[]"})
        self.assertEqual(find(self.root), self.root / "compile_commands.json")

    def test_one_in_a_build_folder_is_found_up_to_two_deep(self) -> None:
        for folder in ("build", "out/debug"):
            with self.subTest(folder=folder):
                self.write({f"{folder}/compile_commands.json": "[]"})
                self.assertEqual(find(self.root), self.root / folder / "compile_commands.json")
                (self.root / folder / "compile_commands.json").unlink()

    def test_several_are_an_error_that_names_them(self) -> None:
        self.write({"a/compile_commands.json": "[]", "b/c/compile_commands.json": "[]"})
        with self.assertRaises(BuildError) as raised:
            find(self.root)
        self.assertEqual(
            str(raised.exception),
            "several builds, name one with --build: a/compile_commands.json, b/c/compile_commands.json",
        )

    def test_none_is_an_error_that_says_how_to_make_one(self) -> None:
        with self.assertRaises(BuildError) as raised:
            find(self.root)
        self.assertTrue(
            str(raised.exception).startswith(f"no compile_commands.json in {self.root}: make one with `cma")
        )


class ReadTest(ProjectTestCase):
    def read(self, *entries: object) -> Build:
        self.write({"compile_commands.json": json.dumps(entries)})
        return read(self.root)

    def unit(self, command: str, file: str = "a.cpp") -> Unit:
        build = self.read({"directory": str(self.root), "file": file, "command": command})
        self.assertEqual(build.unread, ())
        [unit] = build.units
        return unit

    def test_a_command_is_read_without_its_file_and_what_names_an_output(self) -> None:
        unit = self.unit('g++ -DX="a b" -Iinclude -Wall -MD -MP -MT a.o -MF a.d -o a.o -c a.cpp')
        expected = Unit(self.root / "a.cpp", self.root, "g++", ("-DX=a b", "-Iinclude", "-Wall"), "c++")
        self.assertEqual(unit, expected)

    def test_every_option_that_names_an_output_is_left_out(self) -> None:
        unit = self.unit("g++ -M -MM -MMD -MQ x -- a.cpp")
        self.assertEqual(unit.arguments, ())

    def test_the_file_is_left_out_however_the_command_names_it(self) -> None:
        self.assertEqual(self.unit(f"g++ -Wall -c {self.root}/a.cpp").arguments, ("-Wall",))

    def test_another_argument_that_is_no_option_is_kept(self) -> None:
        self.assertEqual(self.unit("g++ -include all.h a.cpp").arguments, ("-include", "all.h"))

    def test_arguments_are_read_as_a_list_too(self) -> None:
        build = self.read({"directory": ".", "file": "a.c", "arguments": ["gcc", "-DX=a b", "-c", "a.c"]})
        self.assertEqual([unit.arguments for unit in build.units], [("-DX=a b",)])

    def test_a_compiler_launcher_is_not_the_compiler(self) -> None:
        self.assertEqual(self.unit("/usr/bin/ccache distcc g++ -c a.cpp").compiler, "g++")
        self.assertEqual(self.unit("ccache g++ -c a.cpp").compiler, "g++")
        self.assertEqual(self.unit("ccache g++").compiler, "g++")
        self.assertEqual(self.unit("ccache").compiler, "ccache")

    def test_the_folder_a_command_runs_in_is_its_entry_s(self) -> None:
        for folder, expected in (("sub", self.root / "sub"), ("/elsewhere", Path("/elsewhere"))):
            with self.subTest(folder=folder):
                [unit] = self.read({"directory": folder, "file": "a.c", "command": "gcc a.c"}).units
                self.assertEqual((unit.directory, unit.file), (expected, expected / "a.c"))

    def test_an_option_without_its_argument_is_let_be(self) -> None:
        self.assertEqual(self.unit("g++ a.cpp -o").arguments, ())
        self.assertEqual(self.unit("g++ a.cpp -x").language, "c++")

    def test_the_language_is_the_suffix_s_unless_an_option_says_otherwise(self) -> None:
        for file, option, language in (
            ("a.c", "", "c"),
            ("a.cc", "", "c++"),
            ("a.C", "", "c++"),
            ("a.c", "-xc++", "c++"),
            ("a.c", "-x c++", "c++"),
            ("a.cpp", "-x c++ -x c", "c"),
        ):
            with self.subTest(file=file, option=option):
                self.assertEqual(self.unit(f"cc {option} -c {file}", file).language, language)

    def test_a_file_in_another_language_is_no_part_of_the_build(self) -> None:
        build = self.read(
            {"directory": ".", "file": "a.f90", "command": "gfortran a.f90"},
            {"directory": ".", "file": "a.c", "command": "clang -x cuda a.c"},
            {"directory": ".", "file": "b.c", "command": "gcc b.c"},
        )
        self.assertEqual([unit.file.name for unit in build.units], ["b.c"])
        self.assertEqual(build.unread, ())

    def test_the_same_command_twice_is_one_unit(self) -> None:
        entry = {"directory": ".", "file": "a.c", "command": "gcc a.c"}
        self.assertEqual(len(self.read(entry, entry).units), 1)

    def test_what_cannot_be_read_is_listed_with_why(self) -> None:
        build = self.read(
            {"directory": "."},
            "x" * 100,
            {"file": "none.c"},
            {"file": "quote.c", "command": "gcc 'quote.c"},
            {"file": "list.c", "arguments": ["gcc", 1]},
            {"file": "flags.c", "command": "gcc @flags.rsp flags.c"},
        )
        self.assertEqual(build.units, ())
        self.assertEqual(
            build.unread,
            (
                ("{'directory': '.'}", "the entry names no file"),
                ("x" * 80, "the entry names no file"),
                ("none.c", "the entry has no command"),
                ("quote.c", "the entry has no command"),
                ("list.c", "the entry has no command"),
                ("flags.c", "its flags are in a response file"),
            ),
        )

    def test_the_folder_or_the_file_can_be_named(self) -> None:
        self.write({"b/compile_commands.json": '[{"file": "a.c", "command": "gcc a.c"}]'})
        for path in (self.root / "b", self.root / "b" / "compile_commands.json"):
            with self.subTest(path=path):
                build = read(path)
                self.assertEqual(build.path, self.root / "b" / "compile_commands.json")
                self.assertEqual([unit.file for unit in build.units], [self.root / "b" / "a.c"])

    def test_a_path_is_resolved_as_the_commands_run_in_other_folders(self) -> None:
        self.write({"b/compile_commands.json": '[{"file": "a.c", "command": "./cc a.c"}]'})
        with contextlib.chdir(self.root):
            [unit] = read(Path("b")).units
        self.assertEqual((unit.file, unit.directory), (self.root / "b" / "a.c", self.root / "b"))

    def test_a_file_that_is_no_list_of_commands_is_an_error(self) -> None:
        for text, why in (
            ("{", "cannot read "),
            ("{}", "it is not a list of commands"),
            ("[]", "compiles no C or C++ file"),
        ):
            with self.subTest(text=text), self.assertRaises(BuildError) as raised:
                self.write({"compile_commands.json": text})
                read(self.root)
            self.assertIn(why, str(raised.exception))

    def test_a_missing_file_is_an_error(self) -> None:
        with self.assertRaisesRegex(BuildError, "No such file"):
            read(self.root / "nowhere.json")

    def test_only_what_decides_the_warnings_is_asked_about(self) -> None:
        arguments = ("-Wall", "-w", "-pedantic-errors", "-std=c++20", "-O2", "-DX", "-fPIC")
        unit = Unit(Path("a.c"), Path(), "gcc", arguments, "c")
        self.assertEqual(unit.warning_arguments, ("-Wall", "-w", "-pedantic-errors", "-std=c++20", "-O2"))

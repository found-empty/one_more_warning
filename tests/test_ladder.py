"""`next` and `check`, with the state file they read."""

from __future__ import annotations

from one_more_warning.state import Climbed, State, StateError, read
from tests.support import CLANGXX, GCC, GXX
from tests.test_report import CAST, SHADOW, CommandTestCase


class StateTest(CommandTestCase):
    def state(self, text: str) -> State:
        self.write({".one-more-warning.toml": text})
        return read(self.root)

    def test_a_project_without_one_has_decided_nothing(self) -> None:
        self.assertEqual(read(self.root), State((), ()))

    def test_what_is_climbed_and_declined_is_read(self) -> None:
        found = self.state(
            '[[climbed]]\nwarning = "-Wshadow"\ncompiler = "gcc"\n[[declined]]\nwarning = "-Wvla"\nreason = " fine "\n'
        )
        self.assertEqual(found, State((Climbed("-Wshadow", "gcc"),), (("-Wvla", "fine"),)))
        self.assertEqual(found.settled("gcc"), {"-Wshadow", "-Wvla"})
        self.assertEqual(found.settled("clang"), {"-Wvla"})

    def test_a_warning_can_be_climbed_on_clang(self) -> None:
        found = self.state('[[climbed]]\nwarning = "-Wshadow"\ncompiler = "clang"\n')
        self.assertEqual(found, State((Climbed("-Wshadow", "clang"),), ()))

    def test_anything_else_in_it_is_an_error(self) -> None:
        for text, why in (
            ("climbed", "cannot read .one-more-warning.toml: "),
            ("climb = 1", ".one-more-warning.toml: unknown key 'climb'"),
            ("climbed = 1", ".one-more-warning.toml: write each one as [[climbed]]"),
            ("climbed = [1]", "each [[climbed]] needs warning and compiler, and nothing else"),
            ('[[climbed]]\nwarning = "-Wvla"', "each [[climbed]] needs warning and compiler, and nothing else"),
            ('[[declined]]\nwarning = "-Wvla"\nreason = " "', "each [[declined]] needs warning and reason, and not"),
            ('[[declined]]\nwarning = "-Wvla"\nreason = "x"\nwho = "me"', "each [[declined]] needs warning and reason"),
            ('[[declined]]\nwarning = "vla"\nreason = "x"', "write a warning as its flag, such as -Wshadow, not 'vla'"),
            ('[[climbed]]\nwarning = "-Wvla"\ncompiler = "icc"', "-Wvla's compiler must be gcc or clang, not 'icc'"),
        ):
            with self.subTest(text=text), self.assertRaises(StateError) as raised:
                self.state(text)
            self.assertIn(why, str(raised.exception))


class NextTest(CommandTestCase):
    def next(self, *arguments: str) -> str:
        status, out, err = self.run_it("next", *arguments)
        self.assertEqual((status, err), (0, ""))
        return out

    def all_but(self, *kept: str) -> None:
        """Decline every free rung that the report lists, except `kept`."""
        report = self.report()
        free = report.partition("enable today):\n")[2].partition("\n\n")[0].split()
        self.write(
            {
                ".one-more-warning.toml": "".join(
                    f'[[declined]]\nwarning = "{name}"\nreason = "a test"\n' for name in free if name not in kept
                )
            }
        )

    def test_a_free_rung_comes_first(self) -> None:
        self.write({"a.cpp": SHADOW})
        self.commands([GXX, "../a.cpp"])
        self.all_but("-Wfloat-equal")
        found = self.next()
        self.assertTrue(found.startswith("Next: -Wfloat-equal (nothing to fix)\nOn: "), found)
        self.assertTrue(
            found.endswith(
                "\n\nEnable it with -Werror=float-equal, then record it in .one-more-warning.toml:\n\n"
                '  [[climbed]]\n  warning = "-Wfloat-equal"\n  compiler = "gcc"\n'
            ),
            found,
        )

    def test_then_the_one_with_the_fewest_hits_and_every_place_to_fix(self) -> None:
        self.write({"a.cpp": "static " + SHADOW + "int g() { return f(1); }\nstatic " + CAST})
        self.commands([GXX, "-Wno-unused-function", "../a.cpp"])
        self.write({"a.cpp": "namespace {\n" + SHADOW + "}\nint h();\nint h() { return f(1); }\n"})
        self.all_but()
        found = self.next()
        self.assertTrue(found.startswith("Next: -Wshadow (1 fix in 1 file)\n"), found)
        self.assertRegex(found, r"\n\n  a\.cpp:2:\d+: declaration of .* shadows a parameter \[-Wshadow\]\n\n")

    def test_a_group_says_what_else_it_turns_on(self) -> None:
        self.write({"a.cpp": ""})
        self.commands([CLANGXX, "../a.cpp"])
        self.all_but("-Wconversion")
        self.assertRegex(self.next(), r"\nIt also turns on: .*-Wshorten-64-to-32")

    def test_at_the_top_there_is_nothing_left(self) -> None:
        self.write({"a.cpp": ""})
        self.commands([GXX, "../a.cpp"])
        self.all_but()
        self.assertEqual(self.next(), "Nothing left to climb.\n")
        self.assertIn("\n\nNothing left to climb.\n", self.report())

    def test_no_rung_is_proposed_from_a_count_that_may_be_too_low(self) -> None:
        self.write({"a.cpp": '#include "none.h"\n'})
        self.commands([GXX, "../a.cpp"])
        self.assertEqual(
            self.run_it("next"),
            (
                2,
                "",
                "one-more-warning: 1 file could not be checked in full, so no count is right: "
                f"{self.root}/a.cpp: none.h: No such file or directory\n",
            ),
        )


class CheckTest(CommandTestCase):
    def check(self, *climbed: tuple[str, str]) -> tuple[int, str, str]:
        self.write(
            {
                ".one-more-warning.toml": "".join(
                    f'[[climbed]]\nwarning = "{warning}"\ncompiler = "{compiler}"\n' for warning, compiler in climbed
                )
            }
        )
        return self.run_it("check", "--local")

    def test_a_warning_that_is_an_error_everywhere_is_held(self) -> None:
        for flags in (["-Werror=shadow"], ["-Wshadow", "-Werror"]):
            for compiler, kind in ((GXX, "gcc"), (CLANGXX, "clang")):
                with self.subTest(flags=flags, compiler=compiler):
                    self.commands([compiler, *flags, "../a.cpp"], [compiler, *flags, "../b.cpp"])
                    self.assertEqual(self.check(("-Wshadow", kind)), (0, f"held: -Wshadow ({kind})\n", ""))

    def test_one_that_is_off_in_a_file_has_slipped(self) -> None:
        self.commands([GXX, "-Werror=shadow", "../a.cpp"], *([GXX, f"../{number}.cpp"] for number in range(6)))
        status, out, _ = self.check(("-Wshadow", "gcc"))
        self.assertEqual(status, 1)
        self.assertRegex(out, r"^SLIPPED: -Wshadow is off in 6 files, .*, C\+\+\n  0\.cpp\n  1\.cpp\n")
        self.assertTrue(out.endswith("\n  4.cpp\n  and 1 more\n"), out)

    def test_every_one_that_slipped_is_named(self) -> None:
        self.commands(*([GXX, f"../{number}.cpp"] for number in range(5)))
        status, out, _ = self.check(("-Wshadow", "gcc"), ("-Wundef", "gcc"))
        self.assertEqual((status, out.count("SLIPPED: -Wshadow "), out.count("SLIPPED: -Wundef ")), (1, 1, 1))
        self.assertTrue(out.endswith("\n  4.cpp\n"), out)

    def test_a_file_outside_the_project_is_named_in_full(self) -> None:
        self.commands([GXX, "/elsewhere/a.cpp"])
        self.assertTrue(self.check(("-Wshadow", "gcc"))[1].endswith("\n  /elsewhere/a.cpp\n"))

    def test_one_that_fails_nothing_has_slipped(self) -> None:
        self.commands([GXX, "-Wshadow", "../a.cpp"], [GXX, "-Werror=shadow", "../b.cpp"])
        status, out, _ = self.check(("-Wshadow", "gcc"))
        self.assertEqual(status, 1)
        self.assertRegex(out, r"^SLIPPED: -Wshadow is not an error in 1 file, .*\n  a\.cpp\n$")

    def test_one_the_build_s_compilers_lack_is_not_checked(self) -> None:
        self.commands([GXX, "-Werror=shadow", "../a.cpp"], [GCC, "-Werror=shadow", "../b.c"])
        climbed = (("-Wshadow", "gcc"), ("-Wshadow", "clang"), ("-Wnonsense", "gcc"))
        self.assertEqual(
            self.check(*climbed),
            (
                0,
                "held: -Wshadow (gcc)\n"
                "not checked: -Wshadow, which this build's clang files do not have\n"
                "not checked: -Wnonsense, which this build's gcc files do not have\n",
                "",
            ),
        )
        self.assertEqual(self.check(*climbed[1:])[0], 2)

    def test_one_that_gcc_lists_in_its_own_way_is_held_or_not_like_any(self) -> None:
        for warning in ("-Wall", "-Wimplicit-fallthrough", "-Wformat", "-Wextra-semi"):
            with self.subTest(warning=warning):
                self.commands([GXX, f"-Werror={warning.removeprefix('-W')}", "../a.cpp"])
                self.assertEqual(self.check((warning, "gcc")), (0, f"held: {warning} (gcc)\n", ""))
        # Ubuntu's GCC turns -Wformat on by itself, Homebrew's does not.
        self.commands([GXX, "-Wformat", "../a.cpp"])
        for warning, problem in (
            ("-Wall", "off"),
            ("-Wstack-usage", "off"),
            ("-Wformat", "not an error"),
            ("-Wextra-semi", "not said to be on"),
        ):
            with self.subTest(warning=warning):
                status, out, _ = self.check((warning, "gcc"))
                self.assertEqual((status, out.partition(" in ")[0]), (1, f"SLIPPED: {warning} is {problem}"))

    def test_one_for_a_single_language_is_held_in_that_one(self) -> None:
        self.commands([GXX, "-Werror=old-style-cast", "../a.cpp"], [GCC, "../b.c"])
        self.assertEqual(self.check(("-Wold-style-cast", "gcc")), (0, "held: -Wold-style-cast (gcc)\n", ""))

    def test_nothing_to_check_or_a_file_not_read_is_no_answer(self) -> None:
        self.assertEqual(
            self.run_it("check"),
            (2, "", "one-more-warning: .one-more-warning.toml has no climbed warning to check\n"),
        )
        self.commands([GXX, "@flags", "../a.cpp"])
        self.assertEqual(
            self.check(("-Wshadow", "gcc")),
            (2, "", "one-more-warning: 1 file cannot be checked: ../a.cpp: its flags are in a response file\n"),
        )

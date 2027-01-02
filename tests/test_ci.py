"""`check` in CI's builds, as emptyproof reads them (#18)."""

from __future__ import annotations

import contextlib
import io

from tests.support import GXX
from tests.test_report import SHADOW, CommandTestCase

WORKFLOW = ".github/workflows/ci.yml"
HELD = "held: -Wshadow (gcc)\n"
NOT_COUNTED = "CI's builds are not counted: --ci fails on them too\n"


def _jobs(**steps: str) -> str:
    """A workflow with a job for each name, running its one step on Linux."""
    return "on: push\njobs:\n" + "".join(
        f"  {name}:\n    runs-on: ubuntu-latest\n    steps:\n      - run: {step}\n" for name, step in steps.items()
    )


class CiTest(CommandTestCase):
    """The local build holds -Wshadow as an error; what CI's builds do is the project's, below. `--ci` makes what
    is found of them count."""

    def check(self, flags: str, workflow: str, compiler: str = "gcc", *arguments: str) -> tuple[int, str, str]:
        options = f"add_compile_options({flags})\n" if flags else ""
        cmake = f"cmake_minimum_required(VERSION 3.20)\nproject(p CXX)\n{options}add_executable(app a.cpp)\n"
        state = f'[[climbed]]\nwarning = "-Wshadow"\ncompiler = "{compiler}"\n'
        self.write({"CMakeLists.txt": cmake, "a.cpp": SHADOW, WORKFLOW: workflow, ".one-more-warning.toml": state})
        self.commands([GXX, "-Werror=shadow", "../a.cpp"])
        return self.run_it("check", *(arguments or ("--ci",)))

    def test_a_warning_that_ci_s_builds_make_an_error_is_held_there(self) -> None:
        for flags in ("-Wall -Werror", "-Werror=shadow"):
            with self.subTest(flags=flags):
                found = self.check(flags, _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"))
                self.assertEqual(found, (0, f"{HELD}held in CI: -Wshadow (gcc)\n", ""))

    def test_one_that_ci_s_builds_do_not_make_an_error_has_slipped(self) -> None:
        found = self.check("-Wall -Wshadow", _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"))
        slipped = "SLIPPED in CI: -Wshadow is not an error in CI's gcc builds of C++\n"
        self.assertEqual(found, (1, HELD + slipped, ""))

    def test_each_one_that_slipped_is_named(self) -> None:
        self.check("-Wall", _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"))
        more = '[[climbed]]\nwarning = "-Wundef"\ncompiler = "gcc"\n'
        self.write({".one-more-warning.toml": (self.root / ".one-more-warning.toml").read_text() + more})
        self.commands([GXX, "-Werror=shadow", "-Werror=undef", "../a.cpp"])
        slipped = "".join(
            f"SLIPPED in CI: {warning} is not an error in CI's gcc builds of C++\n"
            for warning in ("-Wshadow", "-Wundef")
        )
        self.assertEqual(self.run_it("check", "--ci"), (1, f"{HELD}held: -Wundef (gcc)\n{slipped}", ""))

    def test_one_that_a_flag_keeps_from_being_an_error_has_slipped(self) -> None:
        found = self.check("-Werror -Wno-error=shadow", _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"))
        slipped = "SLIPPED in CI: -Wshadow is kept from being an error by -Wno-error=shadow in CI's gcc builds of C++\n"
        self.assertEqual(found, (1, HELD + slipped, ""))

    def test_where_emptyproof_cannot_tell_there_is_no_answer(self) -> None:
        workflow = _jobs(gcc="g++ -Werror a.cpp", clang="clang++ a.cpp")
        status, out, err = self.check("", workflow, "clang")
        why = (
            "-Werror is found in CI, not in a job that builds with clang alone: whether its builds have it is not known"
        )
        unchecked = "not checked: -Wshadow, which this build's clang files do not have\n"
        self.assertEqual((status, out, err), (2, f"{unchecked}not known in CI: -Wshadow (clang): {why}\n", ""))

    def test_a_flag_for_the_one_warning_that_only_ci_sets_is_not_known_to_reach_every_build(self) -> None:
        job = "cmake -B b -DCMAKE_CXX_COMPILER=g++ -DCMAKE_CXX_FLAGS=-Werror=shadow"
        status, out, _ = self.check("", _jobs(build=job))
        why = f"-Werror=shadow is set ({WORKFLOW}:6): whether every build has it is not known"
        self.assertEqual((status, out), (2, f"{HELD}not known in CI: -Wshadow (gcc): {why}\n"))

    def test_a_compiler_ci_is_not_seen_to_build_with_is_not_known(self) -> None:
        status, out, _ = self.check("-Werror", _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"), "clang")
        self.assertEqual(status, 2)
        self.assertTrue(out.endswith("not known in CI: -Wshadow (clang): CI is not seen to build with clang\n"), out)

    def built(self, options: str, workflow: str = "", compiler: str = "gcc") -> tuple[int, str]:
        """`check` where the build file has `options` after its target, and CI configures with g++."""
        self.check("", workflow or _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"), compiler)
        cmake = f"cmake_minimum_required(VERSION 3.20)\nproject(p CXX)\nadd_executable(app a.cpp)\n{options}"
        self.write({"CMakeLists.txt": cmake})
        status, out, _ = self.run_it("check", "--ci")
        return status, out.removeprefix(HELD)

    def test_a_flag_for_another_compiler_does_not_hold_it(self) -> None:
        found = self.built("if(MSVC)\n  target_compile_options(app PRIVATE -Werror=shadow)\nendif()\n")
        self.assertEqual(found, (1, "SLIPPED in CI: -Wshadow is not an error in CI's gcc builds of C++\n"))

    def test_a_flag_for_the_one_warning_that_may_not_reach_every_build_is_not_known(self) -> None:
        why = "-Werror=shadow is set (CMakeLists.txt:%d): whether every build has it is not known"
        for options, line in (
            ('option(STRICT "s" OFF)\nif(STRICT)\n  add_compile_options(-Werror=shadow)\nendif()\n', 6),
            ("add_compile_options($<$<CONFIG:Debug>:-Werror=shadow>)\n", 4),
            ("if(UNIX)\n  add_compile_options(-Werror=shadow)\nendif()\n", 5),
        ):
            with self.subTest(options=options):
                self.assertEqual(self.built(options), (2, f"not known in CI: -Wshadow (gcc): {why % line}\n"))

    def test_which_targets_a_flag_reaches_is_the_local_build_s_to_say(self) -> None:
        found = self.built("target_compile_options(app PRIVATE -Werror=shadow)\n")
        self.assertEqual(found, (0, "held in CI: -Wshadow (gcc)\n"))

    def test_a_flag_that_is_not_resolved_may_be_the_one(self) -> None:
        status, out = self.built("add_compile_options(${EXTRA})\n")
        self.assertEqual(status, 2)
        self.assertRegex(out, r"^not known in CI: -Wshadow \(gcc\): \$\{EXTRA\} \(CMakeLists.txt:4\) is not resolved")

    def test_a_flag_that_is_not_resolved_may_undo_an_exemption_or_make_one(self) -> None:
        for flags in ("-Werror -Wno-error=shadow ${EXTRA}", "-Werror ${EXTRA}"):
            with self.subTest(flags=flags):
                status, out = self.built(f"add_compile_options({flags})\n")
                self.assertEqual(status, 2)
                self.assertRegex(
                    out, r"^not known in CI: -Wshadow \(gcc\): \$\{EXTRA\} \(CMakeLists.txt:4\) is not resolved"
                )

    def test_one_that_slipped_somewhere_is_not_also_listed_as_not_known(self) -> None:
        jobs = _jobs(
            build="cmake -B b -DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++ -DCMAKE_CXX_FLAGS=-Werror=shadow"
        )
        self.check("", jobs)
        cmake = "cmake_minimum_required(VERSION 3.20)\nproject(p C CXX)\nadd_executable(app a.cpp b.c)\n"
        self.write({"CMakeLists.txt": cmake, "b.c": "int g(void) { return 0; }\n"})
        status, out, _ = self.run_it("check", "--ci")
        self.assertEqual((status, out), (1, f"{HELD}SLIPPED in CI: -Wshadow is not an error in CI's gcc builds of C\n"))

    def test_a_flag_in_another_compiler_s_spelling_is_resolved(self) -> None:
        found = self.built("add_compile_options(/W4)\n")
        self.assertEqual(found, (1, "SLIPPED in CI: -Wshadow is not an error in CI's gcc builds of C++\n"))

    def test_an_exemption_that_may_not_reach_a_build_is_not_known(self) -> None:
        why = "-Wno-error=shadow is set (CMakeLists.txt:%d): whether a build has it is not known"
        for options, line in (
            ('option(LAX "l" OFF)\nif(LAX)\n  add_compile_options(-Wno-error=shadow)\nendif()\n', 7),
            ("add_compile_options($<$<CONFIG:Debug>:-Wno-error=shadow>)\n", 5),
            ("if(APPLE)\n  add_compile_options(-Wno-error=shadow)\nendif()\n", 6),
            ("target_compile_options(app PRIVATE -Wno-error=shadow)\n", 5),
        ):
            with self.subTest(options=options):
                found = self.built(f"add_compile_options(-Werror)\n{options}")
                self.assertEqual(found, (2, f"not known in CI: -Wshadow (gcc): {why % line}\n"))

    def test_an_exemption_below_the_top_build_file_is_not_known_to_reach_a_build(self) -> None:
        self.write(
            {"lib/CMakeLists.txt": "add_compile_options(-Wno-error=shadow)\nadd_library(v v.cpp)\n", "lib/v.cpp": ""}
        )
        found = self.built("add_compile_options(-Werror)\nadd_subdirectory(lib)\n")
        why = "-Wno-error=shadow is set (lib/CMakeLists.txt:1): whether a build has it is not known"
        self.assertEqual(found, (2, f"not known in CI: -Wshadow (gcc): {why}\n"))

    def test_an_exemption_whose_reach_is_not_worked_out_is_not_known(self) -> None:
        self.check("", _jobs(build="make CXX=g++"))
        (self.root / "CMakeLists.txt").unlink()
        self.write({"Makefile": "CXXFLAGS += -Werror -Wno-error=shadow\napp: a.cpp\n\t$(CXX) $(CXXFLAGS) a.cpp\n"})
        status, out, _ = self.run_it("check", "--ci")
        why = "-Wno-error=shadow is set (Makefile): whether a build has it is not known"
        self.assertEqual((status, out), (2, f"{HELD}not known in CI: -Wshadow (gcc): {why}\n"))

    def test_a_flag_for_another_language_is_not_this_one_s(self) -> None:
        found = self.built('set(CMAKE_C_FLAGS "-Wno-error=shadow")\ntarget_compile_options(app PRIVATE -Werror)\n')
        self.assertEqual(found, (0, "held in CI: -Wshadow (gcc)\n"))

    def test_what_emptyproof_did_not_read_may_set_any_flag(self) -> None:
        toolchain = _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++ -DCMAKE_TOOLCHAIN_FILE=tc.cmake")
        why = f"the toolchain file of `cmake` ({WORKFLOW}:6): it is not read: it may set any flag"
        for options in ("", "add_compile_options(-Werror)\n"):
            with self.subTest(options=options):
                found = self.built(options, toolchain)
                self.assertEqual(found, (2, f"not known in CI: -Wshadow (gcc): {why}\n"))

    def test_a_ci_whose_jobs_build_nothing_has_no_answer(self) -> None:
        found = self.built("", _jobs(lint="pip install codespell && codespell"))
        self.assertEqual(found, (2, "not known in CI: -Wshadow (gcc): no CI job is seen to build\n"))

    def test_a_job_whose_commands_are_not_read_may_build(self) -> None:
        why = f"the script ci/run.sh ({WORKFLOW}:6): it is not in the repository"
        status, out = self.built("", _jobs(build="bash ci/run.sh"))
        self.assertEqual((status, out.partition(": a step")[0]), (2, f"not known in CI: -Wshadow (gcc): {why}"))

    def test_what_emptyproof_cannot_use_is_no_answer(self) -> None:
        self.check("-Werror", _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"))
        self.write({".emptyproof.toml": "checks = 3\n"})
        status, out, err = self.run_it("check", "--ci")
        self.assertEqual((status, out), (2, HELD))
        self.assertTrue(err.startswith("one-more-warning: emptyproof: "), err)

    def test_a_project_with_no_ci_has_no_answer(self) -> None:
        self.check("-Wall", "")
        (self.root / WORKFLOW).unlink()
        status, out, _ = self.run_it("check", "--ci")
        self.assertEqual((status, out), (2, f"{HELD}not known in CI: -Wshadow (gcc): no CI job is seen to build\n"))

    def test_apple_s_clang_is_clang(self) -> None:
        mac = "  mac:\n    runs-on: macos-latest\n    steps:\n      - run: cmake -B b\n"
        status, out = self.built(
            "", _jobs(linux="cmake -B b -DCMAKE_CXX_COMPILER=clang++ -DCMAKE_CXX_FLAGS=-Werror") + mac, "clang"
        )
        # A warning climbed on Clang is asked of Apple's Clang too, which the Linux job's flag is not seen to reach.
        why = "-Werror is found in CI, not in a job that builds with appleclang alone"
        self.assertEqual(
            (status, out.partition(": whether")[0].splitlines()[-1]), (2, f"not known in CI: -Wshadow (clang): {why}")
        )

    def test_a_slip_names_emptyproof_s_compiler(self) -> None:
        mac = "on: push\njobs:\n  mac:\n    runs-on: macos-latest\n    steps:\n      - run: cmake -B b\n"
        status, out = self.built("", mac, "clang")
        self.assertEqual(status, 1)
        self.assertTrue(out.endswith("SLIPPED in CI: -Wshadow is not an error in CI's appleclang builds of C++\n"), out)

    def test_a_slip_is_named_for_its_language_and_only_c_and_c_plus_plus_are_asked(self) -> None:
        cmake = "cmake_minimum_required(VERSION 3.20)\nproject(p C CXX Fortran)\nadd_executable(app a.cpp b.c c.f90)\n"
        flags = 'set(CMAKE_CXX_FLAGS "-Werror")\n'
        compilers = "-DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++ -DCMAKE_Fortran_COMPILER=gfortran"
        self.check("", _jobs(build=f"cmake -B b {compilers}"))
        self.write({"CMakeLists.txt": cmake + flags, "b.c": "int g(void) { return 0; }\n", "c.f90": "end\n"})
        status, out, _ = self.run_it("check", "--ci")
        self.assertEqual((status, out), (1, f"{HELD}SLIPPED in CI: -Wshadow is not an error in CI's gcc builds of C\n"))

    def test_what_is_found_of_ci_is_said_and_counts_only_when_asked(self) -> None:
        slipped = "SLIPPED in CI: -Wshadow is not an error in CI's gcc builds of C++\n"
        for workflow, said, counted in (
            (_jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"), slipped, 1),
            (
                _jobs(lint="pip install codespell && codespell"),
                "not known in CI: -Wshadow (gcc): no CI job is seen to build\n",
                2,
            ),
        ):
            with self.subTest(workflow=workflow):
                self.check("-Wall", workflow)
                self.assertEqual(self.run_it("check"), (0, HELD + said + NOT_COUNTED, ""))
                self.assertEqual(self.run_it("check", "--ci")[0], counted)

    def test_what_emptyproof_cannot_use_is_said_when_ci_does_not_count(self) -> None:
        self.check("-Werror", _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"))
        self.write({".emptyproof.toml": "checks = 3\n"})
        status, out, err = self.run_it("check")
        self.assertEqual((status, err), (0, ""))
        self.assertTrue(out.startswith(f"{HELD}not known in CI: emptyproof: "), out)
        self.assertTrue(out.endswith(NOT_COUNTED), out)

    def test_ci_cannot_both_count_and_not_be_read(self) -> None:
        self.check("-Werror", _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"))
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(io.StringIO()):
            self.run_it("check", "--ci", "--local")
        self.assertEqual(raised.exception.code, 2)

    def test_a_flag_for_the_one_warning_beside_its_exemption_is_not_known(self) -> None:
        options = "add_compile_options(-Werror -Wno-error=shadow)\ntarget_compile_options(app PRIVATE -Werror=shadow)\n"
        why = "-Wno-error=shadow is set (CMakeLists.txt:4), and -Werror=shadow too: which a build takes is not known"
        self.assertEqual(self.built(options), (2, f"not known in CI: -Wshadow (gcc): {why}\n"))

    def test_the_first_reason_is_the_one_given(self) -> None:
        jobs = _jobs(
            c="cmake -B b -DCMAKE_C_COMPILER=gcc -DCMAKE_C_FLAGS=-Werror=shadow",
            cxx="cmake -B b -DCMAKE_CXX_COMPILER=g++ -DCMAKE_CXX_FLAGS=-Werror=shadow",
        )
        self.check("", jobs)
        cmake = "cmake_minimum_required(VERSION 3.20)\nproject(p C CXX)\nadd_executable(app a.cpp b.c)\n"
        self.write({"CMakeLists.txt": cmake, "b.c": "int g(void) { return 0; }\n"})
        status, out, _ = self.run_it("check", "--ci")
        why = f"-Werror=shadow is set ({WORKFLOW}:6): whether every build has it is not known"
        self.assertEqual((status, out), (2, f"{HELD}not known in CI: -Wshadow (gcc): {why}\n"))

    def test_the_local_build_alone_is_checked_when_asked(self) -> None:
        found = self.check("", _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"), "gcc", "--local")
        self.assertEqual(found, (0, HELD, ""))

    def test_a_slip_in_the_local_build_is_still_one(self) -> None:
        self.check("-Werror", _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"))
        self.commands([GXX, "../a.cpp"])
        status, out, _ = self.run_it("check")
        self.assertEqual(
            (status, out.splitlines()[0][:26], out.splitlines()[-1]),
            (1, "SLIPPED: -Wshadow is off i", "held in CI: -Wshadow (gcc)"),
        )

    def test_nothing_is_said_of_counting_where_ci_s_builds_hold_it_or_count(self) -> None:
        self.check("-Werror", _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"))
        self.assertEqual(self.run_it("check"), (0, f"{HELD}held in CI: -Wshadow (gcc)\n", ""))
        self.check("-Wall", _jobs(build="cmake -B b -DCMAKE_CXX_COMPILER=g++"))
        self.assertEqual(
            self.run_it("check", "--ci")[:2],
            (1, f"{HELD}SLIPPED in CI: -Wshadow is not an error in CI's gcc builds of C++\n"),
        )

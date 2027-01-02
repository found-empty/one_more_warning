"""Hold the line in CI: whether CI's builds make each climbed warning an error, as emptyproof reads the project's
build files and CI (its API's warning settings and warnings-as-errors views)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from emptyproof import api
from emptyproof.api import CompilerErrors, WarningSetting

from one_more_warning.state import Climbed, State

# The languages whose builds take the warnings.
LANGUAGES = ("C", "C++")
# emptyproof's names for the compilers of each kind a warning is climbed on: Apple's Clang is Clang here.
KINDS = {"gcc": ("gcc",), "clang": ("clang", "appleclang")}
YES = "yes"


@dataclass(frozen=True, slots=True)
class CiSlip:
    """A climbed warning that CI's builds of one language with one compiler do not make an error."""

    climbed: Climbed
    compiler: str
    language: str
    # "not an error", or "kept from being an error by -Wno-error=…".
    problem: str


@dataclass(frozen=True, slots=True)
class CiHeld:
    held: tuple[Climbed, ...]
    slips: tuple[CiSlip, ...]
    # Those emptyproof cannot tell of, each with why.
    unknown: tuple[tuple[Climbed, str], ...]


# What is found where CI's builds are not read, and what counts where they do not.
NOTHING = CiHeld((), (), ())


class CiError(Exception):
    """emptyproof cannot read the project as asked."""


@dataclass(frozen=True, slots=True)
class Read:
    """What emptyproof reads of the project: whether a CI job builds, each compiler's answer, each warning flag
    where it is set, and what was not read that may set a flag."""

    builds: bool
    errors: tuple[CompilerErrors, ...]
    settings: tuple[WarningSetting, ...]
    incomplete: tuple[str, ...]


def read(project: Path) -> Read:
    try:
        analysis = api.analyse(project)
    except api.UsageError as error:
        raise CiError(f"emptyproof: {error}") from error
    errors = api.warnings_as_errors(analysis)
    return Read(
        # A job listed with no compiler (its runner's is one) and nothing unread runs no build.
        any(job.compilers or job.unread for job in api.ci_compilers(analysis).jobs),
        errors.compilers,
        api.warning_settings(analysis).settings,
        tuple(f"{each.subject} ({each.path}:{each.line}): {each.reason}" for each in errors.incomplete),
    )


def hold(state: State, found: Read) -> CiHeld:
    """What each of the climbed warnings is in CI's builds with the compiler it was climbed on."""
    held, slips, unknown = [], [], []
    for climbed in state.climbed:
        slipped, doubts = _asked(climbed, found)
        slips += slipped
        if not slipped and doubts:
            unknown.append((climbed, doubts[0]))
        elif not slipped:
            held.append(climbed)
    return CiHeld(tuple(held), tuple(slips), tuple(unknown))


def _asked(climbed: Climbed, found: Read) -> tuple[list[CiSlip], list[str]]:
    """Where the warning has slipped in CI's builds with its compiler, and why others of them are not known."""
    if not found.builds:
        return [], ["no CI job is seen to build"]
    slipped, doubts = [], []
    asked = [each for each in found.errors if each.compiler in KINDS[climbed.compiler] and each.language in LANGUAGES]
    for answer in asked:
        problem, known = _problem(climbed, answer, tuple(_applying(found.settings, answer)), found.incomplete)
        if problem and known:
            slipped.append(CiSlip(climbed, str(answer.compiler), answer.language, problem))
        elif problem:
            doubts.append(problem)
    if not asked:
        doubts.append(f"CI is not seen to build with {climbed.compiler}")
    return slipped, doubts


def _problem(
    climbed: Climbed, answer: CompilerErrors, applying: tuple[WarningSetting, ...], incomplete: tuple[str, ...]
) -> tuple[str, bool]:
    """Why the warning is not held in the builds `answer` is of ("" when it is), and whether that is known.
    `applying` are the settings that may apply to those builds; `incomplete` is what was not read."""
    name = climbed.warning.removeprefix("-W")
    # One that is not resolved may be any flag: the warning's own, or the one that undoes it.
    for each in applying:
        if not each.flag.startswith(("-", "/")):
            return f"{each.flag} ({_place(each)}) is not resolved: it may be any flag", False
    own = [each for each in applying if each.flag == f"-Werror={name}"]
    exempt = _exempt(name, applying, bool(own))
    if exempt:
        return exempt
    if incomplete:
        return incomplete[0], False
    # Which targets a flag for the one warning reaches, the local build says.
    if answer.enforced == YES or any(_every_build(each) for each in own):
        return "", True  # pragma: no mutate (with no problem, nothing is known or not)
    if own:
        return f"{_set(own[0])}: whether every build has it is not known", False
    return (answer.unread[0], False) if answer.unread else ("not an error", True)


def _exempt(name: str, applying: tuple[WarningSetting, ...], again: bool) -> tuple[str, bool] | None:
    """The problem a `-Wno-error=` for the warning makes, if one may apply. `again` says a `-Werror=` for it may
    too: the later of the two is the one a build takes."""
    exempting = [each for each in applying if each.flag == f"-Wno-error={name}"]
    if not exempting:
        return None
    if again:
        return f"{_set(exempting[0])}, and -Werror={name} too: which a build takes is not known", False
    if any(_every_build(each) and _every_target(each) for each in exempting):
        return f"kept from being an error by -Wno-error={name}", True
    return f"{_set(exempting[0])}: whether a build has it is not known", False


def _set(setting: WarningSetting) -> str:
    return f"{setting.flag} is set ({_place(setting)})"


def _place(setting: WarningSetting) -> str:
    """Where it is set; a Makefile's has no line."""
    return f"{setting.path}:{setting.line}" if setting.line else setting.path


def _applying(settings: tuple[WarningSetting, ...], answer: CompilerErrors) -> Iterator[WarningSetting]:
    """The settings that may apply to the builds `answer` is of."""
    for each in settings:
        if (not each.compilers or answer.compiler in each.compilers) and (
            not each.languages or answer.language in each.languages
        ):
            yield each


def _every_build(setting: WarningSetting) -> bool:
    """Whether a build file sets it behind no switch, on every platform and in every configuration, with nothing of
    it unread."""
    limits = (setting.requires, setting.unread, setting.platforms, setting.configurations)
    return setting.source == "build-file" and not any(limits)


def _every_target(setting: WarningSetting) -> bool:
    """Whether the top build file sets it for every target."""
    return setting.target is None and "/" not in setting.path

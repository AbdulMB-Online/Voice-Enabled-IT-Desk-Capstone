"""`--part 2/3`: the worlds and the chaos runs shared out among jobs that run side by side."""

import argparse
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from harness import __main__ as command
from harness.chaos import DEPENDENCIES
from harness.evals import WORLDS
from harness.parts import Part, part, share


def chosen_by(monkeypatch: pytest.MonkeyPatch, run: str, argument: str, parts: int) -> list[str]:
    """What every part of a command together asks to be run, in the order asked."""
    asked: list[str] = []

    def keep(*_: Any, **named: Any) -> bool:
        asked.extend(named[argument])
        return True

    monkeypatch.setattr(command, run, keep)
    for number in range(1, parts + 1):
        command.main([run.removeprefix("run_"), "--part", f"{number}/{parts}"])
    return asked


@pytest.fixture
def nothing_is_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """A command that is wrongly let through ends at once, and does not work the build set."""
    monkeypatch.setattr(command, "run_evals", lambda *_, **__: True)
    monkeypatch.setattr(command, "run_chaos", lambda *_, **__: True)


@given(items=st.lists(st.integers()), of=st.integers(min_value=1, max_value=9))
def test_share_parts_together_hold_every_item_once(items: list[int], of: int) -> None:
    shared = [item for number in range(1, of + 1) for item in share(items, Part(number, of))]

    assert sorted(shared) == sorted(items)


def test_part_reads_its_number_and_how_many_there_are() -> None:
    assert part("2/3") == Part(number=2, of=3)


@pytest.mark.parametrize("text", ["0/3", "4/3", "2/0", "-1/3", "2", "2/", "a/b", "1/2/3", ""])
def test_part_that_is_not_one_of_the_parts_is_refused(text: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        part(text)


@pytest.mark.parametrize("parts", [1, 2, 3, 4])
def test_evals_parts_together_work_every_changed_world_once(
    parts: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = chosen_by(monkeypatch, "run_evals", "chosen", parts)

    assert sorted(asked) == sorted(world.name for world in WORLDS[1:])


@pytest.mark.parametrize("parts", [1, 2, 3])
def test_chaos_parts_together_break_every_dependency_but_the_database_once(
    parts: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = chosen_by(monkeypatch, "run_chaos", "dependencies", parts)

    assert sorted(asked) == sorted(set(DEPENDENCIES) - {"database"})


@pytest.mark.parametrize(
    "arguments",
    [
        ["evals", "--part", "1/3", "--world", "digits"],
        ["chaos", "--part", "1/2", "--dependency", "critic"],
    ],
)
def test_part_with_something_named_as_well_is_refused(
    arguments: list[str], nothing_is_run: None
) -> None:
    with pytest.raises(SystemExit):
        command.main(arguments)


@pytest.mark.parametrize(
    "arguments",
    [
        ["evals", "--part", f"{len(WORLDS)}/{len(WORLDS)}"],
        ["chaos", "--part", f"{len(DEPENDENCIES)}/{len(DEPENDENCIES)}"],
    ],
)
def test_part_with_nothing_in_it_is_refused_instead_of_running_everything(
    arguments: list[str], nothing_is_run: None
) -> None:
    with pytest.raises(SystemExit):
        command.main(arguments)

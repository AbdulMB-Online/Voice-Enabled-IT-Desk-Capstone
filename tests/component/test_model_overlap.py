"""The next model starts while a slow one is still going, and the first answer that fits is used.

Six seconds for both models, and the second starts after three.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

import pytest
from support.models import NO, YES, Bench, Verdict
from support.timing import LoopTimer
from support.virtual_time import run

from deskagent.adapters.llm.provider import (
    Misconfigured,
    ModelTimedOut,
    ModelUnreachable,
    ReplyUnusable,
    SafetyBlocked,
)
from deskagent.ports import ModelBlocked, ModelUnavailable, PortError, ReplyDidNotFit

APPROVED, REFUSED = Verdict(approved=True), Verdict(approved=False)
Script = Sequence[str | Exception | float]


@dataclass(frozen=True)
class Asked:
    """What came of one request."""

    answer: Verdict | type[PortError]
    seconds: float
    asked: list[int]
    stopped: list[int]
    skipped: list[tuple[str, str]]


def asked(first: Script, second: Script, *, attempts: int = 1) -> Asked:
    async def work() -> Asked:
        bench = Bench(first, second, attempts=attempts, next_after=3, timer=LoopTimer())
        began = asyncio.get_running_loop().time()
        answer: Verdict | type[PortError]
        try:
            answer = await bench.ask()
        except PortError as error:
            answer = type(error)
        return Asked(
            answer=answer,
            seconds=asyncio.get_running_loop().time() - began,
            asked=bench.asked(),
            stopped=[provider.stopped for provider in bench.providers],
            skipped=await bench.skipped(),
        )

    return run(work())


def test_overlap_first_model_in_good_time_is_the_only_one_asked() -> None:
    assert asked((2.0, YES), (NO,)).asked == [1, 0]


def test_overlap_first_no_is_final() -> None:
    result = asked((2.0, NO), (YES,))

    assert (result.answer, result.asked) == (REFUSED, [1, 0])


def test_overlap_slow_first_model_is_still_used_if_it_answers_first() -> None:
    result = asked((4.0, YES), (2.0, NO))

    assert (result.answer, result.seconds, result.asked) == (APPROVED, 4.0, [1, 1])


def test_overlap_second_model_answers_for_a_first_that_is_slower_still() -> None:
    result = asked((5.5, YES), (1.0, NO))

    assert (result.answer, result.seconds) == (REFUSED, 4.0)


def test_overlap_model_that_was_overtaken_is_stopped() -> None:
    assert asked((5.5, YES), (1.0, NO)).stopped == [1, 0]


def test_overlap_second_model_is_stopped_once_the_first_answers() -> None:
    assert asked((4.0, YES), (2.0, NO)).stopped == [0, 1]


def test_overlap_trace_says_the_first_model_was_overtaken() -> None:
    assert asked((5.5, YES), (1.0, NO)).skipped == [("first", "overtaken")]


def test_overlap_trace_passes_over_nobody_when_the_first_model_answers() -> None:
    """The dashboard counts an answer with a model passed over as one from a backup."""
    assert asked((4.0, YES), (0.5, Misconfigured())).skipped == []


def test_overlap_second_model_starts_at_once_when_the_first_fails() -> None:
    result = asked((1.0, ModelUnreachable()), (0.5, YES))

    assert (result.answer, result.seconds, result.skipped) == (
        APPROVED,
        1.5,
        [("first", "unreachable")],
    )


def test_overlap_first_model_failing_late_leaves_the_second_going() -> None:
    result = asked((4.0, ReplyUnusable()), (2.0, YES))

    assert (result.answer, result.seconds, result.asked) == (APPROVED, 5.0, [1, 1])


def test_overlap_second_model_failing_leaves_the_first_going() -> None:
    result = asked((5.0, YES), (1.0, ModelUnreachable()))

    assert (result.answer, result.seconds) == (APPROVED, 5.0)


def test_overlap_first_model_that_is_tried_again_does_not_hold_the_second_back() -> None:
    result = asked((2.5, ModelUnreachable(), 9.0, YES), (1.0, NO), attempts=2)

    assert (result.answer, result.seconds) == (REFUSED, 4.0)


def test_overlap_ends_at_the_deadline_when_neither_answers() -> None:
    result = asked((9.0, YES), (9.0, YES))

    assert (result.answer, result.seconds) == (ModelUnavailable, 6.0)


def test_overlap_two_answers_that_do_not_fit_say_so() -> None:
    assert asked((1.0, "{}"), (1.0, "{}")).answer is ReplyDidNotFit


def test_overlap_safety_block_asks_no_other_model() -> None:
    result = asked((1.0, SafetyBlocked()), (YES,))

    assert (result.answer, result.asked) == (ModelBlocked, [1, 0])


@pytest.mark.parametrize(
    ("first", "second"),
    [((4.0, SafetyBlocked()), (2.0, YES)), ((5.0, YES), (1.0, SafetyBlocked()))],
)
def test_overlap_safety_block_by_either_model_ends_the_request(
    first: Script, second: Script
) -> None:
    result = asked(first, second)

    assert (result.answer, result.seconds, sum(result.stopped)) == (ModelBlocked, 4.0, 1)


def test_overlap_being_overtaken_does_not_count_against_a_model() -> None:
    """Three failures in a row would open its breaker."""

    async def work() -> list[int]:
        bench = Bench((9.0,) * 4, (1.0, YES) * 4, next_after=3, timer=LoopTimer())
        for _ in range(4):
            await bench.ask()
        return bench.asked()

    assert run(work()) == [4, 4]


def test_overlap_call_that_ends_stops_both_models() -> None:
    async def work() -> list[int]:
        bench = Bench((5.5, YES), (5.5, YES), next_after=3, timer=LoopTimer())
        asking = asyncio.ensure_future(bench.ask())
        await asyncio.sleep(4)
        asking.cancel()
        await asyncio.gather(asking, return_exceptions=True)
        return [provider.stopped for provider in bench.providers]

    assert run(work()) == [1, 1]


def test_overlap_timed_out_models_are_each_named() -> None:
    assert asked((1.0, ModelTimedOut()), (1.0, ModelTimedOut())).skipped == [
        ("first", "timed_out"),
        ("second", "timed_out"),
    ]

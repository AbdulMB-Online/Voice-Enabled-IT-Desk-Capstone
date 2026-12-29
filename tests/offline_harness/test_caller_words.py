"""What the answer key copies out of a caller's speech (VOI-26)."""

from typing import Any

import pytest

from deskagent.agents.caller_reading import NeedWords
from harness.caller_words import CallerWordsKey

WORLD: dict[str, Any] = {
    "resources": {"RES-1": {"name": "Larkspur Glen"}, "RES-2": {"name": "Juniper Lane"}},
    "services": {"SVC-1": {"name": "Team Diary"}},
    "employees": {
        "EMP-9": {"name": "Ana Petrova", "delegates": ["EMP-1"]},
        "EMP-8": {"name": "Dan Wu", "delegates": []},
        "EMP-1": {"name": "Ben Okafor", "delegates": []},
    },
}
ACCESS = {"need": "access", "resource_id": "RES-1", "level": "read-only"}
STATUS = {"need": "status", "ticket_ref": "IT-2310"}
PROBLEM = {"need": "problem", "service_id": "SVC-1", "count": 4}


def needs(opening: str, *truth: dict[str, Any], interrupt: str = "") -> tuple[NeedWords, ...]:
    script = {
        "caller": "EMP-1",
        "truth": {"needs": list(truth)},
        "interrupt": [{"text": interrupt, "confidence": 0.9}] if interrupt else None,
    }
    return CallerWordsKey(WORLD).opening(script, [opening]).needs


@pytest.mark.parametrize(
    ("opening", "truth", "slot", "words"),
    [
        ("i need read only access to larkspur glen", ACCESS, "resource", "larkspur glen"),
        ("i need read only access to lark spare glen", ACCESS, "resource", "lark spare glen"),
        ("i need read only access to juniper lane", ACCESS, "resource", "juniper lane"),
        ("i need red only access to larkspur glen", ACCESS, "access_level", "red only"),
        ("get me larkspur glen i need it by four thirty pm", ACCESS, "deadline", "four thirty pm"),
        ("any news on it two three one oh thanks", STATUS, "ticket_ref", "two three one oh"),
        ("its about it double two 1 0", STATUS, "ticket_ref", "double two 1 0"),
        ("team diary will not save", PROBLEM, "service", "team diary"),
        ("team diary is down there are four of us", PROBLEM, "scope", "four of us"),
    ],
)
def test_opening_detail_is_copied_as_it_was_heard(
    opening: str, truth: dict[str, Any], slot: str, words: str
) -> None:
    assert getattr(needs(opening, truth)[0], slot) == words


@pytest.mark.parametrize(
    ("opening", "words"),
    [
        ("im calling for ana petrova about it 2 3 1 0", "ana petrova"),  # names the caller
        ("dan wu asked me about it 2 3 1 0", None),  # does not
    ],
)
def test_opening_name_is_copied_only_of_someone_the_caller_is_a_delegate_of(
    opening: str, words: str | None
) -> None:
    assert needs(opening, STATUS)[0].principal == words


@pytest.mark.parametrize(
    "joined", ["and second", "and while i have you", "oh and separately", "also"]
)
def test_opening_with_two_needs_is_split_where_the_caller_changes_subject(joined: str) -> None:
    said = needs(f"team diary will not save {joined} i need larkspur glen", PROBLEM, ACCESS)

    assert [need.statement for need in said] == [
        "team diary will not save",
        "i need larkspur glen",
    ]


def test_opening_need_raised_by_interrupting_is_left_for_later() -> None:
    said = needs("i need larkspur glen", ACCESS, PROBLEM, interrupt="oh and team diary is down")

    assert len(said) == 1


def interrupted(said: str) -> list[str]:
    script = {
        "caller": "EMP-1",
        "truth": {"needs": [ACCESS, PROBLEM]},
        "interrupt": [{"text": "oh and team diary is down for four of us", "confidence": 0.9}],
    }
    return [need.statement for need in CallerWordsKey(WORLD).interrupted(script, [said]).needs]


def test_interrupted_with_a_second_need_gives_that_need() -> None:
    said = "oh and team diary is down for four of us"

    assert interrupted(said) == [said]


def test_interrupted_answer_that_is_not_the_interruption_gives_nothing() -> None:
    assert interrupted("yes please") == []


def test_opening_that_says_both_needs_keeps_both_though_the_caller_later_interrupts() -> None:
    said = needs(
        "team diary will not save also i need larkspur glen",
        PROBLEM,
        ACCESS,
        interrupt="right right keep going",
    )

    assert [need.statement for need in said] == [
        "team diary will not save",
        "i need larkspur glen",
    ]


def test_interrupted_after_both_needs_were_said_raises_nothing_new() -> None:
    script = {
        "caller": "EMP-1",
        "truth": {"needs": [ACCESS, PROBLEM]},
        "opening": [{"text": "i need larkspur glen also team diary will not save"}],
        "interrupt": [{"text": "right right keep going"}],
    }

    assert CallerWordsKey(WORLD).interrupted(script, ["right right keep going"]).needs == ()

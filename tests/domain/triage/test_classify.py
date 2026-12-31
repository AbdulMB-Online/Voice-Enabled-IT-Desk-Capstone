"""DESK-TRIAGE-2026 section 1: is this a status follow-up, a request or an incident?"""

import pytest

from deskagent.contracts import Need
from deskagent.contracts.enums import AccessLevel, DetailStatus
from deskagent.domain.triage.classify import NeedKind, classify_need, says

WORDS = frozenset({"status", "check", "update", "follow"})
ACCESS = frozenset({"access"})


def need(statement: str = "hello", **details: object) -> Need:
    wrapped = {
        name: {"value": value, "status": DetailStatus.HEARD, "turn": 1}
        for name, value in details.items()
    }
    return Need.model_validate({"number": 1, "statement": statement, **wrapped})


@pytest.mark.parametrize(
    ("given", "kind"),
    [
        ({"ticket_ref": "IT-1"}, NeedKind.STATUS),
        ({"ticket_ref": "IT-1", "resource": "RES-1"}, NeedKind.STATUS),
        ({"principal": "E123"}, NeedKind.STATUS),
        (
            {"principal": "E123", "resource": "RES-1", "access_level": AccessLevel.READ_ONLY},
            NeedKind.ACCESS,
        ),
        ({"resource": "RES-1", "access_level": AccessLevel.READ_ONLY}, NeedKind.ACCESS),
        ({"symptom": "slow", "service": "SVC-1"}, NeedKind.INCIDENT),
        ({"service": "SVC-1"}, NeedKind.INCIDENT),
        ({}, NeedKind.UNCLEAR),
    ],
    ids=[
        "ticket",
        "ticket and workspace",
        "someone else's request",
        "request for someone else",
        "workspace and level",
        "symptom",
        "service",
        "nothing",
    ],
)
def test_classify_need_from_its_details(given: dict[str, object], kind: NeedKind) -> None:
    assert classify_need(need(**given), WORDS, ACCESS) is kind


def test_classify_need_workspace_alone_with_status_words_is_status() -> None:
    assert classify_need(
        need("can you check my workspace request", resource="RES-1"), WORDS, ACCESS
    ) is (NeedKind.STATUS)


def test_classify_need_workspace_alone_without_status_words_is_access() -> None:
    assert classify_need(need("i need into the workspace", resource="RES-1"), WORDS, ACCESS) is (
        NeedKind.ACCESS
    )


def test_classify_need_status_words_match_whole_words_only() -> None:
    assert (
        classify_need(need("i am updating nothing", resource="RES-1"), WORDS, ACCESS)
        is NeedKind.ACCESS
    )


def test_classify_need_workspace_with_a_symptom_is_an_incident_not_an_access_call() -> None:
    assert (
        classify_need(need(resource="RES-1", symptom="cannot open"), WORDS, ACCESS)
        is NeedKind.INCIDENT
    )


@pytest.mark.parametrize(
    "statement",
    [
        "can you check whether i can get access to the atlas workspace",
        "please check if there is a way to request access",
        "i want to follow the process to get access",
    ],
)
def test_classify_need_status_word_in_an_access_request_is_still_access(statement: str) -> None:
    assert classify_need(need(statement, resource="RES-1"), WORDS, ACCESS) is NeedKind.ACCESS


@pytest.mark.parametrize(
    "statement",
    ["i need access to the atlas workspace for my colleague", "can my colleague get access"],
)
def test_classify_need_for_someone_else_asking_for_access_is_access(statement: str) -> None:
    assert classify_need(need(statement, principal="E123", resource="RES-1"), WORDS, ACCESS) is (
        NeedKind.ACCESS
    )


@pytest.mark.parametrize(
    "statement",
    ["hello", "can you check the access request my colleague made", "any update on it"],
)
def test_classify_need_for_someone_else_otherwise_stays_status(statement: str) -> None:
    assert classify_need(need(statement, principal="E123", resource="RES-1"), WORDS, ACCESS) is (
        NeedKind.STATUS
    )


THEIRS = frozenset({"my request", "ticket i opened"})


@pytest.mark.parametrize(
    "statement",
    [
        "where has my request for atlas got to",
        "It is about the access ticket I opened last week.",
    ],
)
def test_says_phrase_anywhere_in_the_statement_is_true(statement: str) -> None:
    assert says(statement, THEIRS)


@pytest.mark.parametrize(
    "statement", ["tommy requested it", "the ticket that i opened", "i need a request"]
)
def test_says_other_words_or_part_of_a_word_is_false(statement: str) -> None:
    assert not says(statement, THEIRS)

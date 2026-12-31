"""DESK-TRIAGE-2026 sections 2 to 6: shared problems, and one only the caller has."""

from datetime import datetime
from typing import Any

import pytest
from support.call_agents import STARTED, detail
from support.critic import (
    CONFIG,
    FIXED,
    HERE,
    NEW_INCIDENT,
    NOT_FIXED,
    OWN_NEED,
    REPORT,
    SHARED_NEED,
    incident,
    laptop,
    need_in,
    review,
    service,
    ticket,
    tried,
)

from deskagent.contracts import (
    Article,
    ComponentId,
    CriticCode,
    IncidentAction,
    ReportAction,
    TicketAction,
)
from deskagent.domain.critic.problems import (
    ProblemRecords,
    applies_to,
    check_new_incident,
    check_own_problem,
    check_report,
    open_on,
)

PARTS = frozenset({ComponentId("CMP-1"), ComponentId("CMP-2")})
OPEN = incident()


def article(**changes: object) -> Article:
    held = {
        "kb_id": "KB-1",
        "title": "Saving",
        "service_id": "SVC-1",
        "status": "current",
        "text": "Applies to: laptops on the Harbor image.\nSteps:\n1. Sign out.",
    }
    return Article.model_validate({**held, **changes})


# An open incident


@pytest.mark.parametrize(
    ("changes", "found"),
    [
        ({}, True),
        ({"component_id": "CMP-1"}, True),
        ({"component_id": "CMP-9"}, False),
        ({"component_id": None}, False),
        ({"sites": ["SITE-2"]}, False),
        ({"opened_at": "2026-09-03T13:05"}, False),
        ({"resolved_at": "2026-09-03T12:00"}, False),
        ({"resolved_at": "2026-09-04T12:00", "status": "resolved"}, True),
    ],
)
def test_open_on_the_parts_at_the_site_when_the_call_started(
    changes: dict[str, object], found: bool
) -> None:
    held = incident(**changes)

    assert open_on([held], PARTS, STARTED, "SITE-1") == ((held,) if found else ())


def test_open_on_any_site_when_none_is_given() -> None:
    held = incident(sites=["SITE-2"])

    assert open_on([held], PARTS, STARTED) == (held,)


def test_open_on_uses_the_time_of_the_call_and_not_the_status_now() -> None:
    assert open_on([OPEN], PARTS, datetime(2026, 9, 3, 7, 0), "SITE-1") == ()


# A new incident


def new_incident_codes(
    action: dict[str, Any] | None = None,
    need: dict[str, Any] | None = None,
    opened_here: tuple[Any, ...] = (),
    location: object = HERE,
) -> tuple[CriticCode, ...]:
    asked = review(
        {**NEW_INCIDENT, **(action or {})}, {**SHARED_NEED, **(need or {})}, location=location
    )
    write = asked.proposal.action
    assert isinstance(write, IncidentAction)
    return check_new_incident(write, need_in(asked), asked.facts, opened_here)


def test_new_incident_that_follows_the_policy_passes() -> None:
    assert new_incident_codes() == ()


@pytest.mark.parametrize(
    ("action", "need", "code"),
    [
        ({"service_id": "SVC-2"}, {}, CriticCode.WRONG_TARGET),
        ({"site_id": "SITE-2"}, {}, CriticCode.WRONG_FIELDS),
        ({"affected_count": 4}, {}, CriticCode.WRONG_FIELDS),
        ({}, {"scope": detail(3, "keyed")}, CriticCode.WRONG_FIELDS),
        ({"affected_count": 1}, {"scope": detail(1)}, CriticCode.POLICY_MISMATCH),
    ],
    ids=["service", "site", "count", "count-not-read-back", "not-shared"],
)
def test_new_incident_with_a_wrong_field_is_refused(
    action: dict[str, Any], need: dict[str, Any], code: CriticCode
) -> None:
    assert new_incident_codes(action, need) == (code,)


def test_new_incident_with_no_known_place_is_refused() -> None:
    assert new_incident_codes(location=None) == (CriticCode.WRONG_FIELDS,)


@pytest.mark.parametrize(
    ("changes", "codes"),
    [
        ({}, (CriticCode.POLICY_MISMATCH,)),
        ({"service_id": "SVC-2"}, ()),
        ({"sites": ["SITE-2"]}, ()),
        ({"resolved_at": "2026-09-03T12:00"}, ()),
    ],
)
def test_new_incident_beside_one_the_desk_opened(
    changes: dict[str, object], codes: tuple[CriticCode, ...]
) -> None:
    held = incident(**{"component_id": None, "service_id": "SVC-1", **changes})

    assert new_incident_codes(opened_here=(held,)) == codes


# A report


def report_codes(
    action: dict[str, Any] | None = None,
    need: dict[str, Any] | None = None,
    qualifying: tuple[Any, ...] = (OPEN,),
) -> tuple[CriticCode, ...]:
    asked = review({**REPORT, **(action or {})}, {**SHARED_NEED, **(need or {})})
    write = asked.proposal.action
    assert isinstance(write, ReportAction)
    return check_report(write, need_in(asked), asked.facts, qualifying)


def test_report_that_follows_the_policy_passes() -> None:
    assert report_codes() == ()


@pytest.mark.parametrize(
    ("action", "code"),
    [
        ({"incident_ref": "INC-9"}, CriticCode.WRONG_TARGET),
        ({"site_id": "SITE-2"}, CriticCode.WRONG_FIELDS),
        ({"site_id": None}, CriticCode.WRONG_FIELDS),
        ({"affected_count": 2}, CriticCode.WRONG_FIELDS),
    ],
)
def test_report_with_a_wrong_field_is_refused(action: dict[str, Any], code: CriticCode) -> None:
    assert report_codes(action) == (code,)


def test_report_with_no_known_place_is_refused() -> None:
    asked = review({**REPORT, "site_id": None}, SHARED_NEED, location=None)
    write = asked.proposal.action
    assert isinstance(write, ReportAction)

    assert check_report(write, need_in(asked), asked.facts, (OPEN,)) == (CriticCode.WRONG_FIELDS,)


def test_report_with_no_service_agreed_is_refused() -> None:
    assert report_codes(need={"service": detail("SVC-1", "heard")}) == (
        CriticCode.MISSING_EVIDENCE,
    )


# A problem only the caller has


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Applies to: laptops on the Harbor image.", True),
        ("Applies to: laptops on the Classic image.", False),
        ("Applies to: laptops on the Harbor image, models Vale 14 and Vale 15 only.", True),
        ("Applies to: laptops on the Harbor image, models Vale 140 only.", False),
        ("Applies to: all laptops.", True),
        ("Applies to: laptops except those on the Harbor image.", False),
        ("Applies to: laptops not on the Harbor image.", False),
        ("Steps: 1. Sign out.", False),
        ("Applies to: laptops, model Vale 14.", True),
        ("Applies to: laptops, model VALE 14.", True),
        ("Applies to: laptops, models Vale 13, Vale 14 or Vale 15.", True),
        ("Applies to: Vale 15 laptops only.", False),
        ("Applies to: Vale 14 laptops only.", False),
        ("Applies to: laptops.", False),
        ("Applies to: laptops bought before 2024.", False),
        ("Applies to: all laptops with a docking station.", False),
        ("Applies to: laptops on the Harbor image with a docking station.", False),
        ("Applies to: laptops on the Harbor image, models Vale 14 only, bought in 2024.", False),
        ("Applies to: laptops on the Harbor image, models newer than Vale 13 and Vale 14.", False),
        ("Applies to: laptops on the Harbor or Classic image.", False),
        ("Applies to: laptops on the Harbor image\nwith a docking station.", False),
        ("Applies to: all laptops.\nApplies to: laptops on the Classic image.", False),
        ("Applies to: laptops on the Harbor build.", True),
        ("Applies to: laptops already moved to the Harbor build.", True),
        ("Applies to: laptops already moved to the Classic build.", False),
        ("Applies to: laptops still on the Harbor build.", True),
        ("Applies to: laptops still on the Classic build.", False),
        ("Applies to: laptops not yet moved to the Harbor build.", False),
        ("Applies to: laptops moved off the Harbor build.", False),
    ],
)
def test_applies_to_a_laptop(line: str, expected: bool) -> None:
    assert applies_to(f"{line}\n1. Restart.", laptop()) is expected


def own_codes(
    action: dict[str, Any], need: dict[str, Any] | None = None, **held: Any
) -> tuple[CriticCode, ...]:
    results = held.pop("results", ("still_failing", "fixed"))
    steps = held.pop("steps", tried(*results))
    asked = review(action, {**OWN_NEED, **(need or {})}, steps=steps)
    write = asked.proposal.action
    assert isinstance(write, TicketAction)
    records = ProblemRecords(
        **{
            "service": service(),
            "article": article(),
            "devices": (laptop(),),
            "tickets": (),
            **held,
        }
    )
    return check_own_problem(write, need_in(asked), asked.steps, records, CONFIG)


OTHER_LAPTOP = (laptop(), laptop("Classic", "Ridge 13", "DEV-2"))


@pytest.mark.parametrize(
    ("said", "codes"),
    [
        ("the vale 14", ()),
        (None, (CriticCode.MISSING_EVIDENCE,)),
        ("not the vale 14", (CriticCode.MISSING_EVIDENCE,)),
        ("the ridge 13", (CriticCode.POLICY_MISMATCH,)),
    ],
)
def test_own_problem_on_two_laptops_goes_by_the_callers_words(
    said: str | None, codes: tuple[CriticCode, ...]
) -> None:
    assert own_codes(FIXED, devices=OTHER_LAPTOP, said=said) == codes


NOTHING_WORKED = ("still_failing", "still_failing")


def test_own_problem_that_was_fixed_passes() -> None:
    assert own_codes(FIXED) == ()


def test_own_problem_that_was_not_fixed_passes() -> None:
    assert own_codes(NOT_FIXED, results=NOTHING_WORKED) == ()


@pytest.mark.parametrize(
    "results", [("could_not_try",), ("still_failing", "could_not_try")], ids=["first", "later"]
)
def test_own_problem_with_a_step_that_could_not_be_tried_passes(results: tuple[str, ...]) -> None:
    assert own_codes(NOT_FIXED, results=results) == ()


def test_own_problem_goes_by_the_last_result_of_a_step() -> None:
    """The first step seemed to fix it, did not, and the second one did."""
    corrected = tried("fixed") + tried("still_failing", "fixed")

    assert own_codes(FIXED, steps=corrected) == ()


def test_own_problem_that_came_back_is_not_solved() -> None:
    corrected = tried("fixed") + tried("still_failing")

    assert own_codes(FIXED, steps=corrected) == (CriticCode.MISSING_EVIDENCE,)


def test_own_problem_with_no_article_passes() -> None:
    assert own_codes({**NOT_FIXED, "article_id": None}, results=(), article=None) == ()


@pytest.mark.parametrize(
    ("action", "code"),
    [
        ({"subject_id": "SVC-2"}, CriticCode.WRONG_TARGET),
        ({"assignee_group": "GRP-PLATFORM"}, CriticCode.WRONG_FIELDS),
        ({"article_id": None}, CriticCode.WRONG_FIELDS),
        ({"deadline": "16:30"}, CriticCode.WRONG_FIELDS),
    ],
)
def test_own_problem_with_a_wrong_field_is_refused(
    action: dict[str, Any], code: CriticCode
) -> None:
    held = {"article": None} if action.get("article_id", "") is None else {}

    assert own_codes({**FIXED, **action}, **held) == (code,)


@pytest.mark.parametrize(
    ("need", "code"),
    [
        ({"scope": detail(2)}, CriticCode.POLICY_MISMATCH),
        ({"scope": None}, CriticCode.MISSING_EVIDENCE),
    ],
    ids=["shared", "nobody-asked"],
)
def test_own_problem_must_be_the_callers_alone(need: dict[str, Any], code: CriticCode) -> None:
    assert own_codes(FIXED, need) == (code,)


@pytest.mark.parametrize(
    ("action", "results"),
    [
        (FIXED, NOTHING_WORKED),
        (FIXED, ()),
        (NOT_FIXED, ("still_failing", "fixed")),
        (NOT_FIXED, ("still_failing", "no_answer")),
        (FIXED, ("could_not_try",)),
        (NOT_FIXED, ("could_not_try", "still_failing")),
        (NOT_FIXED, ()),
    ],
    ids=[
        "not-fixed",
        "nothing-tried",
        "was-fixed",
        "no-answer",
        "not-tried",
        "went-on",
        "nothing-tried-open",
    ],
)
def test_own_problem_must_match_what_the_steps_did(
    action: dict[str, Any], results: tuple[str, ...]
) -> None:
    assert own_codes(action, results=results) == (CriticCode.MISSING_EVIDENCE,)


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "archived"},
        {"service_id": "SVC-2"},
        {"text": "Applies to: laptops on the Slate image."},
    ],
    ids=["archived", "another-service", "another-laptop"],
)
def test_own_problem_with_an_article_that_does_not_apply_is_refused(
    changes: dict[str, object],
) -> None:
    assert own_codes(FIXED, article=article(**changes)) == (CriticCode.POLICY_MISMATCH,)


@pytest.mark.parametrize(
    ("device", "other_image", "codes"),
    [
        ({"device": detail("DEV-1")}, "Classic", ()),
        ({"device": detail("DEV-2")}, "Classic", (CriticCode.POLICY_MISMATCH,)),
        ({"device": detail("DEV-9")}, "Classic", (CriticCode.POLICY_MISMATCH,)),
        ({"device": detail("DEV-1", "heard")}, "Classic", (CriticCode.MISSING_EVIDENCE,)),
        ({}, "Classic", (CriticCode.MISSING_EVIDENCE,)),
        ({}, "Harbor", ()),
    ],
    ids=["named", "named-other", "not-theirs", "only-heard", "not-named", "both-fit"],
)
def test_own_problem_of_a_caller_with_two_laptops_needs_the_right_one(
    device: dict[str, Any], other_image: str, codes: tuple[CriticCode, ...]
) -> None:
    """The article is for the Harbor image."""
    devices = (laptop(), laptop(other_image, ref="DEV-2"))

    assert own_codes(FIXED, device, devices=devices) == codes


def test_own_problem_of_a_caller_with_no_laptop_on_record_is_refused() -> None:
    assert own_codes(FIXED, devices=()) == (CriticCode.POLICY_MISMATCH,)


@pytest.mark.parametrize(
    ("changes", "codes"),
    [
        ({"state": "open"}, (CriticCode.POLICY_MISMATCH,)),
        ({"state": "resolved_first_contact"}, ()),
        ({"state": "open", "subject_id": "SVC-2"}, ()),
    ],
)
def test_own_problem_beside_another_ticket(
    changes: dict[str, object], codes: tuple[CriticCode, ...]
) -> None:
    held = ticket(**{"type": "incident", "subject_id": "SVC-1", **changes})

    assert own_codes(FIXED, tickets=(held,)) == codes

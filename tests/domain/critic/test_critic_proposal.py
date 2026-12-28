"""What every write must pass, whatever kind it is."""

import pytest
from support.book import real_book
from support.call_agents import detail, proceed, the_facts
from support.critic import (
    ACCESS_NEED,
    CONFIG,
    FIXED,
    LOST,
    NEW_INCIDENT,
    NOTE,
    OWN_NEED,
    REPORT,
    REQUEST,
    SHARED_NEED,
    STATUS_NEED,
    request_for,
    review,
)

from deskagent.contracts import WRITE_ACTION, CriticCode, RuleRef
from deskagent.domain.critic.case import WriteCase, case_of
from deskagent.domain.critic.proposal import check_proposal, check_rules, need_of

BOOK = real_book()


def rule(rule_id: str, **changes: object) -> RuleRef:
    found = BOOK.rule(rule_id)
    assert isinstance(found, RuleRef)
    return found.model_copy(update=changes)


@pytest.mark.parametrize(
    ("action", "need", "expected"),
    [
        (NOTE, STATUS_NEED, WriteCase.NOTE),
        (REQUEST, ACCESS_NEED, WriteCase.REQUEST),
        (LOST, ACCESS_NEED, WriteCase.LOST_ACCESS),
        (FIXED, OWN_NEED, WriteCase.OWN_PROBLEM),
        (NEW_INCIDENT, SHARED_NEED, WriteCase.NEW_INCIDENT),
        (REPORT, SHARED_NEED, WriteCase.REPORT),
    ],
)
def test_case_of_each_write(
    action: dict[str, object], need: dict[str, object], expected: WriteCase
) -> None:
    request = review(action, need)

    assert case_of(request.proposal.action, request.facts.needs[0]) is expected


def test_case_of_a_report_for_one_person_about_a_workspace_is_a_loss() -> None:
    request = review({**REPORT, "affected_count": 1}, ACCESS_NEED)

    assert case_of(request.proposal.action, request.facts.needs[0]) is WriteCase.LOST_REPORT


def test_case_of_a_report_for_one_person_with_no_workspace_is_not_known() -> None:
    request = review({**REPORT, "affected_count": 1}, SHARED_NEED)

    assert case_of(request.proposal.action, request.facts.needs[0]) is None


def test_case_of_a_handoff_is_never_reviewed() -> None:
    action = WRITE_ACTION.validate_python({"kind": "handoff", "queue": "Q-APP-FOLLOWUP"})

    assert case_of(action, the_facts().needs[0]) is None


def test_check_proposal_accepts_what_triage_decided() -> None:
    assert check_proposal(review(NOTE, STATUS_NEED)) == ()


def test_check_proposal_refuses_facts_that_have_moved_on() -> None:
    request = request_for(proceed(), the_facts(STATUS_NEED, revision=2))

    assert check_proposal(request) == (CriticCode.STALE_FACTS,)


def test_check_proposal_refuses_a_need_the_facts_do_not_hold() -> None:
    request = request_for(proceed(need_number=2), the_facts(STATUS_NEED))

    assert check_proposal(request) == (CriticCode.STALE_FACTS,)


@pytest.mark.parametrize(
    ("decided", "codes"),
    [
        (
            {**NOTE, "ticket_ref": "IT-1002"},
            (CriticCode.WRONG_TARGET, CriticCode.WRONG_FIELDS),
        ),
        (REQUEST, (CriticCode.WRONG_TARGET, CriticCode.WRONG_FIELDS)),
        (None, (CriticCode.WRONG_TARGET, CriticCode.WRONG_FIELDS)),
    ],
    ids=["another-ticket", "another-kind", "nothing"],
)
def test_check_proposal_refuses_a_write_triage_did_not_decide(
    decided: dict[str, object] | None, codes: tuple[CriticCode, ...]
) -> None:
    write = WRITE_ACTION.validate_python(decided) if decided else None
    request = review(NOTE, STATUS_NEED).model_copy(update={"decision": proceed(write)})

    assert check_proposal(request) == codes


def test_check_proposal_refuses_a_changed_field() -> None:
    request = review(REQUEST, ACCESS_NEED)
    other = WRITE_ACTION.validate_python({**REQUEST, "access_level": "read-only"})
    changed = request.model_copy(update={"decision": proceed(other)})

    assert check_proposal(changed) == (CriticCode.WRONG_FIELDS,)


def test_need_of_finds_the_need_by_its_number() -> None:
    facts = the_facts(STATUS_NEED, {"statement": "second", "resource": detail("RES-1")})
    found = need_of(request_for(proceed(need_number=2), facts))

    assert found is not None and found.statement == "second"


def test_check_rules_accepts_rules_in_force_that_belong_to_the_write() -> None:
    cited = (rule("access.1"), rule("access.3"))

    assert check_rules(cited, BOOK, CONFIG.sections[WriteCase.REQUEST]) == ()


@pytest.mark.parametrize(
    "cited",
    [
        rule("triage.4"),
        rule("access.1", section_hash="other"),
        RuleRef(rule_id="made.up", policy_id="DESK-X", section="1", section_hash="h"),
    ],
    ids=["for-another-write", "changed-text", "unknown"],
)
def test_check_rules_refuses_a_rule_that_does_not_apply(cited: RuleRef) -> None:
    codes = check_rules((rule("access.1"), cited), BOOK, CONFIG.sections[WriteCase.REQUEST])

    assert codes == (CriticCode.POLICY_MISMATCH,)


def test_check_rules_refuses_when_a_section_it_did_not_cite_has_changed() -> None:
    """The rule that was not chosen may be the one that now applies."""
    book = real_book(reword=("DESK-TRIAGE-2026", "3"))
    sections = CONFIG.sections[WriteCase.NEW_INCIDENT]

    assert check_rules((rule("triage.4"),), book, sections) == (CriticCode.POLICY_MISMATCH,)

import re

import pytest
from support.call_agents import SIGNED_IN, detail, handed_off, handoff, proceed, the_facts, written

from deskagent.contracts import (
    CaseType,
    IdentityResult,
    Outcome,
    Verification,
)
from deskagent.domain.call.report import (
    NeedResult,
    call_record,
    from_handoff,
    from_proceed,
    reported,
    submission_entry,
    unworked_entry,
)

STATUS = NeedResult(outcome=Outcome.STATUS_ONLY, case_type=CaseType.STATUS_FOLLOWUP)
NOTE = NeedResult(outcome=Outcome.UPDATE_EXISTING, case_type=CaseType.STATUS_FOLLOWUP, wrote=True)
REQUEST = NeedResult(outcome=Outcome.NEW_REQUEST, case_type=CaseType.SERVICE_REQUEST, wrote=True)
SECURITY = NeedResult(
    outcome=Outcome.SECURITY_ESCALATION, case_type=CaseType.SECURITY, compromise=True
)
CONCERN = NeedResult(outcome=Outcome.SECURE_HANDOFF, case_type=CaseType.SECURITY, compromise=True)
HANDED = NeedResult(outcome=Outcome.SECURE_HANDOFF, case_type=CaseType.SERVICE_REQUEST)


@pytest.mark.parametrize(
    ("results", "expected"),
    [
        ([STATUS], STATUS),
        ([STATUS, HANDED], STATUS),
        ([HANDED, STATUS], HANDED),
        ([STATUS, NOTE], NOTE),
        ([STATUS, NOTE, REQUEST], NOTE),
        ([NOTE, SECURITY], SECURITY),
        ([NOTE, CONCERN], CONCERN),
    ],
)
def test_reported_several_needs_follows_the_agreed_priority(
    results: list[NeedResult], expected: NeedResult
) -> None:
    assert reported(results) is expected


def test_from_proceed_a_write_reports_what_was_written() -> None:
    need = the_facts({"deadline": detail("16:30")}).needs[0]

    assert from_proceed(proceed(), need, written("IT-1001")) == NeedResult(
        outcome=Outcome.UPDATE_EXISTING,
        case_type=CaseType.STATUS_FOLLOWUP,
        wrote=True,
        reference="IT-1001",
        next_owner="GRP-ACCESS",
        service_id="RES-1",
        deadline="16:30",
        rules=proceed().rules,
    )


def test_from_proceed_a_heard_deadline_is_left_out() -> None:
    need = the_facts({"deadline": detail("16:30", "heard")}).needs[0]

    assert from_proceed(proceed(), need, None).deadline is None


@pytest.mark.parametrize(("confirmed", "owner"), [(True, "Q-APP-FOLLOWUP"), (False, "")])
def test_from_handoff_names_the_queue_only_when_it_confirmed(confirmed: bool, owner: str) -> None:
    assert from_handoff(handoff(), handed_off(confirmed=confirmed)).next_owner == owner


@pytest.mark.parametrize("outcome", Outcome)
@pytest.mark.parametrize("confirmed", [True, False])
def test_submission_entry_note_is_long_enough_for_every_outcome(
    outcome: Outcome, confirmed: bool
) -> None:
    owner = "Q-APP-FOLLOWUP" if confirmed else ""
    result = NeedResult(outcome=outcome, case_type=CaseType.INCIDENT, next_owner=owner)

    assert len(submission_entry("CALL-1", SIGNED_IN, result).note.strip()) >= 150


@pytest.mark.parametrize("outcome", Outcome)
def test_submission_entry_note_holds_no_number(outcome: Outcome) -> None:
    result = NeedResult(outcome=outcome, case_type=CaseType.INCIDENT, reference="")
    numbers = r"\d|\b(zero|oh|one|two|three|four|five|six|seven|eight|nine)\b"

    assert not re.search(numbers, submission_entry("CALL-1", SIGNED_IN, result).note.lower())


def test_submission_entry_unconfirmed_handoff_says_so() -> None:
    entry = submission_entry("CALL-1", SIGNED_IN, HANDED)

    assert "could not be confirmed" in entry.note


def test_submission_entry_has_no_citations_before_voi_24() -> None:
    assert submission_entry("CALL-1", SIGNED_IN, STATUS).citations == ()


def test_submission_entry_unverified_caller_is_not_named() -> None:
    denied = IdentityResult(verification=Verification.DENIED, attempts=1)
    entry = submission_entry("CALL-1", denied, HANDED)

    assert (entry.verification, entry.caller_employee_id) == (Verification.DENIED, "")


def test_submission_entry_verification_never_tried_reports_not_verified() -> None:
    assert submission_entry("CALL-1", None, HANDED).verification is Verification.NOT_VERIFIED


def test_unworked_entry_claims_no_handoff() -> None:
    entry = unworked_entry("CALL-1")

    assert (entry.next_owner, "no handoff" in entry.note) == ("", True)


def test_call_record_keeps_the_reference_of_every_need() -> None:
    first = NeedResult(outcome=Outcome.STATUS_ONLY, case_type=CaseType.INCIDENT, reference="IT-1")
    second = NeedResult(
        outcome=Outcome.UPDATE_EXISTING, case_type=CaseType.INCIDENT, reference="IT-2", wrote=True
    )

    record = call_record("CALL-1", the_facts().started_at, [first, second])

    assert (record.references, record.signature.outcome) == (
        ("IT-1", "IT-2"),
        Outcome.UPDATE_EXISTING,
    )

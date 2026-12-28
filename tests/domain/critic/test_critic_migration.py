"""DESK-ACCESS-2026 section 4: a report of one, for access lost in a migration wave (VOI-23)."""

from dataclasses import replace

import pytest
from support.call_agents import detail, the_facts
from support.critic import CONFIG, grant, incident

from deskagent.contracts import CriticCode, ReportAction
from deskagent.domain.critic.migration import LostReportRecords, check_lost_report, waves_in

NUMBER = "E10001"
NEED = {"statement": "my workspace is gone", "resource": detail("RES-1")}
ACTION = ReportAction.model_validate({"incident_ref": "INC-100", "affected_count": 1})
LOST = grant("2026-08-20", "Removed in the platform move. No owner decision recorded.")


def naming(wave: str, ref: str = "INC-100") -> object:
    return incident(incident_ref=ref, title=f"Workspace migration {wave}: access lost")


RECORDS = LostReportRecords(
    caller_number=NUMBER,
    entitlements=(LOST,),
    migration_wave=1,
    open_incidents=(naming("wave 1"),),
)


@pytest.mark.parametrize(
    ("text", "waves"),
    [
        ("Migration wave 7: access lost after the move", {7}),
        ("After migration wave 7, some members lost access.", {7}),
        ("Migration waves 2 and 12: members missing access", {2, 12}),
        ("Migration waves 2, 5 and 12 - members missing access", {2, 5, 12}),
        ("Migration wave 3", {3}),
        ("Sign-in is slow", set()),
        ("Migration wave 7: identity and security groups lost with the move, a month ago", {7}),
    ],
)
def test_waves_in_a_text_it_can_read_are_the_numbers(text: str, waves: set[int]) -> None:
    assert waves_in(text) == waves


@pytest.mark.parametrize(
    "text",
    [
        "migration wave seven",
        "the second migration wave",
        "migration waves 2 to 5",
        "migration waves 2-5",
        "migration wave 2 and later",
        "migration wave 2, and later",
        "migration wave 2 onwards",
        "migration waves 2 or 3",
        "migration waves 2, and five",
        "migration wave 7. Also 5.",
        "every migration wave except 7",
        "every migration wave, except wave 7.",
        "migration wave 7 is not affected",
        "migration waves 2, and one",
        "migration waves 2, and the first",
        "migration waves 2, and the thirteenth",
        "migration waves 2, and twenty",
    ],
)
def test_waves_in_a_text_it_cannot_read_are_unknown(text: str) -> None:
    assert waves_in(text) is None


def test_check_lost_report_accepts_the_incident_that_names_the_wave() -> None:
    facts = the_facts(NEED)

    assert check_lost_report(ACTION, facts.needs[0], RECORDS, CONFIG) == ()


@pytest.mark.parametrize(
    ("records", "codes"),
    [
        ({"entitlements": ()}, (CriticCode.POLICY_MISMATCH,)),
        (
            {"entitlements": (grant("2026-08-20", "Project ended."),)},
            (CriticCode.MISSING_EVIDENCE,),
        ),
        ({"entitlements": (grant(),)}, (CriticCode.POLICY_MISMATCH,)),
        ({"open_incidents": ()}, (CriticCode.WRONG_TARGET,)),
        ({"open_incidents": (naming("wave 2"),)}, (CriticCode.WRONG_TARGET,)),
        (
            {"open_incidents": (naming("wave 1"), naming("wave 1", "INC-200"))},
            (CriticCode.MISSING_EVIDENCE,),
        ),
        (
            {"open_incidents": (naming("wave 1"), naming("wave two", "INC-200"))},
            (CriticCode.MISSING_EVIDENCE,),
        ),
    ],
)
def test_check_lost_report_refuses_records_that_do_not_support_it(
    records: dict[str, object], codes: tuple[CriticCode, ...]
) -> None:
    facts = the_facts(NEED)
    held = replace(RECORDS, **records)

    assert check_lost_report(ACTION, facts.needs[0], held, CONFIG) == codes


def test_check_lost_report_refuses_a_site() -> None:
    action = ACTION.model_copy(update={"site_id": "SITE-1"})

    codes = check_lost_report(action, the_facts(NEED).needs[0], RECORDS, CONFIG)

    assert codes == (CriticCode.WRONG_FIELDS,)


@pytest.mark.parametrize("principal", [detail("E10003"), detail(NUMBER, "heard")])
def test_check_lost_report_refuses_one_that_may_be_for_someone_else(
    principal: dict[str, object],
) -> None:
    facts = the_facts({**NEED, "principal": principal})

    codes = check_lost_report(ACTION, facts.needs[0], RECORDS, CONFIG)

    assert codes == (CriticCode.POLICY_MISMATCH,)

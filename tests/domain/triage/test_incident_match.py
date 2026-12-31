"""DESK-TRIAGE-2026 section 3: the four tests a report must pass to match an open incident."""

from datetime import datetime

import pytest

from deskagent.contracts import ComponentId, IncidentSummary, SiteId
from deskagent.domain.triage.incident_match import (
    OTHER,
    Verdict,
    compare_codes,
    judge,
    normalise,
    possible,
    says_too_little,
)
from deskagent.domain.triage.symptom import Likeness

AT = datetime(2026, 9, 3, 13, 0)
SITE = SiteId("SITE-1")
NEEDED = frozenset({ComponentId("CMP-1")})


def incident(ref: str = "INC-1", **change: object) -> IncidentSummary:
    fields = {
        "incident_ref": ref,
        "title": "t",
        "component_id": "CMP-1",
        "sites": ("SITE-1",),
        "opened_at": datetime(2026, 9, 3, 8, 0),
        "resolved_at": None,
        "status": "open",
    }
    return IncidentSummary.model_validate({**fields, **change})


def test_possible_incident_passing_component_site_and_time_is_kept() -> None:
    assert possible((incident(),), NEEDED, SITE, AT) == (incident(),)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"component_id": "CMP-9"}, id="component_not_depended_on"),
        pytest.param({"component_id": None}, id="no_component"),
        pytest.param({"sites": ("SITE-2",)}, id="other_site"),
        pytest.param({"opened_at": datetime(2026, 9, 3, 13, 1)}, id="opened_after_the_call"),
        pytest.param({"resolved_at": datetime(2026, 9, 3, 12, 57)}, id="resolved_before"),
        pytest.param({"resolved_at": AT}, id="resolved_at_the_start"),
    ],
)
def test_possible_incident_failing_one_test_is_dropped(change: dict[str, object]) -> None:
    assert possible((incident(**change),), NEEDED, SITE, AT) == ()


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"opened_at": AT}, id="opened_at_the_start"),
        pytest.param({"resolved_at": datetime(2026, 9, 3, 14, 0)}, id="resolved_later"),
    ],
)
def test_possible_incident_open_when_the_call_started_is_kept(change: dict[str, object]) -> None:
    assert len(possible((incident(**change),), NEEDED, SITE, AT)) == 1


@pytest.mark.parametrize(
    ("code", "expected"), [("slow", "slow"), ("made_up", OTHER), (OTHER, OTHER)]
)
def test_normalise_code_outside_the_list_is_other(code: str, expected: str) -> None:
    assert normalise(code, ("slow", "no_audio")) == expected


@pytest.mark.parametrize(
    ("caller", "incident_code", "expected"),
    [
        pytest.param("slow", "slow", Likeness.SAME, id="same_code"),
        pytest.param("slow", "no_audio", Likeness.DIFFERENT, id="different_code"),
        pytest.param(OTHER, "slow", None, id="caller_unlisted"),
        pytest.param("slow", OTHER, None, id="incident_unlisted"),
        pytest.param(OTHER, OTHER, None, id="both_unlisted"),
    ],
)
def test_compare_codes_answers_only_when_both_are_listed(
    caller: str, incident_code: str, expected: Likeness | None
) -> None:
    assert compare_codes(caller, incident_code) is expected


def judged(*answers: Likeness) -> tuple[tuple[IncidentSummary, Likeness], ...]:
    return tuple((incident(f"INC-{n}"), answer) for n, answer in enumerate(answers, start=1))


@pytest.mark.parametrize(
    "answers",
    [
        pytest.param((Likeness.SAME, Likeness.DIFFERENT), id="beside_a_different_one"),
        pytest.param((Likeness.SAME, Likeness.UNSURE), id="beside_an_unsure_one"),
    ],
)
def test_judge_one_incident_with_the_same_symptom_matches(answers: tuple[Likeness, ...]) -> None:
    assert judge(judged(*answers)) == incident()


@pytest.mark.parametrize(
    "answers",
    [pytest.param((), id="no_candidates"), pytest.param((Likeness.DIFFERENT,), id="different")],
)
def test_judge_no_incident_with_the_symptom_is_none(answers: tuple[Likeness, ...]) -> None:
    assert judge(judged(*answers)) is Verdict.NO_MATCH


@pytest.mark.parametrize(
    "answers",
    [
        pytest.param((Likeness.SAME, Likeness.SAME), id="two_matches"),
        pytest.param((Likeness.UNSURE,), id="unsure"),
        pytest.param((Likeness.DIFFERENT, Likeness.UNSURE), id="unsure_beside_different"),
    ],
)
def test_judge_cannot_tell_which_incident_it_is(answers: tuple[Likeness, ...]) -> None:
    assert judge(judged(*answers)) is Verdict.CANNOT_TELL


def test_says_too_little_when_the_callers_words_fit_no_code_and_nobody_can_tell() -> None:
    assert says_too_little(OTHER, Verdict.CANNOT_TELL)


@pytest.mark.parametrize(
    ("caller_code", "verdict"),
    [
        pytest.param("save_failure", Verdict.CANNOT_TELL, id="their_words_fit_a_code"),
        pytest.param(OTHER, Verdict.NO_MATCH, id="it_is_plainly_different"),
        pytest.param(OTHER, "INC-100", id="it_is_plainly_the_same"),
    ],
)
def test_says_too_little_is_false_when_more_words_would_not_settle_it(
    caller_code: str, verdict: object
) -> None:
    assert not says_too_little(caller_code, verdict)

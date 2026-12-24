"""DESK-TRIAGE-2026 section 3: the four tests a report must pass to match an open incident."""

from datetime import datetime

import pytest

from deskagent.contracts import ComponentId, IncidentSummary, SiteId
from deskagent.domain.triage.incident_match import (
    OTHER,
    Verdict,
    judge,
    normalise,
    possible,
)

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


def test_judge_one_incident_with_the_same_symptom_matches() -> None:
    assert judge("slow", ((incident(), "slow"), (incident("INC-2"), "no_audio"))) == incident()


@pytest.mark.parametrize(
    ("caller", "codes"),
    [
        pytest.param("slow", (), id="no_candidates"),
        pytest.param(OTHER, (), id="unlisted_symptom_with_no_candidates"),
        pytest.param("slow", ("no_audio",), id="different_symptom"),
    ],
)
def test_judge_no_incident_with_the_symptom_is_none(caller: str, codes: tuple[str, ...]) -> None:
    coded = tuple((incident(f"INC-{n}"), code) for n, code in enumerate(codes))

    assert judge(caller, coded) is Verdict.NO_MATCH


@pytest.mark.parametrize(
    ("caller", "codes"),
    [
        pytest.param("slow", ("slow", "slow"), id="two_matches"),
        pytest.param(OTHER, ("slow",), id="caller_unlisted"),
        pytest.param("slow", (OTHER,), id="incident_unlisted"),
        pytest.param(OTHER, (OTHER,), id="both_unlisted"),
    ],
)
def test_judge_cannot_tell_which_incident_it_is(caller: str, codes: tuple[str, ...]) -> None:
    coded = tuple((incident(f"INC-{n}"), code) for n, code in enumerate(codes))

    assert judge(caller, coded) is Verdict.CANNOT_TELL


def test_judge_a_definite_match_beats_an_unlisted_neighbour() -> None:
    assert judge("slow", ((incident(), "slow"), (incident("INC-2"), OTHER))) == incident()

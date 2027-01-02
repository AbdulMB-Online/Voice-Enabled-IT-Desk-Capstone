"""Triage's reads, model call and refusals for a shared problem, on a small world (VOI-22).

SVC-1 depends on CMP-2, which depends on CMP-1. INC-100 is on CMP-2 at SITE-1 and is open at the
time of the call.
"""

from datetime import datetime
from typing import Any

import pytest
from support.book import real_book
from support.loader import load_world
from support.triage import CONFIG
from support.unread import KeptUnread
from support.world import ANA, small_dataset

from deskagent.adapters.fake import FakeDesk, ScriptedLLM, fake_ports
from deskagent.agents.triage import Triage, TriagePorts
from deskagent.contracts import (
    Agent,
    CallContext,
    CallFacts,
    CallId,
    Decision,
    DetailWanted,
    EmployeeId,
    HandOff,
    HandoffReason,
    ModelRole,
    NeedMore,
    Outcome,
    Proceed,
    Slot,
)
from deskagent.contracts.enums import DetailStatus
from deskagent.domain.triage.symptom import (
    Likeness,
    SameSymptomReply,
    SymptomPair,
    SymptomQuestion,
    SymptomReply,
)
from deskagent.ports import LLMPort, ModelRefused, ModelUnavailable, PortError, ReplyDidNotFit

PROMPT = "symptom"
CALLER_SAID = "it will not save"
INCIDENT_SAID = "Project Workspaces: save errors (INC-100). Changes are refused when users save."
FULL = {
    "service": "SVC-1",
    "symptom": CALLER_SAID,
    "scope": 4,
}


def facts(*, heard: tuple[str, ...] = (), **change: object) -> CallFacts:
    """A shared problem at SITE-1. A detail set to None is left out."""
    details: dict[str, object] = {**FULL, **change}
    location = details.pop("location", {"site_id": "SITE-1"})

    def detail(name: str, value: object) -> dict[str, object]:
        status = DetailStatus.HEARD if name in heard else DetailStatus.CONFIRMED
        return {"value": value, "status": status, "turn": 1}

    need = {"number": 1, "statement": CALLER_SAID}
    need |= {name: detail(name, value) for name, value in details.items() if value is not None}
    return CallFacts.model_validate(
        {
            "call_id": "CALL-APP",
            "revision": 2,
            "channel": "app",
            "started_at": datetime(2026, 9, 3, 13, 4),
            "location": None if location is None else detail("location", location),
            "needs": [need],
        }
    )


def coding(*pairs: tuple[str, str]) -> ScriptedLLM:
    """A model that is asked about each text in turn and answers with that code."""
    llm = ScriptedLLM()
    for text, code in pairs:
        llm.expect(
            ModelRole.TRIAGE,
            PROMPT,
            SymptomReply(code=code),
            data=SymptomQuestion(text=text, codes=tuple(sorted(CONFIG.symptom_codes))),
        )
    return llm


SAME = (("it will not save", "save_failure"), (INCIDENT_SAID, "save_failure"))


def triage_on(llm: LLMPort, data: dict[str, Any] | None = None) -> tuple[Triage, FakeDesk]:
    desk = FakeDesk(load_world(data or small_dataset()))
    desk.set_caller(CallId("CALL-APP"), EmployeeId(ANA))
    desk.start_call(CallId("CALL-APP"))
    ports = fake_ports(desk)
    triage = Triage(
        TriagePorts(
            ports.directory,
            ports.catalog,
            ports.tickets,
            ports.personal,
            ports.incidents,
            ports.knowledge,
            llm,
            KeptUnread(),
        ),
        CONFIG,
    )
    return triage, desk


async def asked(triage: Triage, given: CallFacts | None = None) -> Decision:
    context = CallContext(call_id=CallId("CALL-APP"), client=Agent.TRIAGE)
    given = given or facts()
    return await triage.decide(context, given, 1, real_book(given.started_at), EmployeeId(ANA))


async def decide(
    llm: LLMPort, given: CallFacts | None = None, data: dict[str, Any] | None = None
) -> tuple[Decision, FakeDesk]:
    triage, desk = triage_on(llm, data)
    return await asked(triage, given), desk


def outcome(decision: Decision) -> tuple[object, object]:
    assert isinstance(decision, Proceed)
    return decision.outcome, decision.reference


async def test_decide_the_same_symptom_links_the_incident() -> None:
    decision, _ = await decide(coding(*SAME))

    assert outcome(decision) == (Outcome.LINK_INCIDENT, "INC-100")


async def test_decide_a_component_reached_through_another_component_matches() -> None:
    data = small_dataset()
    data["incidents"]["INC-100"]["component_id"] = "CMP-1"

    decision, _ = await decide(coding(*SAME), data=data)

    assert outcome(decision) == (Outcome.LINK_INCIDENT, "INC-100")


async def test_decide_a_different_symptom_opens_an_incident() -> None:
    llm = coding(("it will not save", "slow_response"), (INCIDENT_SAID, "save_failure"))

    decision, _ = await decide(llm)

    assert outcome(decision) == (Outcome.OPEN_INCIDENT, None)


async def test_decide_with_no_possible_incident_asks_no_model() -> None:
    data = small_dataset()
    data["incidents"] = {}

    decision, _ = await decide(ScriptedLLM(), data=data)

    assert outcome(decision) == (Outcome.OPEN_INCIDENT, None)


async def test_decide_accepts_a_symptom_that_was_only_heard() -> None:
    decision, _ = await decide(coding(*SAME), facts(heard=("symptom",)))

    assert outcome(decision) == (Outcome.LINK_INCIDENT, "INC-100")


@pytest.mark.parametrize(
    ("name", "slot"),
    [("service", Slot.SERVICE), ("scope", Slot.SCOPE), ("location", Slot.LOCATION)],
)
async def test_decide_asks_again_for_an_unagreed_detail(name: str, slot: Slot) -> None:
    decision, _ = await decide(ScriptedLLM(), facts(heard=(name,)))

    assert decision == NeedMore(need_number=1, facts_revision=2, wanted=DetailWanted(slot=slot))


@pytest.mark.parametrize(
    ("name", "slot"),
    [("symptom", Slot.SYMPTOM), ("scope", Slot.SCOPE), ("location", Slot.LOCATION)],
)
async def test_decide_asks_for_a_missing_detail(name: str, slot: Slot) -> None:
    decision, _ = await decide(ScriptedLLM(), facts(**{name: None}))

    assert decision == NeedMore(need_number=1, facts_revision=2, wanted=DetailWanted(slot=slot))


async def test_decide_a_symptom_with_no_service_asks_for_the_service() -> None:
    decision, _ = await decide(ScriptedLLM(), facts(service=None))

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.SERVICE)
    )


async def test_decide_a_problem_only_the_caller_has_is_not_matched_to_an_incident() -> None:
    no_articles = small_dataset() | {"articles": {}}

    decision, _ = await decide(ScriptedLLM(), facts(scope=1), no_articles)

    assert isinstance(decision, Proceed) and decision.reference is None


async def test_decide_two_matching_incidents_hands_off() -> None:
    data = small_dataset()
    data["incidents"]["INC-103"] = {**data["incidents"]["INC-100"], "incident_ref": "INC-103"}
    llm = coding(*SAME, (INCIDENT_SAID, "save_failure"))

    decision, _ = await decide(llm, data=data)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


async def test_decide_an_unloadable_component_never_opens_an_incident() -> None:
    data = small_dataset()
    del data["components"]["CMP-1"]
    data["incidents"] = {}

    decision, _ = await decide(ScriptedLLM(), data=data)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


async def test_decide_an_unloadable_component_never_links_the_one_visible_match() -> None:
    data = small_dataset()
    del data["components"]["CMP-1"]

    decision, _ = await decide(ScriptedLLM(), data=data)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


@pytest.mark.parametrize("failure", [ModelUnavailable, ModelRefused, ReplyDidNotFit])
async def test_decide_with_every_model_down_hands_off(failure: type[PortError]) -> None:
    llm = ScriptedLLM()
    llm.expect_failure(ModelRole.TRIAGE, PROMPT, SymptomReply, failure())

    decision, _ = await decide(llm)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.DEPENDENCY_DOWN


async def test_decide_a_shared_problem_reads_nothing_it_may_not() -> None:
    _, desk = await decide(coding(*SAME))

    assert desk.violations == []


async def test_decide_components_that_depend_on_each_other_are_walked_once() -> None:
    data = small_dataset()
    data["components"]["CMP-1"]["depends_on"] = ["CMP-2"]

    decision, _ = await decide(coding(*SAME), data=data)

    assert outcome(decision) == (Outcome.LINK_INCIDENT, "INC-100")


async def test_decide_a_keyed_count_is_read_back_before_it_is_used() -> None:
    given = facts()
    scope = {"value": 4, "status": DetailStatus.KEYED, "turn": 1}
    need = given.needs[0].model_dump() | {"scope": scope}
    keyed = CallFacts.model_validate(given.model_dump() | {"needs": [need]})

    decision, _ = await decide(ScriptedLLM(), keyed)

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.SCOPE)
    )


COMPARE = "same_symptom"
PAIR = SymptomPair(caller=CALLER_SAID, incident=INCIDENT_SAID)


def unlisted(answer: Likeness) -> ScriptedLLM:
    """The caller's fault fits no code, so the model is asked to compare the two descriptions."""
    llm = coding((CALLER_SAID, "other"), (INCIDENT_SAID, "save_failure"))
    llm.expect(ModelRole.TRIAGE, COMPARE, SameSymptomReply(answer=answer), data=PAIR)
    return llm


async def test_decide_an_unlisted_symptom_the_model_calls_the_same_links() -> None:
    decision, _ = await decide(unlisted(Likeness.SAME))

    assert outcome(decision) == (Outcome.LINK_INCIDENT, "INC-100")


async def test_decide_an_unlisted_symptom_the_model_calls_different_opens() -> None:
    decision, _ = await decide(unlisted(Likeness.DIFFERENT))

    assert outcome(decision) == (Outcome.OPEN_INCIDENT, None)


async def test_decide_an_unlisted_symptom_the_model_is_unsure_of_asks_what_goes_wrong() -> None:
    """The caller's words fit no code and cannot be compared, so they are asked for more."""
    decision, _ = await decide(unlisted(Likeness.UNSURE))

    assert isinstance(decision, NeedMore) and decision.wanted == DetailWanted(slot=Slot.SYMPTOM)


async def test_decide_an_unlisted_symptom_still_unsure_after_asking_hands_off() -> None:
    """They are asked once. The same words a second time are all there is to go on."""
    triage, _ = triage_on(unlisted(Likeness.UNSURE))
    await asked(triage)

    decision = await asked(triage)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


async def test_decide_an_incident_nobody_can_place_hands_off_without_asking_the_caller() -> None:
    """The caller's words fit a code. More of them would not explain the incident's."""
    llm = coding((CALLER_SAID, "save_failure"), (INCIDENT_SAID, "other"))
    llm.expect(ModelRole.TRIAGE, COMPARE, SameSymptomReply(answer=Likeness.UNSURE), data=PAIR)

    decision, _ = await decide(llm)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.CANNOT_DECIDE


async def test_decide_with_the_comparison_failing_hands_off() -> None:
    llm = coding((CALLER_SAID, "other"), (INCIDENT_SAID, "save_failure"))
    llm.expect_failure(ModelRole.TRIAGE, COMPARE, SameSymptomReply, ModelUnavailable())

    decision, _ = await decide(llm)

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.DEPENDENCY_DOWN


async def test_decide_a_shared_problem_reported_for_a_colleague_is_refused() -> None:
    decision, _ = await decide(ScriptedLLM(), facts(principal="E10003"))

    assert isinstance(decision, HandOff) and decision.reason is HandoffReason.NOT_AUTHORIZED


def lost_workspace() -> dict[str, Any]:
    """Ana's grant on RES-1 was removed, and not by the owner's decision."""
    data = small_dataset()
    reason = min(CONFIG.no_decision_markers)
    data["entitlements"][0] |= {"removed": "2026-09-01", "removed_reason": reason}
    return data


@pytest.mark.parametrize(("scope", "heard"), [(None, ()), (1, ("scope",))])
async def test_decide_a_fault_on_a_lost_workspace_with_no_agreed_count_asks_how_many(
    scope: int | None, heard: tuple[str, ...]
) -> None:
    given = facts(resource="RES-1", scope=scope, heard=heard)

    decision, _ = await decide(ScriptedLLM(), given, lost_workspace())

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.SCOPE)
    )


def unclear_workspace() -> dict[str, Any]:
    """Ana's grant on RES-1 was removed, for a reason that does not say who decided."""
    data = small_dataset()
    data["entitlements"][0] |= {"removed": "2026-09-01", "removed_reason": "Cleanup."}
    return data


async def test_decide_a_fault_with_an_unclear_removal_and_no_count_asks_how_many() -> None:
    """A count of two or more would make it a shared fault, so it is too early to hand off."""
    given = facts(resource="RES-1", scope=None)

    decision, _ = await decide(ScriptedLLM(), given, unclear_workspace())

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.SCOPE)
    )


async def test_decide_a_report_with_a_deadline_only_heard_asks_for_it() -> None:
    """It goes in the report, so a corrected one is read back and not left out."""
    given = facts(deadline="16:30", heard=("deadline",))

    decision, _ = await decide(coding(*SAME), given)

    assert decision == NeedMore(
        need_number=1, facts_revision=2, wanted=DetailWanted(slot=Slot.DEADLINE)
    )
